"""笔记双版本服务（批次 3 · 安全修订）。

## 为什么不直接改资源主表

早前 `PATCH /api/resources/{id}/note` 直接把主表改成 `draft`、清空 `published_at`
并原地覆盖标题/正文 —— 作者一旦点「保存修订」，读者收藏、搜索、原链接立刻就
读不到已发布的第 1 版了；旧审核任务也可能把作者后来改的新稿放出去。

现在分成两层（设计书「同一篇笔记的两个版本」）：

- **资源主表 + resource_notes**：始终保存**当前可展示的已发布内容**，读者只读这里；
- **resource_note_versions**：工作稿与历史版本（标题/摘要/正文/封面/可见范围/许可/来源/标签），
  状态 `draft → submitted（冻结快照）→ published / returned / rejected / superseded / withdrawn`。

关键规则：
1. 保存只写工作稿（新版本号 = `resources.version + 1`），不动已发布内容与排序时间；
2. 送审冻结该版快照，审核通过时把**该版本**内容写入主表并把 `published_version` 指向它；
3. 退回/拒绝只影响该修订：若已有已发布版本，主表保持已发布内容不受影响；
4. 收窄可见范围立即生效（限制在读），扩大受众必须经过审核；
5. 撤回/停展清掉发布指向，读者立即不可访问；
6. 迁移只为「确认已发布」的旧笔记建立发布指向，不推测恢复草稿/退回/隐藏内容。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.resources import (
    Resource,
    ResourceNote,
    ResourceNoteVersion,
    ResourceTag,
    Tag,
)

# 工作稿状态（尚未成为已发布内容）
WORK_STATES = ("draft", "submitted", "returned", "rejected")
# 版本状态 → 前端展示用的内容状态（与资源 status 词表对齐）
WORK_STATUS = {
    "draft": "draft",
    "submitted": "review",
    "returned": "returned",
    "rejected": "removed",
}
VISIBILITY_RANK = {"private": 0, "members": 1, "campus": 2, "public": 3}


def _tags(raw: str | list[str] | None) -> list[str]:
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [str(t).strip() for t in value if str(t).strip()] if isinstance(value, list) else []


def _version_id(resource_id: str, version: int) -> str:
    return f"rnv_{resource_id}_{version}"[:128]


def get_version(db: Session, resource_id: str, version: int) -> ResourceNoteVersion | None:
    return db.scalar(
        select(ResourceNoteVersion).where(
            ResourceNoteVersion.resource_id == resource_id,
            ResourceNoteVersion.version == version,
        )
    )


def current_work_version(db: Session, resource: Resource) -> ResourceNoteVersion | None:
    """当前工作稿：优先取与 resources.version 对应且仍处于工作态的那一版。"""
    if resource.resource_type != "platform_note":
        return None
    row = get_version(db, resource.id, resource.version)
    if row is not None and row.state in WORK_STATES:
        return row
    floor = resource.published_version or 0
    rows = db.execute(
        select(ResourceNoteVersion)
        .where(
            ResourceNoteVersion.resource_id == resource.id,
            ResourceNoteVersion.state.in_(WORK_STATES),
            ResourceNoteVersion.version > floor,
        )
        .order_by(ResourceNoteVersion.version.desc())
    ).scalars().all()
    return rows[0] if rows else None


def latest_work_by_resource(
    db: Session, resource_ids: list[str]
) -> dict[str, ResourceNoteVersion]:
    """批量取「我的内容」列表里每篇笔记的当前工作稿（避免逐条查询）。"""
    if not resource_ids:
        return {}
    rows = db.execute(
        select(ResourceNoteVersion)
        .where(
            ResourceNoteVersion.resource_id.in_(resource_ids),
            ResourceNoteVersion.state.in_(WORK_STATES),
        )
        .order_by(ResourceNoteVersion.resource_id.asc(), ResourceNoteVersion.version.desc())
    ).scalars().all()
    out: dict[str, ResourceNoteVersion] = {}
    for row in rows:
        out.setdefault(row.resource_id, row)
    return out


def save_working_version(
    db: Session,
    resource: Resource,
    version: int,
    *,
    title: str,
    summary: str,
    body: str,
    cover_title: str | None,
    cover_template: str | None,
    cover_url: str | None,
    visibility: str,
    license_code: str,
    source_note: str | None,
    tags: list[str],
    state: str = "draft",
    content_format: str = "plain",
) -> ResourceNoteVersion:
    """写入/更新某个版本号的工作稿；更早的未定稿标记为 superseded（保留历史）。"""
    row = get_version(db, resource.id, version)
    now = datetime.now()
    if row is None:
        row = ResourceNoteVersion(
            id=_version_id(resource.id, version),
            resource_id=resource.id,
            version=version,
            title=title.strip(),
            summary=summary.strip(),
            body=body,
            content_format=content_format,
            cover_title=cover_title,
            cover_template=cover_template,
            cover_url=cover_url,
            visibility=visibility,
            license_code=license_code,
            source_note=source_note,
            tags=json.dumps(tags, ensure_ascii=False),
            state=state,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.title = title.strip()
        row.summary = summary.strip()
        row.body = body
        row.content_format = content_format
        row.cover_title = cover_title
        row.cover_template = cover_template
        row.cover_url = cover_url
        row.visibility = visibility
        row.license_code = license_code
        row.source_note = source_note
        row.tags = json.dumps(tags, ensure_ascii=False)
        row.state = state
        row.updated_at = now

    # 更早的未定稿不再作为可编辑/送审版本，但保留为历史记录
    older = db.execute(
        select(ResourceNoteVersion).where(
            ResourceNoteVersion.resource_id == resource.id,
            ResourceNoteVersion.version < version,
            ResourceNoteVersion.state.in_(("draft", "submitted")),
        )
    ).scalars().all()
    for old in older:
        old.state = "superseded"
    db.flush()
    return row


def create_initial_version(
    db: Session,
    resource: Resource,
    *,
    body: str,
    tags: list[str],
    content_format: str = "plain",
) -> ResourceNoteVersion:
    """首存：为新建笔记建立第 1 版工作稿，与资源主表内容一致。"""
    return save_working_version(
        db,
        resource,
        resource.version,
        title=resource.title,
        summary=resource.summary or "",
        body=body,
        content_format=content_format,
        cover_title=resource.cover_title,
        cover_template=resource.cover_template,
        cover_url=resource.cover_url,
        visibility=resource.visibility,
        license_code=resource.license_code,
        source_note=resource.source_note,
        tags=tags,
        state="draft",
    )


def version_snapshot(row: ResourceNoteVersion) -> dict[str, str]:
    """与 moderation_service.resource_snapshot 同形（审核案件快照用）。"""
    return {
        "title": row.title,
        "summary": row.summary or "",
        "body": row.body or "",
        "content_format": row.content_format or "plain",
        "url": "",
        "source_note": row.source_note or "",
        "visibility": row.visibility,
        "license_code": row.license_code,
    }


def _sync_tags(db: Session, resource: Resource, names: list[str]) -> None:
    db.query(ResourceTag).filter(ResourceTag.resource_id == resource.id).delete()
    for name in dict.fromkeys(t.strip() for t in names if t and t.strip()):
        tag = db.query(Tag).filter(Tag.name == name, Tag.tag_group == "tech").first()
        if tag is None:
            tag = Tag(
                id=f"tag_{uuid.uuid4().hex[:8]}",
                name=name,
                tag_group="tech",
                status="active",
            )
            db.add(tag)
            db.flush()
        db.add(ResourceTag(resource_id=resource.id, tag_id=tag.id))


def apply_published(
    db: Session,
    resource: Resource,
    version_row: ResourceNoteVersion,
    *,
    now: datetime | None = None,
) -> None:
    """把某一版内容写入资源主表并设为已发布版本（读者立即看到该版）。"""
    ts = now or datetime.now()
    published_rows = db.execute(
        select(ResourceNoteVersion).where(
            ResourceNoteVersion.resource_id == resource.id,
            ResourceNoteVersion.state == "published",
        )
    ).scalars().all()
    for other in published_rows:
        if other.id != version_row.id:
            other.state = "superseded"

    tags = _tags(version_row.tags)
    resource.title = version_row.title
    resource.summary = version_row.summary or ""
    resource.cover_title = version_row.cover_title
    resource.cover_template = version_row.cover_template
    resource.cover_url = version_row.cover_url
    resource.visibility = version_row.visibility
    resource.license_code = version_row.license_code
    resource.source_note = version_row.source_note
    # 检索文本包含正文前 2000 字：按独有词搜正文也能命中（受控长度避免列过长）
    resource.ft_search_text = (
        f"{version_row.title} {version_row.summary or ''} {' '.join(tags)} "
        f"{(version_row.body or '')[:2000]}"
    )
    if resource.note is None:
        db.add(
            ResourceNote(
                resource_id=resource.id,
                body=version_row.body,
                content_format=version_row.content_format or "plain",
            )
        )
    else:
        resource.note.body = version_row.body
        resource.note.content_format = version_row.content_format or "plain"
    _sync_tags(db, resource, tags)

    resource.published_version = version_row.version
    resource.status = "published"
    resource.published_at = ts
    resource.updated_at = ts
    version_row.state = "published"
    version_row.published_at = ts
    version_row.updated_at = ts
    db.flush()


def try_publish_submitted(db: Session, resource: Resource, case) -> bool:
    """审核通过时发布案件绑定的那一版；返回是否已按版本发布。"""
    if resource.resource_type != "platform_note":
        return False
    row = get_version(db, resource.id, case.content_version)
    if row is None or row.state != "submitted":
        return False
    apply_published(db, resource, row)
    return True


def backfill_published_pointers(db: Session) -> int:
    """旧库迁移：只为「确认已发布」的笔记建立发布指向（不推测恢复其他状态）。"""
    rows = db.execute(
        select(Resource).where(
            Resource.resource_type == "platform_note",
            Resource.status == "published",
            Resource.published_version.is_(None),
        )
    ).scalars().all()
    count = 0
    for r in rows:
        if get_version(db, r.id, r.version) is None:
            tags = [rt.tag.name for rt in r.tags if rt.tag]
            body = r.note.body if r.note is not None else (r.summary or "")
            db.add(
                ResourceNoteVersion(
                    id=_version_id(r.id, r.version),
                    resource_id=r.id,
                    version=r.version,
                    title=r.title,
                    summary=r.summary or "",
                    body=body or "",
                    content_format=(r.note.content_format if r.note is not None else "plain") or "plain",
                    cover_title=r.cover_title,
                    cover_template=r.cover_template,
                    cover_url=r.cover_url,
                    visibility=r.visibility,
                    license_code=r.license_code,
                    source_note=r.source_note,
                    tags=json.dumps(tags, ensure_ascii=False),
                    state="published",
                    created_at=r.created_at or datetime.now(),
                    updated_at=r.updated_at or datetime.now(),
                    published_at=r.published_at or r.updated_at or datetime.now(),
                )
            )
        r.published_version = r.version
        body_text = r.note.body if r.note is not None else ""
        base_text = r.ft_search_text or f"{r.title} {r.summary or ''}"
        if body_text and body_text[:200] not in base_text:
            r.ft_search_text = f"{base_text} {body_text[:2000]}"
        count += 1
    if count:
        db.commit()
    return count


def overlay_card(card: dict[str, Any], row: ResourceNoteVersion) -> dict[str, Any]:
    """作者视角卡片：以工作稿内容覆盖展示字段（读者接口不使用本函数）。"""
    out = dict(card)
    out["title"] = row.title
    out["summary"] = row.summary or ""
    out["body"] = row.body or ""
    out["content_format"] = row.content_format or "plain"
    out["cover_title"] = row.cover_title
    out["cover_template"] = row.cover_template
    out["cover_url"] = row.cover_url
    out["visibility"] = row.visibility
    out["license_code"] = row.license_code
    out["source_note"] = row.source_note
    out["tags"] = _tags(row.tags)
    out["status"] = WORK_STATUS.get(row.state, row.state)
    out["working_version"] = row.version
    out["working_state"] = row.state
    out["working_updated_at"] = row.updated_at.isoformat() if row.updated_at else None
    out["has_unpublished_changes"] = bool(
        card.get("published_version") and row.version > (card.get("published_version") or 0)
    )
    return out
