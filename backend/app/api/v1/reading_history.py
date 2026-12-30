"""最近阅读 / 续读接口（批次 5 · 分项开放）。

仅本人可见：按账号 + 资源保存最近一次打开的版本、段落位置与进度。
- 资源撤权或撤回后，列表不再返回该条目（也不返回受限标题）；
- 版本变化时前端提示并回到开头（这里带上 current_version 供比对）；
- 清除历史不影响收藏与学习任务。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbSession, RequiredUser
from app.core.config import get_settings
from app.models.resources import ReadingHistory, Resource
from app.services.permission_service import can_view_resource

router = APIRouter(prefix="/api/reading-history", tags=["reading-history"])


def _require_enabled() -> None:
    if not get_settings().feature_reading_history:
        raise HTTPException(status_code=403, detail="最近阅读功能当前未开启。")


class ReadingRecordIn(BaseModel):
    version: int | None = Field(default=None, ge=1)
    paragraph: int = Field(default=0, ge=0)
    progress: float = Field(default=0, ge=0, le=1)


def _serialize(db, ctx, row: ReadingHistory, resource: Resource) -> dict[str, Any]:
    current_version = resource.published_version or resource.version
    author = None
    if resource.author_id:
        from app.models.users import User

        user = db.get(User, resource.author_id)
        author = (user.display_name if user else None) or "作者未公开"
    return {
        "resource_id": resource.id,
        "title": resource.title,
        "resource_type": resource.resource_type,
        "author_name": author or "作者未公开",
        "cover_title": resource.cover_title,
        "cover_template": resource.cover_template,
        "cover_url": resource.cover_url,
        "summary": resource.summary or "",
        "version": row.version,
        "current_version": current_version,
        "version_changed": bool(row.version and current_version and row.version != current_version),
        "paragraph": row.paragraph or 0,
        "progress": round(float(row.progress or 0), 4),
        "opened_at": row.opened_at.isoformat() if row.opened_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("")
def list_reading_history(
    ctx: RequiredUser,
    db: DbSession,
    limit: int = Query(12, ge=1, le=50),
) -> dict[str, Any]:
    """本人最近阅读（按最近打开时间倒序）；无权查看的条目直接排除。"""
    _require_enabled()
    rows = db.execute(
        select(ReadingHistory)
        .where(ReadingHistory.user_id == ctx.user_id)
        .order_by(ReadingHistory.updated_at.desc(), ReadingHistory.resource_id.desc())
        .limit(limit * 2)
    ).scalars().all()
    items: list[dict[str, Any]] = []
    for row in rows:
        resource = db.get(Resource, row.resource_id)
        if resource is None or not can_view_resource(ctx, resource):
            continue
        items.append(_serialize(db, ctx, row, resource))
        if len(items) >= limit:
            break
    return {"total": len(items), "items": items}


@router.get("/{resource_id}")
def get_reading_record(resource_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """读取本人对某资源的最近阅读记录；没有记录返回 found=false。"""
    _require_enabled()
    row = db.get(ReadingHistory, (ctx.user_id, resource_id))
    if row is None:
        return {"found": False, "resource_id": resource_id}
    resource = db.get(Resource, resource_id)
    if resource is None or not can_view_resource(ctx, resource):
        return {"found": False, "resource_id": resource_id}
    out = _serialize(db, ctx, row, resource)
    out["found"] = True
    return out


@router.put("/{resource_id}")
def record_reading(
    resource_id: str,
    payload: ReadingRecordIn,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """记录或更新本人对某资源的最近阅读位置。资源不可见时返回 404。"""
    _require_enabled()
    resource = db.get(Resource, resource_id)
    if resource is None or not can_view_resource(ctx, resource):
        raise HTTPException(status_code=404, detail="资源不存在或当前不可见")
    now = datetime.now()
    row = db.get(ReadingHistory, (ctx.user_id, resource_id))
    if row is None:
        row = ReadingHistory(
            user_id=ctx.user_id,
            resource_id=resource_id,
            version=payload.version,
            paragraph=payload.paragraph,
            progress=payload.progress,
            opened_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.version = payload.version
        row.paragraph = payload.paragraph
        row.progress = payload.progress
        row.opened_at = now
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return _serialize(db, ctx, row, resource)


@router.delete("/{resource_id}")
def delete_reading_record(resource_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """移除单条最近阅读记录。"""
    _require_enabled()
    row = db.get(ReadingHistory, (ctx.user_id, resource_id))
    if row is not None:
        db.delete(row)
        db.commit()
    return {"resource_id": resource_id, "removed": True}


@router.delete("")
def clear_reading_history(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """清空本人最近阅读；不影响收藏与学习任务。"""
    _require_enabled()
    rows = db.execute(
        select(ReadingHistory).where(ReadingHistory.user_id == ctx.user_id)
    ).scalars().all()
    for row in rows:
        db.delete(row)
    db.commit()
    return {"cleared": len(rows)}
