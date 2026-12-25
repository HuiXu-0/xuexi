"""API 依赖。

**关键**：用户上下文由服务端解析，前端传来的任何身份声明都不可信
（设计书 §9.1）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AuthRequired
from app.models.users import User
from app.services.auth_service import token_issued_at, user_id_from_token
from app.services.permission_service import UserContext, load_user_context

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> UserContext:
    """解析当前用户上下文。

    未带凭证时返回**访客上下文**（不是抛错）——
    公开内容对访客可见，这是设计书 §3.1「访客：浏览允许公开的内容」。
    """
    if not authorization:
        return load_user_context(db, None)

    token = authorization.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()

    user_id = user_id_from_token(token)
    ctx = load_user_context(db, user_id)
    if not ctx.is_authenticated:
        raise AuthRequired()
    # 改密后旧 token 立即失效（V1.0 M16 账号恢复）：
    # 签发时间早于 password_changed_at 的 token 不再放行 —— 别人拿旧 token 进不来。
    user = db.get(User, user_id)
    if user is not None and user.password_changed_at is not None:
        if token_issued_at(token) < int(user.password_changed_at.timestamp() * 1000):
            raise AuthRequired("密码已修改，请重新登录。")
    return ctx


CurrentUser = Annotated[UserContext, Depends(get_current_user)]


def get_required_user(ctx: CurrentUser) -> UserContext:
    """要求必须登录（写操作用）。"""
    if not ctx.is_authenticated:
        raise AuthRequired()
    return ctx


RequiredUser = Annotated[UserContext, Depends(get_required_user)]
