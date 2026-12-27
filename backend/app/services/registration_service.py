"""账号注册服务。

## 为什么注册只建学生账号

设计书 §9.1：「前端传入的角色不可信 —— 角色由服务端根据账号实际拥有的角色决定」。
因此注册接口**不接收 role 字段**，一律建 `student` 基础角色。

教师与平台管理员由管理员在「账号与权限」里授予基础角色
（`POST /api/admin/accounts/{user_id}/action`，action=assign + role_code）。

这是 2026-12-03 的产品决策（对应设计书 §20.1「用户身份与校内范围」待确认项）：

- **D1 注册能否自助选教师/管理员？** → 不能。一律 student。
- **D2 教师/管理员账号从哪来？** → 管理员在账号列表里授予基础角色。
- **D3 「学校/院系」是否入库？** → 暂不入库。表单里去掉该字段，
  以后要加再改表结构（避免为了一个低频字段做迁移）。

## 这个模块负责什么

- 邮箱格式与密码强度校验（可读的拒绝理由，不是「注册失败」）
- 邮箱唯一性查重（应用层查重 → 409，而不是撞 DB 约束报 500）
- 建 `User` + `UserRole(student)`
- `IntegrityError` 兜底 → 并发注册同一邮箱时返回 409 而不是 500
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ValidationFailed
from app.models.agreement import UserAgreement
from app.models.users import Role, User, UserRole
from app.services.auth_service import hash_password

# 校园邮箱：本地部分 + 域名 + 顶级域。刻意宽松 —— 学校的真实域名规则由学校定，
# 这里只拦明显不是邮箱的东西。
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def normalize_email(email: str) -> str:
    """邮箱归一化：小写去空格。"""
    return (email or "").strip().lower()


def validate_email(email: str) -> str:
    """校验并返回归一化后的邮箱。"""
    value = normalize_email(email)
    if not value:
        raise ValidationFailed("请填写校园邮箱。")
    if len(value) > 255:
        raise ValidationFailed("邮箱过长。")
    if not EMAIL_PATTERN.match(value):
        raise ValidationFailed("邮箱格式不正确，请填写类似 name@campus.edu 的地址。")
    return value


def validate_password(password: str) -> str:
    """校验密码强度。

    **至少 8 位，且包含字母与数字** —— 登录页那个「密码强度」进度条
    早前算了却没人读，这里让它真正生效。
    """
    value = password or ""
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValidationFailed(f"密码至少需要 {MIN_PASSWORD_LENGTH} 位字符。")
    if len(value) > MAX_PASSWORD_LENGTH:
        raise ValidationFailed(f"密码不能超过 {MAX_PASSWORD_LENGTH} 位字符。")
    if not re.search(r"[A-Za-z]", value):
        raise ValidationFailed("密码需要包含字母。")
    if not re.search(r"\d", value):
        raise ValidationFailed("密码需要包含数字。")
    return value


def validate_display_name(display_name: str) -> str:
    """校验显示名称。

    **允许重名** —— 显示名称是给人看的，不当登录凭据用。
    重名带来的登录歧义由 `auth.login` 侧用密码消歧处理（见 auth.py）。
    """
    value = (display_name or "").strip()
    if not value:
        raise ValidationFailed("请填写平台显示名称。")
    if len(value) > 128:
        raise ValidationFailed("显示名称不能超过 128 个字符。")
    return value


def _student_role(db: Session) -> Role:
    """取 student 基础角色；没有就建一个（角色表由 seed 维护，这里兜底）。"""
    role = db.query(Role).filter(Role.code == "student").first()
    if role is None:
        role = Role(
            id=f"role_student",
            code="student",
            name="学生",
            description="注册账号的默认基础角色",
        )
        db.add(role)
        db.flush()
    return role


def email_taken(db: Session, email: str) -> bool:
    """该邮箱是否已被注册。"""
    return (
        db.query(User.id).filter(User.email == normalize_email(email)).first() is not None
    )


def create_student_account(
    db: Session,
    *,
    email: str,
    display_name: str,
    password: str,
    granted_by: str | None = None,
    agreement_version: str | None = None,
) -> User:
    """注册一个学生账号。

    邮箱已存在 → 409（`ConflictError`）。

    `agreement_version`：注册时同意的协议版本（来自配置 `AGREEMENT_VERSION`）。
    传了就落一条 `user_agreements` 记录 —— 早前只校验 `agreement=True`，
    **没记同意了哪一版**，协议改版后无法证明用户同意的是旧版还是新版。
    """
    email_value = validate_email(email)
    name_value = validate_display_name(display_name)
    password_value = validate_password(password)

    if email_taken(db, email_value):
        raise ConflictError("该邮箱已注册，请直接登录或联系管理员重置密码。")

    user = User(
        id=f"u_{uuid.uuid4().hex[:12]}",
        display_name=name_value,
        email=email_value,
        password_hash=hash_password(password_value),
        status="active",
        violations=0,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db.add(user)
    db.flush()

    db.add(
        UserRole(
            user_id=user.id,
            role_id=_student_role(db).id,
            granted_by=granted_by,
            granted_at=datetime.now(),
        )
    )

    # 协议版本记录（R05）：与账号、角色同一事务，注册成功即有据可查
    if agreement_version:
        db.add(
            UserAgreement(
                id=f"ua_{uuid.uuid4().hex[:16]}",
                user_id=user.id,
                version=agreement_version,
                agreed_at=datetime.now(),
            )
        )

    try:
        db.commit()
    except IntegrityError as exc:
        # 并发注册同一邮箱：DB 唯一索引兜住了，但要转成 409 而不是 500
        db.rollback()
        raise ConflictError("该邮箱已注册，请直接登录或联系管理员重置密码。") from exc

    db.refresh(user)
    return user


def grant_base_role(
    db: Session,
    *,
    user_id: str,
    role_code: str,
    granted_by: str | None = None,
) -> str:
    """给已有账号授予基础角色（teacher / admin）。

    注册出来的账号永远是 student；教师与管理员从这里来。

    幂等：重复授予不会产生第二行，也不会报错。
    """
    if role_code not in ("student", "teacher", "admin"):
        raise ValidationFailed(f"不支持的基础角色：{role_code}")

    role = db.query(Role).filter(Role.code == role_code).first()
    if role is None:
        role = Role(id=f"role_{role_code}", code=role_code, name=role_code)
        db.add(role)
        db.flush()

    existing = (
        db.query(UserRole)
        .filter(UserRole.user_id == user_id, UserRole.role_id == role.id)
        .first()
    )
    if existing is not None:
        return f"账号已具备「{role_code}」角色"

    db.add(
        UserRole(
            user_id=user_id,
            role_id=role.id,
            granted_by=granted_by,
            granted_at=datetime.now(),
        )
    )
    return f"已授予基础角色「{role_code}」"


def revoke_base_role(
    db: Session,
    *,
    user_id: str,
    role_code: str,
) -> str:
    """撤销基础角色。

    **不能撤销最后一个 student** —— 否则账号会失去一切身份，
    既进不去也回不来（只能由管理员在库里救）。
    """
    if role_code == "student":
        remaining = (
            db.query(UserRole)
            .join(Role)
            .filter(UserRole.user_id == user_id, Role.code == "student")
            .count()
        )
        if remaining <= 1:
            raise ValidationFailed("不能撤销账号的学生角色 —— 账号将失去全部身份。")

    role = db.query(Role).filter(Role.code == role_code).first()
    if role is None:
        raise ValidationFailed(f"不存在的基础角色：{role_code}")

    deleted = (
        db.query(UserRole)
        .filter(UserRole.user_id == user_id, UserRole.role_id == role.id)
        .delete(synchronize_session=False)
    )
    if not deleted:
        raise ValidationFailed(f"账号没有「{role_code}」角色。")
    return f"已撤销基础角色「{role_code}」"
