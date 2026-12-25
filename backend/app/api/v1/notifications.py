"""站内通知接口（V1.0 M16）。

设计书 §10.5：审核结论、入组结果、公告等要送达正确用户。
- 列表只返回**当前登录用户自己的**通知
- 已读状态跨会话保存（`read_at` 落库）
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import DbSession, RequiredUser
from app.services import notification_service as svc

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_notifications(
    ctx: RequiredUser,
    db: DbSession,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """我的通知（最新在前）+ 未读数。"""
    return svc.list_for_user(db, ctx.user_id, limit=limit, offset=offset)


@router.post("/read-all")
def read_all_notifications(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """把我未读的通知全部标为已读。"""
    updated = svc.mark_all_read(db, ctx.user_id)
    return {"updated": updated}


@router.post("/{notification_id}/read")
def read_notification(notification_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """标一条通知为已读。

    别人的通知查不到 → 404（不泄露「这个 ID 存在」）。
    """
    row = svc.mark_read(db, ctx.user_id, notification_id)
    if row is None:
        raise HTTPException(status_code=404, detail="通知不存在")
    return {
        "id": row.id,
        "read": True,
        "read_at": row.read_at.isoformat() if row.read_at else None,
    }
