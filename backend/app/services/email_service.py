"""邮箱验证码：发送（SMTP）、校验、频率限制与 Turnstile 人机验证。

- 发信默认对接 Cloudflare Email Service 的 SMTP 入口：
  smtp.mx.cloudflare.net:465（SSL），用户名 api_token，密码为 Cloudflare API Token。
- 验证码只存加盐哈希；单次使用；默认 10 分钟过期；同一邮箱 60 秒冷却；
  同邮箱每小时最多 5 次、同 IP 每小时最多 15 次；错误次数过多自动失效。
- 人机验证：配置 TURNSTILE_SECRET_KEY 后强制校验 Cloudflare Turnstile token；
  本地开发/测试不配置时跳过。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import smtplib
import ssl
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.email_verification import EmailVerificationCode

logger = logging.getLogger(__name__)


class EmailDeliveryError(Exception):
    """SMTP 未配置或发送失败。"""


class EmailRateLimited(Exception):
    def __init__(self, message: str, retry_after: int = 60):
        super().__init__(message)
        self.retry_after = retry_after


class EmailCodeInvalid(Exception):
    """验证码缺失、错误、过期或错误次数过多。"""


class TurnstileError(Exception):
    """人机验证未通过。"""


def _hash_code(salt: str, code: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode("utf-8")).hexdigest()


def _send_mail(to_email: str, subject: str, body: str, settings) -> None:
    if not settings.email_delivery_configured:
        raise EmailDeliveryError("邮件服务尚未配置，请联系管理员。")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((settings.mail_from_name or "校园学习平台", settings.mail_from_email))
    msg["To"] = to_email
    msg.set_content(body)
    try:
        if int(settings.smtp_port) == 465:
            with smtplib.SMTP_SSL(
                settings.smtp_host,
                int(settings.smtp_port),
                context=ssl.create_default_context(),
                timeout=15,
            ) as server:
                server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, int(settings.smtp_port), timeout=15) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        logger.warning("验证码邮件发送失败：%s", exc)
        raise EmailDeliveryError("验证码邮件发送失败，请稍后重试或联系管理员。") from exc


def verify_turnstile(token: str | None, remote_ip: str = "", settings=None) -> bool:
    """校验 Cloudflare Turnstile token；未配置密钥时跳过（返回 True）。

    除 success 外，若配置了 action / hostnames，会一并核对，防止 token 被
    从其他表单或别的站点复用。校验失败一律按未通过处理。
    """
    settings = settings or get_settings()
    if not settings.turnstile_enabled:
        return True
    if not token or len(token) > 2048:
        return False
    try:
        resp = httpx.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={
                "secret": settings.turnstile_secret_key,
                "response": token,
                "remoteip": remote_ip or "",
            },
            timeout=8,
        )
        result = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Turnstile 校验失败：%s", exc)
        return False
    if not result.get("success"):
        return False
    expected_action = (settings.turnstile_action or "").strip()
    if expected_action and result.get("action") != expected_action:
        logger.warning("Turnstile action 不匹配：%s", result.get("action"))
        return False
    allowed_hosts = {
        host.strip().lower()
        for host in (settings.turnstile_hostnames or "").split(",")
        if host.strip()
    }
    if allowed_hosts and str(result.get("hostname") or "").lower() not in allowed_hosts:
        logger.warning("Turnstile hostname 不在允许列表：%s", result.get("hostname"))
        return False
    return True


def send_registration_code(
    db: Session,
    *,
    email: str,
    request_ip: str = "",
    turnstile_token: str | None = None,
) -> dict:
    """生成并发送注册验证码，返回 {cooldown_seconds, dev_code?}。

    dev_code 只在本地开发且未配置 SMTP 时返回，方便本地联调；生产永不返回。
    """
    settings = get_settings()
    if not verify_turnstile(turnstile_token, request_ip, settings):
        raise TurnstileError("人机验证未通过，请重新完成验证。")

    now = datetime.now()
    cooldown = int(settings.email_code_cooldown_seconds or 60)

    latest = db.execute(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == "register",
        )
        .order_by(EmailVerificationCode.created_at.desc())
        .limit(1)
    ).scalars().first()
    if latest is not None:
        elapsed = (now - latest.created_at).total_seconds()
        if elapsed < cooldown:
            wait = max(1, int(cooldown - elapsed))
            raise EmailRateLimited(f"发送太频繁，请 {wait} 秒后再试。", wait)

    hour_ago = now - timedelta(hours=1)
    email_count = db.execute(
        select(func.count())
        .select_from(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == "register",
            EmailVerificationCode.created_at >= hour_ago,
        )
    ).scalar_one()
    if email_count >= int(settings.email_code_email_hourly_limit):
        raise EmailRateLimited("该邮箱今天发送次数过多，请一小时后再试。", 3600)

    if request_ip:
        ip_count = db.execute(
            select(func.count())
            .select_from(EmailVerificationCode)
            .where(
                EmailVerificationCode.purpose == "register",
                EmailVerificationCode.request_ip == request_ip,
                EmailVerificationCode.created_at >= hour_ago,
            )
        ).scalar_one()
        if ip_count >= int(settings.email_code_ip_hourly_limit):
            raise EmailRateLimited("操作过于频繁，请稍后再试。", 600)

    # 新验证码生效时，旧验证码全部作废
    db.query(EmailVerificationCode).filter(
        EmailVerificationCode.email == email,
        EmailVerificationCode.purpose == "register",
        EmailVerificationCode.consumed_at.is_(None),
    ).update({EmailVerificationCode.consumed_at: now}, synchronize_session=False)

    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(8)
    ttl = int(settings.email_code_ttl_minutes or 10)
    row = EmailVerificationCode(
        id=f"evc_{uuid.uuid4().hex[:16]}",
        email=email,
        purpose="register",
        code_hash=_hash_code(salt, code),
        salt=salt,
        expires_at=now + timedelta(minutes=ttl),
        attempts=0,
        request_ip=request_ip[:64],
        created_at=now,
    )
    db.add(row)
    db.flush()

    dev_code = None
    if settings.email_delivery_configured:
        subject = "【校园学习平台】注册验证码"
        body = (
            f"您好：\n\n"
            f"您正在校园学习平台注册账号，本次邮箱验证码为：\n\n"
            f"    {code}\n\n"
            f"验证码 {ttl} 分钟内有效，仅可使用一次。请勿转发给他人。\n"
            f"如果这不是您本人的操作，请忽略这封邮件。\n\n"
            f"校园学习平台"
        )
        try:
            _send_mail(email, subject, body, settings)
        except EmailDeliveryError:
            db.rollback()
            raise
    elif settings.local_mode:
        dev_code = code
        logger.info("本地开发未配置 SMTP，注册验证码为 %s（仅本地日志）", code)
    else:
        db.rollback()
        raise EmailDeliveryError("邮件服务尚未配置，请联系管理员。")

    db.commit()
    return {"cooldown_seconds": cooldown, "dev_code": dev_code}


def verify_registration_code(
    db: Session, *, email: str, code: str, consume: bool = True
) -> None:
    """校验注册验证码；失败抛 EmailCodeInvalid。成功且 consume=True 时标记已使用（flush 不 commit）。"""
    settings = get_settings()
    now = datetime.now()
    if not code or not str(code).strip():
        raise EmailCodeInvalid("请填写邮箱验证码。")

    row = db.execute(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == "register",
            EmailVerificationCode.consumed_at.is_(None),
        )
        .order_by(EmailVerificationCode.created_at.desc())
        .limit(1)
    ).scalars().first()
    if row is None or row.expires_at < now:
        raise EmailCodeInvalid("验证码不正确或已过期，请重新获取。")
    if row.attempts >= int(settings.email_code_max_attempts or 5):
        raise EmailCodeInvalid("验证码错误次数过多，请重新获取。")

    if not hmac.compare_digest(row.code_hash, _hash_code(row.salt, str(code).strip())):
        row.attempts += 1
        db.commit()
        raise EmailCodeInvalid("验证码不正确，请检查后重试。")

    if consume:
        row.consumed_at = now
        db.flush()
