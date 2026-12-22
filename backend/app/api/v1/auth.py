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

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.api.deps import DbSession, RequiredUser
from app.models.users import User, UserRole
from app.services import registration_service as reg
from app.services.auth_service import create_access_token, verify_password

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
    if not get_settings().local_mode:
        raise HTTPException(status_code=403, detail="暂不开放自行注册，请联系管理员核验身份并开通账号。")
    if not payload.agreement:
        raise HTTPException(status_code=422, detail="请先确认已阅读内容规则与隐私说明。")

    user = reg.create_student_account(
        db,
        email=payload.email,
        display_name=payload.display_name,
        password=payload.password,
    )
    result = _issue(db, user)
    return RegisterResponse(**result.model_dump())


@router.get("/me", response_model=MeResponse)
def me(ctx: RequiredUser, db: DbSession) -> MeResponse:
    """当前身份。前端用它校验登录态是否仍然有效。"""
    return MeResponse(
        user_id=ctx.user_id or "",
        display_name=ctx.display_name,
        role_codes=ctx.role_codes,
        capabilities=list(ctx.capabilities.keys()),
    )
