"""资源服务。

对应设计书 §3.1 的 ResourceService。

职责：
- 资源详情、状态、分类、标签、来源、授权信息；
- **把 SearchCandidate 转成展示用的 ResourceCard** —— 卡片字段全部来自数据库，
  不接受模型生成的 ID、标题或 URL（设计书 §4.5 第五步）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import PermissionDenied, ResourceNotFound
from app.models.resources import (
    Resource,
    ResourceCompetition,
    ResourceExternal,
    ResourceNote,
    ResourceOfficialNotice,
    ResourceProjectCase,
)
from app.services import note_version_service
from app.services.permission_service import (
    SCOPE_ALL,
    SCOPE_MINE,
    SCOPE_PUBLISHED,
    UserContext,
    can_view_resource,
)


def get_resource(db: Session, resource_id: str) -> Resource | None:
    return db.get(Resource, resource_id)


def require_visible_resource(
    db: Session, ctx: UserContext, resource_id: str
) -> Resource:
    """取资源并校验可见性。无权访问时返回 404 而非 403 ——
    直接报「无权限」等于确认了该资源存在，泄露信息。"""
    resource = get_resource(db, resource_id)
    if resource is None or not can_view_resource(ctx, resource):
        raise ResourceNotFound()
    return resource


def build_resource_card(
    db: Session,
    ctx: UserContext,
    resource: Resource,
    *,
    author_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """组装展示卡片。

    字段对应设计书 §4.3「每项结果应尽可能展示标题、内容类型、简短摘要、
    相关标签、作者/来源、更新时间或有效状态，以及可访问的详情入口」。
    """
    tags = [rt.tag.name for rt in resource.tags if rt.tag]
    author_name = None
    if author_names is not None:
        author_name = author_names.get(resource.author_id or "", "作者未公开")
    elif resource.author_id:
        from app.models.users import User

        author = db.get(User, resource.author_id)
        author_name = (author.display_name if author and author.display_name else None) or "作者未公开"
    else:
        author_name = "作者未公开"
    card: dict[str, Any] = {
        "resource_id": resource.id,
        "resource_type": resource.resource_type,
        "category_id": resource.category_id,
        "title": resource.title,
        "summary": resource.summary or "",
        "cover_title": resource.cover_title,
        "cover_template": resource.cover_template,
        "cover_url": resource.cover_url,
        "tags": tags,
        "author_id": resource.author_id,
        "author_name": author_name,
        "source_type": resource.source_type,
        "source_note": resource.source_note,
        "visibility": resource.visibility,
        "license_code": resource.license_code,
        "status": resource.status,
        "version": resource.version,
        # 双版本：published_version 是读者看到的版本；version 是作者当前工作版本号
        "published_version": resource.published_version,
        "working_version": resource.version,
        "has_unpublished_changes": False,
        "difficulty": resource.difficulty,
        "updated_at": resource.updated_at.isoformat() if resource.updated_at else None,
        "published_at": (
            resource.published_at.isoformat() if resource.published_at else None
        ),
        "last_verified_at": (
            resource.last_verified_at.isoformat() if resource.last_verified_at else None
        ),
        "access_url": f"/api/resources/{resource.id}",
    }

    # 类型特有字段
    if resource.external is not None:
        card["link_status"] = resource.external.link_status
        card["url"] = resource.external.url
        card["source_platform"] = resource.external.source_platform
    if resource.competition is not None:
        card["url"] = resource.competition.official_url
        card["organizer"] = resource.competition.organizer
        card["registration_start"] = (
            resource.competition.registration_start.isoformat()
            if resource.competition.registration_start
            else None
        )
        card["registration_end"] = (
            resource.competition.registration_end.isoformat()
            if resource.competition.registration_end
            else None
        )
        # 日期确定性必须带上 —— 不能把预计日期当作官方日期（设计书 §0.3）
        card["date_certainty"] = resource.competition.date_certainty
        # 往届属性与报名阶段独立于日期可信度（批次 4）：允许「往届参考 + 官方确认」并存
        card["edition_status"] = resource.competition.edition_status or "unknown"
        card["registration_stage"] = resource.competition.registration_stage or "unknown"
        card["categories"] = resource.competition.categories
    if resource.project_case is not None:
        card["authorization_state"] = resource.project_case.authorization_state
    if resource.notice is not None:
        card["publisher_org"] = resource.notice.publisher_org
        card["importance"] = resource.notice.importance
        card["pinned"] = resource.notice.pinned
        card["expires_at"] = (
            resource.notice.expires_at.isoformat() if resource.notice.expires_at else None
        )
    if resource.note is not None:
        card["body"] = resource.note.body
        card["content_format"] = resource.note.content_format or "plain"
    else:
        card["content_format"] = "plain"

    return card


def build_cards(
    db: Session, ctx: UserContext, resources: list[Resource]
) -> list[dict[str, Any]]:
    """批量组装卡片：作者显示名一次查询取齐，避免每条结果单独查用户表。"""
    ids = {r.author_id for r in resources if r.author_id}
    names: dict[str, str] = {}
    if ids:
        from app.models.users import User

        for uid, display_name in db.execute(
            select(User.id, User.display_name).where(User.id.in_(ids))
        ).all():
            names[uid] = display_name or "作者未公开"
    return [build_resource_card(db, ctx, r, author_names=names) for r in resources]


def related_resources(
    db: Session, ctx: UserContext, resource: Resource, limit: int = 4
) -> list[dict[str, Any]]:
    """相关推荐（批次 4 · 计划 §4.4）。

    只在**当前用户可见且已发布**的条目里找；排除自身与重复项。
    关联依据是同一分类或共同标签，仅提供导航，不改变被关联对象的可见性。
    """
    from app.models.resources import ResourceTag, Tag
    from app.services.permission_service import published_status_filter, visible_resource_filter

    my_tags = {rt.tag.name for rt in resource.tags if rt.tag}
    query = select(Resource).where(Resource.id != resource.id, published_status_filter())
    vis = visible_resource_filter(ctx)
    if vis is not None:
        query = query.where(vis)

    candidates: list[Resource] = []
    if my_tags:
        tag_ids = [t.id for t in db.execute(select(Tag).where(Tag.name.in_(my_tags))).scalars().all()]
        if tag_ids:
            linked_ids = select(ResourceTag.resource_id).where(ResourceTag.tag_id.in_(tag_ids))
            candidates = list(
                db.execute(query.where(Resource.id.in_(linked_ids)).limit(limit * 4)).scalars().all()
            )
    seen = {c.id for c in candidates}
    if len(candidates) < limit and resource.category_id:
        extra = db.execute(
            query.where(Resource.category_id == resource.category_id).limit(limit * 4)
        ).scalars().all()
        for row in extra:
            if row.id not in seen:
                candidates.append(row)
                seen.add(row.id)
    if not candidates:
        return []

    def score(row: Resource) -> tuple[int, int, str]:
        shared = len(my_tags & {rt.tag.name for rt in row.tags if rt.tag})
        same_cat = 1 if resource.category_id and row.category_id == resource.category_id else 0
        return (-shared, -same_cat, row.id)

    picked = sorted(candidates, key=score)[:limit]
    cards = build_cards(db, ctx, picked)
    for card in cards:
        shared = sorted(my_tags & set(card.get("tags") or []))
        card["related_reason"] = (
            "共同标签：" + "、".join(shared) if shared else "同一分类"
        )
    return cards


def list_resources(
    db: Session,
    ctx: UserContext,
    resource_type: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    limit: int = 50,
    offset: int = 0,
    scope: str = SCOPE_PUBLISHED,
    q: str | None = None,
    category: str | None = None,
    sort: str = "updated",
    edition: str | None = None,
    stage: str | None = None,
    certainty: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """列出资源。权限过滤在查询阶段完成。

    ## scope 的三种取值（对应界面上的「两栏」）

    - `published`（默认）—— **只有已发布的内容** + 可见范围过滤。
      未过审的草稿、待复核的、被下架的，一律不出现。
    - `mine` —— 当前用户自己提交的（任何状态），用于「我的草稿/待审」栏。
    - `all` —— 管理员专用：任何状态 + 任何可见范围。

    ## 为什么状态与可见范围要分开过滤

    「这条内容对外公开了没有」（status）和「公开了谁能看到」（visibility）
    是两个独立维度。早前只过滤可见范围、不看状态，
    于是 draft 状态的未审核内容会被别人搜到 —— 审核流水线等于没生效。
    """
    from app.models.resources import ResourceTag, Tag
    from app.services.permission_service import (
        published_status_filter,
        visible_resource_filter,
    )

    query = select(Resource)

    if scope == SCOPE_MINE:
        # 「我提交的」：作者本人对自己的内容，任何状态都能看到
        if not ctx.is_authenticated:
            raise PermissionDenied("查看我的内容需要登录。")
        query = query.where(Resource.author_id == ctx.user_id)
        if status:
            query = query.where(Resource.status == status)
    elif scope == SCOPE_ALL:
        # 管理员视图：不加可见范围与状态限制
        if not ctx.is_admin:
            raise PermissionDenied("查看全部内容需要平台管理员权限。")
        if status:
            query = query.where(Resource.status == status)
    else:
        # 默认：已发布 + 可见范围
        query = query.where(published_status_filter())
        vis = visible_resource_filter(ctx)
        if vis is not None:
            query = query.where(vis)

    if resource_type:
        query = query.where(Resource.resource_type == resource_type)
    if tag:
        query = query.join(ResourceTag).join(Tag).where(Tag.name == tag)
    if category and category != "all":
        query = query.where(Resource.category_id == category)
    if (edition and edition != "all") or (stage and stage != "all") or (
        certainty and certainty != "all"
    ):
        query = query.join(
            ResourceCompetition, ResourceCompetition.resource_id == Resource.id
        )
        if edition and edition != "all":
            query = query.where(ResourceCompetition.edition_status == edition)
        if stage and stage != "all":
            query = query.where(ResourceCompetition.registration_stage == stage)
        if certainty and certainty != "all":
            query = query.where(ResourceCompetition.date_certainty == certainty)

    # 关键词：站内笔记查标题/标签/摘要/正文；外链只查已有描述与来源。
    term = (q or "").strip()[:100]
    if term:
        from app.models.resources import ResourceNote

        like = f"%{term}%"
        body_match = Resource.id.in_(
            select(ResourceNote.resource_id).where(ResourceNote.body.like(like))
        )
        query = query.where(
            or_(
                Resource.title.like(like),
                Resource.summary.like(like),
                Resource.ft_search_text.like(like),
                Resource.source_note.like(like),
                body_match,
            )
        )

    total = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()

    if sort == "published":
        order = (
            Resource.published_at.is_(None),
            Resource.published_at.desc(),
            Resource.updated_at.desc(),
            Resource.id.desc(),
        )
    elif sort == "relevance" and term:
        like = f"%{term}%"
        order = (
            case((Resource.title.like(like), 0), else_=1),
            Resource.updated_at.desc(),
            Resource.id.desc(),
        )
    else:
        order = (Resource.updated_at.desc(), Resource.id.desc())
    rows = (
        db.execute(query.order_by(*order).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    cards = build_cards(db, ctx, list(rows))
    if scope == SCOPE_MINE:
        # 作者的「我的内容」：展示并编辑当前工作稿（读者仍看到已发布版本）
        works = note_version_service.latest_work_by_resource(
            db, [c["resource_id"] for c in cards if c.get("resource_type") == "platform_note"]
        )
        if works:
            cards = [
                note_version_service.overlay_card(c, works[c["resource_id"]])
                if c.get("resource_type") == "platform_note" and c["resource_id"] in works
                else c
                for c in cards
            ]
    return cards, int(total)
