"""认证接口。

登录与注册都返回 JWT。前端存不住真正的权限 —— 权限判定在服务端做，
token 只携带身份标识，角色在每次请求时从数据库重新解析
（这样管理员撤销角色后立即生效，不需要等 token 过期）。

## 注册规则（2026-12-03 产品决策 D1/D2/D3）

- **注册一律建学生账号**，不接收 role 字段（设计书 §9.1：前端传入的角色不可信）
- 教师 / 平台管理员由管理员在「账号与权限」里授予基础角色
- 「学校 / 院系」暂不入库（要加得改表结构，先不做）
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.api.deps import DbSession, RequiredUser
from app.models.account_ops import PasswordResetRequest
from app.models.agreement import UserAgreement
from app.models.users import User, UserRole
from app.services import email_service
from app.services import registration_service as reg
from app.services.audit_service import record_audit
from app.services.auth_service import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    """登录请求。

    **注意**：不接收 role 字段。角色由服务端根据账号实际拥有的角色决定
    （设计书 §9.1：前端传入的角色不可信）。
    """

    account: str = Field(min_length=1, max_length=128, description="用户名或邮箱")
    password: str = Field(min_length=1, max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    display_name: str
    role_codes: list[str]
    capabilities: list[str]


class RegisterRequest(BaseModel):
    """注册请求。

    **不接收 role 字段** —— 注册一律建学生账号（D1 决策）。
    """

    # 下限只挡空值；真正的格式/强度规则在 registration_service 里，
    # 因为那边给的是能直接显示给用户的中文理由，
    # 而 Pydantic 的统一提示只有「请求数据不符合要求。」
    email: str = Field(min_length=1, max_length=255, description="校园邮箱")
    display_name: str = Field(min_length=1, max_length=128, description="平台显示名称")
    # 强度规则交给 registration_service（那里有可读理由）
    password: str = Field(min_length=1, max_length=128, description="密码")
    agreement: bool = Field(default=False, description="是否已阅读内容规则与隐私说明")
    # 同意的协议版本（缺省按服务端当前版本记）。前端没传也能注册 ——
    # 兼容旧客户端；传了但与当前版本不符 → 409（说明用户看到的是旧协议文本）。
    agreement_version: str | None = Field(
        default=None, max_length=32, description="同意的协议版本"
    )
    # 邮箱验证码（非本地环境开放注册时必填，需先 POST /api/auth/email-code 获取）
    email_code: str | None = Field(default=None, max_length=12, description="邮箱验证码")


class RegisterResponse(LoginResponse):
    """注册响应。

    注册成功后直接返回 token —— 用户不必再走一次登录。
    """


class MeResponse(BaseModel):
    user_id: str
    display_name: str
    role_codes: list[str]
    capabilities: list[str]
    is_authenticated: bool = True


def _role_codes(db: Session, user: User) -> list[str]:
    rows = db.execute(
        select(UserRole).where(UserRole.user_id == user.id)
    ).scalars().all()
    return [ur.role.code for ur in rows]


def _capabilities(user: User) -> list[str]:
    return [c.code for c in user.capabilities if c.revoked_at is None]


def _issue(db: Session, user: User) -> LoginResponse:
    roles = _role_codes(db, user)
    return LoginResponse(
        access_token=create_access_token(user.id, roles),
        user_id=user.id,
        display_name=user.display_name,
        role_codes=roles,
        capabilities=_capabilities(user),
    )


def _find_login_candidates(db: Session, account: str) -> list[User]:
    """按账号找出候选用户。

    早前用的是 `scalar_one_or_none()` —— 显示名称允许重名，
    两个账号同名时登录会抛 `MultipleResultsFound` → **500**。
    这里改成「取候选集，最多 2 条」，重名时用密码消歧。
    """
    query = select(User).where(
        (User.display_name == account) | (User.email == account)
    )
    return list(db.execute(query.limit(2)).scalars().all())


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: DbSession) -> LoginResponse:
    account = payload.account.strip()
    candidates = _find_login_candidates(db, account)

    # 用户不存在与密码错误返回同一个提示，避免暴露账号是否存在
    matched = [u for u in candidates if verify_password(payload.password, u.password_hash)]
    if not matched:
        raise HTTPException(status_code=401, detail="账号或密码不正确")
    if len(matched) > 1:
        # 同名账号且密码相同 —— 只能让用户用邮箱登录
        raise HTTPException(
            status_code=409,
            detail="存在多个同名账号，请改用邮箱登录。",
        )

    user = matched[0]
    if not get_settings().campus_access(user.id, user.email):
        raise HTTPException(status_code=403, detail="此账号尚未获准参与校园试点。")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="该账号已被停用")

    return _issue(db, user)


@router.post("/register", response_model=RegisterResponse, status_code=201)
def register(payload: RegisterRequest, db: DbSession) -> RegisterResponse:
    """注册一个新账号。

    - 一律建学生账号（D1）
    - 邮箱已注册 → 409
    - 密码强度不足 / 邮箱格式不对 → 422（带可读理由）
    - 成功后直接返回 token，用户不必再登录一次
    """
    settings = get_settings()
    if not (settings.local_mode or settings.allow_self_registration):
        raise HTTPException(status_code=403, detail="暂不开放自行注册，请联系管理员核验身份并开通账号。")
    if not payload.agreement:
        raise HTTPException(status_code=422, detail="请先确认已阅读内容规则与隐私说明。")

    current_version = settings.agreement_version
    if payload.agreement_version and payload.agreement_version != current_version:
        raise HTTPException(
            status_code=409,
            detail=f"协议已更新（当前版本 {current_version}），请刷新页面重新阅读并同意。",
        )

    # 先做字段与邮箱占用校验，避免把用户唯一一次验证码消耗在失败请求上
    email_value = reg.validate_email(payload.email)
    reg.validate_display_name(payload.display_name)
    reg.validate_password(payload.password)
    if reg.email_taken(db, email_value):
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录或联系管理员重置密码。")
    # 非本地环境必须校验邮箱验证码（本地开发/测试保持可直接注册）
    if not settings.local_mode:
        if not payload.email_code:
            raise HTTPException(status_code=422, detail="请先获取并填写邮箱验证码。")
        try:
            email_service.verify_registration_code(
                db, email=email_value, code=payload.email_code, consume=True
            )
        except email_service.EmailCodeInvalid as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = reg.create_student_account(
        db,
        email=email_value,
        display_name=payload.display_name,
        password=payload.password,
        agreement_version=current_version,
    )
    result = _issue(db, user)
    return RegisterResponse(**result.model_dump())


@router.get("/registration-policy")
def registration_policy() -> dict[str, Any]:
    """注册策略（公开）：登录页据此决定是否显示「注册账号」入口。

    开放注册阶段只创建 student 账号；教师身份由管理员核验后授予，
    管理员使用独立的固定账号，不开放注册。
    """
    settings = get_settings()
    enabled = settings.local_mode or settings.allow_self_registration
    return {
        "enabled": enabled,
        "roles": ["student"] if enabled else [],
        "agreement_version": settings.agreement_version,
        "turnstile_site_key": settings.turnstile_site_key if settings.turnstile_enabled else "",
        "message": (
            "填写邮箱即可注册学生账号；教师身份需由管理员核验后授予。"
            if enabled
            else "自助注册暂不可用，请联系管理员核验身份并开通账号。"
        ),
    }


class EmailCodeRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    turnstile_token: str | None = Field(default=None, max_length=4096)


def _request_ip(request: Request) -> str:
    settings = get_settings()
    if settings.trust_proxy_headers:
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else ""


@router.post("/email-code")
def send_email_code(
    payload: EmailCodeRequest, request: Request, db: DbSession
) -> dict[str, Any]:
    """发送注册邮箱验证码（6 位、默认 10 分钟有效、60 秒冷却、带频率限制）。"""
    settings = get_settings()
    if not (settings.local_mode or settings.allow_self_registration):
        raise HTTPException(status_code=403, detail="暂不开放自助注册。")
    email_value = reg.validate_email(payload.email)
    if reg.email_taken(db, email_value):
        raise HTTPException(status_code=409, detail="该邮箱已注册，请直接登录或找回密码。")
    try:
        result = email_service.send_registration_code(
            db,
            email=email_value,
            request_ip=_request_ip(request),
            turnstile_token=payload.turnstile_token,
        )
    except email_service.TurnstileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except email_service.EmailRateLimited as exc:
        raise HTTPException(
            status_code=429, detail=str(exc), headers={"Retry-After": str(exc.retry_after)}
        ) from exc
    except email_service.EmailDeliveryError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    response: dict[str, Any] = {
        "ok": True,
        "message": f"验证码已发送至 {email_value}，请查收邮箱（含垃圾箱）。",
        "cooldown_seconds": result["cooldown_seconds"],
    }
    # 仅本地开发且未配置 SMTP 时回传，方便本地联调；生产永不返回
    if result.get("dev_code"):
        response["dev_code"] = result["dev_code"]
    return response


@router.get("/me", response_model=MeResponse)
def me(ctx: RequiredUser, db: DbSession) -> MeResponse:
    """当前身份。前端用它校验登录态是否仍然有效。"""
    return MeResponse(
        user_id=ctx.user_id or "",
        display_name=ctx.display_name,
        role_codes=ctx.role_codes,
        capabilities=list(ctx.capabilities.keys()),
    )


# ══════════════════════════════════════════════════════════════
# 账号恢复（V1.0 M16）
#
# 没有邮件服务，所以走「线下核验 + 一次性码」：
#   ① 用户在登录页点「忘记密码」→ 登记一条重置申请
#   ② 管理员在管理端看到申请 → 核验身份后批准 → 生成一次性重置码（30 分钟有效）
#   ③ 用户凭码设置新密码
#
# 三条规矩：
#   · 申请接口**不暴露账号是否存在**（无论查没查到都返回同一句话）
#   · 码只能用一次、会过期
#   · 改密后旧 token 立即失效（users.password_changed_at）
# ══════════════════════════════════════════════════════════════
RESET_CODE_TTL_MINUTES = 30


class PasswordResetRequestBody(BaseModel):
    account: str = Field(min_length=1, max_length=128, description="邮箱或用户名")
    note: str = Field(default="", max_length=500)


class PasswordResetConfirmBody(BaseModel):
    account: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=32)
    new_password: str = Field(min_length=1, max_length=128)


@router.post("/password-reset/request")
def password_reset_request(
    payload: PasswordResetRequestBody, db: DbSession
) -> dict[str, Any]:
    """登记一条密码重置申请。

    **不暴露账号是否存在** —— 无论有没有这个账号，都返回同一句话。
    同一账号已有待处理/已批准的申请时不再新建（不刷屏）。
    """
    account = payload.account.strip()
    for user in _find_login_candidates(db, account):
        if user.status != "active":
            continue
        existing = db.execute(
            select(PasswordResetRequest).where(
                PasswordResetRequest.user_id == user.id,
                PasswordResetRequest.status.in_(("pending", "approved")),
            )
        ).scalars().first()
        if existing is None:
            db.add(
                PasswordResetRequest(
                    id=f"pr_{uuid.uuid4().hex[:12]}",
                    user_id=user.id,
                    status="pending",
                    note=payload.note.strip(),
                    requested_at=datetime.now(),
                )
            )
            db.commit()
        break

    return {
        "message": "如果该账号存在，重置申请已登记。请联系管理员核验身份后获取一次性重置码。"
    }


@router.post("/password-reset/confirm")
def password_reset_confirm(
    payload: PasswordResetConfirmBody, db: DbSession
) -> dict[str, Any]:
    """用一次性重置码设置新密码。

    - 码只能用一次；过期（30 分钟）即失效
    - 新密码走与注册相同的强度校验
    - 改密后旧 token 立即失效
    """
    new_password = reg.validate_password(payload.new_password)
    account = payload.account.strip()
    now = datetime.now()

    matched: tuple[User, PasswordResetRequest] | None = None
    for user in _find_login_candidates(db, account):
        rows = db.execute(
            select(PasswordResetRequest)
            .where(
                PasswordResetRequest.user_id == user.id,
                PasswordResetRequest.status == "approved",
            )
            .order_by(PasswordResetRequest.reviewed_at.desc())
        ).scalars().all()
        for req in rows:
            if (
                req.code_hash
                and req.code_expires_at is not None
                and req.code_expires_at >= now
                and verify_password(payload.code.strip(), req.code_hash)
            ):
                matched = (user, req)
                break
        if matched is not None:
            break

    if matched is None:
        raise HTTPException(
            status_code=400, detail="重置码不正确或已过期，请重新向管理员申请。"
        )

    user, req = matched
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now
    user.updated_at = now
    req.status = "used"
    req.used_at = now
    record_audit(
        db,
        actor_type="user",
        actor_id=user.id,
        action="auth.password_reset",
        target_type="user",
        target_id=user.id,
        reason="使用一次性重置码重置密码",
        result="密码已重置，旧登录凭证立即失效",
    )
    return {"message": "密码已重置，请用新密码登录。"}


# ══════════════════════════════════════════════════════════════
# 协议版本（R05）
#
# 注册只校验 agreement=True 不记版本 —— 协议改版后无法证明用户同意的是哪一版。
# 现在：注册落 user_agreements(user_id, version, agreed_at)；
# 已登录用户可用 POST /agreement 确认当前版本（改版后重新同意，幂等）。
# ══════════════════════════════════════════════════════════════
class AgreementAcceptRequest(BaseModel):
    version: str | None = Field(
        default=None, max_length=32, description="同意的协议版本（缺省为当前版本）"
    )


@router.get("/agreement")
def current_agreement() -> dict[str, Any]:
    """当前生效的协议版本（公开 —— 登录页/注册页可显示版本号）。"""
    return {
        "version": get_settings().agreement_version,
        "title": "内容规则与隐私说明",
    }


@router.post("/agreement")
def accept_agreement(
    ctx: RequiredUser, db: DbSession, payload: AgreementAcceptRequest | None = None
) -> dict[str, Any]:
    """已登录用户确认当前协议版本。幂等：重复确认不会写第二条。"""
    current = get_settings().agreement_version
    if payload is not None and payload.version and payload.version != current:
        raise HTTPException(
            status_code=409,
            detail=f"协议已更新（当前版本 {current}），请刷新页面重新阅读并同意。",
        )

    user_id = str(ctx.user_id)
    existing = db.execute(
        select(UserAgreement).where(
            UserAgreement.user_id == user_id, UserAgreement.version == current
        )
    ).scalars().first()
    if existing is not None:
        return {
            "version": current,
            "agreed_at": existing.agreed_at.isoformat(),
            "already": True,
        }

    row = UserAgreement(
        id=f"ua_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        version=current,
        agreed_at=datetime.now(),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # 并发重复确认：唯一约束兜住，按已同意返回
        db.rollback()
        existing = db.execute(
            select(UserAgreement).where(
                UserAgreement.user_id == user_id, UserAgreement.version == current
            )
        ).scalars().first()
        return {
            "version": current,
            "agreed_at": existing.agreed_at.isoformat() if existing else "",
            "already": True,
        }
    return {"version": current, "agreed_at": row.agreed_at.isoformat(), "already": False}
