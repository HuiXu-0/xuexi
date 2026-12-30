"""站内通知服务（V1.0 M16）。

设计书 §10.5：审核结论、入组结果、公告等要送达正确用户。

## 设计要点

**1. 与业务同一个事务。**
`notify()` 只 `db.add`，**不 commit**。调用方随后调用 `record_audit`
（它内部会 commit）或显式 commit，通知和业务结果一起成功或一起回滚。
不能出现「业务没成、通知先发」。

**2. 重复操作不重复发。**
`dedupe_key` + `UNIQUE(user_id, dedupe_key)`：同一个业务结果对同一用户只发一次。
重复调用 `notify` 时先查一次已存在就返回 None（调用方可以在重试路径里安全重放）。

**3. 只是「告知」，不是权限后门。**
`link` 是前端路由，用户点进去照样走接口的权限校验 ——
被移出小组后点小组公告，看到的还是「无权访问」。
通知列表本身按 `user_id` 过滤，拿不到别人的通知。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.resources import ForumGroup, ForumGroupMember
from app.models.teacher_ops import TeacherNotice

# 通知类型（前端可按这个分组显示）
KIND_LABELS: dict[str, str] = {
    "join_request_result": "入组结果",
    "group_notice": "小组公告",
    "moderation_result": "审核结果",
    "appeal_result": "申诉结果",
    "report_result": "举报结果",
    "authorization_remind": "展示范围提醒",
    "teacher_confirmation": "教师资格确认",
    "forum_reply": "帖子回复",
}


def notify(
    db: Session,
    *,
    user_id: str | None,
    kind: str,
    title: str,
    body: str = "",
    link: str = "",
    ref_type: str = "",
    ref_id: str = "",
    dedupe_key: str | None = None,
) -> Notification | None:
    """给一个用户写一条站内通知。

    返回 None 表示没发：没有接收人，或同一 `dedupe_key` 已经发过。

    ⚠️ 同一事务内连续给同一用户发同样 `dedupe_key` 的通知时，
    第一次 `notify()` 之后要 `db.flush()` 才能让第二次的查重看见。
    """
    if not user_id:
        return None
    if dedupe_key:
        exists = db.execute(
            select(Notification.id).where(
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
            )
        ).first()
        if exists:
            return None

    row = Notification(
        id=f"ntf_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        kind=kind,
        title=title[:255],
        body=body or "",
        link=link or "",
        ref_type=ref_type or "",
        ref_id=ref_id or "",
        dedupe_key=dedupe_key,
        created_at=datetime.now(),
    )
    db.add(row)
    return row


def _notice_unavailable() -> dict[str, Any]:
    return {"available": False, "path": "", "message": "这条公告现已不可查看"}


def _group_notice_target(db: Session, user_id: str, ref_id: str) -> dict[str, Any]:
    """按当前成员资格与公告状态解析小组公告目标（不返回受限正文）。"""
    if not ref_id:
        return _notice_unavailable()
    notice = db.get(TeacherNotice, ref_id)
    now = datetime.now()
    if notice is None or notice.state != "published" or not notice.group_id:
        return _notice_unavailable()
    if notice.published_at is not None and notice.published_at > now:
        return _notice_unavailable()
    if notice.expires_at is not None and notice.expires_at <= now:
        return _notice_unavailable()
    group = db.get(ForumGroup, notice.group_id)
    if group is None or group.status != "active":
        return _notice_unavailable()
    member = db.scalar(
        select(ForumGroupMember.id).where(
            ForumGroupMember.group_id == group.id,
            ForumGroupMember.user_id == user_id,
        )
    )
    if member is None:
        return _notice_unavailable()
    return {
        "available": True,
        "path": f"/forum?group={group.id}&notice={notice.id}",
        "message": "",
    }


def _default_target(row: Notification) -> dict[str, Any]:
    link = row.link or ""
    if isinstance(link, str) and link.startswith("/") and not link.startswith("//"):
        return {"available": True, "path": link, "message": ""}
    return {"available": True, "path": "/profile", "message": ""}


def list_for_user(
    db: Session, user_id: str, *, limit: int = 50, offset: int = 0
) -> dict[str, Any]:
    """我的通知列表（最新在前），带总数与未读数。"""
    where = Notification.user_id == user_id
    total = db.scalar(select(func.count()).select_from(Notification).where(where)) or 0
    unread = (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(where, Notification.read_at.is_(None))
        )
        or 0
    )
    rows = db.execute(
        select(Notification)
        .where(where)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    ).scalars().all()
    items = []
    for r in rows:
        if r.kind == "group_notice":
            # 历史通知可能复制过组名/标题/正文，列表一律只给通用事件与引用；
            # 能否查看由 target 按当前成员资格与公告状态决定。
            target = _group_notice_target(db, user_id, r.ref_id)
            title = "小组发布了新公告"
            body = ""
            link = target["path"] if target["available"] else "/forum"
        else:
            target = _default_target(r)
            title = r.title
            body = r.body
            link = r.link
        items.append({
            "id": r.id,
            "kind": r.kind,
            "kind_label": KIND_LABELS.get(r.kind, r.kind),
            "title": title,
            "body": body,
            "link": link,
            "ref_type": r.ref_type,
            "ref_id": r.ref_id,
            "target": target,
            "read": r.read_at is not None,
            "read_at": r.read_at.isoformat() if r.read_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })
    return {"total": total, "unread": unread, "items": items}


def mark_read(db: Session, user_id: str, notification_id: str) -> Notification | None:
    """把一条通知标为已读。

    只能操作**自己的**通知 —— 查 `user_id` 条件，查不到就是 None（调用方返回 404）。
    """
    row = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
        )
    )
    if row is None:
        return None
    if row.read_at is None:
        row.read_at = datetime.now()
        db.commit()
    return row


def mark_all_read(db: Session, user_id: str) -> int:
    """把我未读的通知全部标为已读，返回更新条数。"""
    rows = db.execute(
        select(Notification).where(
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
    ).scalars().all()
    now = datetime.now()
    for r in rows:
        r.read_at = now
    if rows:
        db.commit()
    return len(rows)
