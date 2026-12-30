"""资源接口。

对应设计书 §3.1 的 ResourceService 对外暴露的部分。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy import select

from app.core.config import get_settings
from app.api.deps import CurrentUser, DbSession, RequiredUser
from app.core.errors import PermissionDenied
from app.services import note_version_service
from app.services import resource_service as svc
from app.services.permission_service import SCOPE_PUBLISHED, can_view_resource

router = APIRouter(prefix="/api/resources", tags=["resources"])

# ── 受控词表（设计书 §2.5）─────────────────────────────
# 使用许可：可见范围与许可必须分别存储（§2.5「可见范围与使用许可分离」）。
USAGE_LICENSES = (
    "all_rights_reserved",
    "view_only",
    "allow_share_with_attribution",
    "allow_derivatives",
    "custom",
)

# 内容类型 → 各自的扩展表
RESOURCE_TYPES = (
    "platform_note",
    "external_resource",
    "competition",
    "project_case",
    "official_notice",
)

DEFAULT_CATEGORY_CODES = (
    "programming",
    "ai",
    "hardware",
    "practice",
    "math",
    "software",
    "competition",
    "other",
)

# 笔记正文格式：旧纯文本按原样显示；新内容可显式标为 markdown
CONTENT_FORMATS = ("plain", "markdown")

# 竞赛日期确定性（设计书 §0.3：必须区分正式日期 / 预计日期 / 往届参考）
DATE_CERTAINTIES = (
    "official_confirmed",
    "estimated_from_previous_year",
    "user_submitted_unverified",
    "unknown",
)

# 竞赛往届属性（与日期可信度分开，允许「往届参考 + 官方确认」并存）
EDITION_STATUSES = ("current", "past", "unknown")
REGISTRATION_STAGES = ("not_started", "open", "closed", "ended", "unknown")

# 案例授权状态
AUTHORIZATION_STATES = ("pending", "confirmed", "partial", "rejected")

# 内置封面模板（与前端 assets/cover-*.webp 对应）
COVER_TEMPLATES = ("notes", "eda", "hardware", "python")
COVER_URL_PREFIX = "/api/uploads/covers/"


def _clean_cover_title(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _check_cover_template(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    if value not in COVER_TEMPLATES:
        raise PydanticCustomError(
            "invalid_cover_template",
            "封面模板必须是：" + "、".join(COVER_TEMPLATES),
        )
    return value


def _check_cover_url(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    cleaned = value.strip()
    if not cleaned.startswith(COVER_URL_PREFIX):
        raise PydanticCustomError(
            "invalid_cover_url",
            "封面图地址不合法，请使用平台上传的封面图片。",
        )
    return cleaned


class ResourceCreate(BaseModel):
    """创建资源。

    **字段按内容类型分组** —— 不同类型落在不同的扩展表里，
    早前所有类型共用一套字段，导致竞赛的「主办方」、案例的「授权状态」
    这些字段**在数据库层面根本无处可存**（扩展表的行从来没被创建过）。
    """

    resource_type: str
    title: str = Field(min_length=1, max_length=255)
    summary: str = ""
    body: str = ""
    # 封面：封面短标题（创作者自己填）/ 内置模板 / 上传图地址
    cover_title: str | None = Field(default=None, max_length=80)
    cover_template: str | None = Field(default=None, max_length=32)
    cover_url: str | None = Field(default=None, max_length=500)
    visibility: str = "campus"
    license_code: str = "all_rights_reserved"
    difficulty: str | None = None
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_type: str = "student"
    source_note: str | None = None
    url: str | None = None
    source_platform: str | None = None
    # 笔记正文格式：plain（默认）/ markdown
    content_format: str = "plain"

    # ── 竞赛（resource_competitions）──
    organizer: str | None = None
    official_url: str | None = None
    registration_start: date | None = None
    registration_end: date | None = None
    date_certainty: str = "unknown"
    edition_status: str = "unknown"
    registration_stage: str = "unknown"

    # ── 案例（resource_project_cases）──
    project_goal: str | None = None
    implementation_summary: str | None = None
    authorization_state: str = "pending"
    team_members: str | None = None

    # ── 官方通知（resource_official_notices）──
    publisher_org: str | None = None
    effective_at: datetime | None = None
    expires_at: datetime | None = None
    importance: str = "normal"
    pinned: bool = False

    @field_validator("resource_type")
    @classmethod
    def _check_type(cls, v: str) -> str:
        if v not in RESOURCE_TYPES:
            raise PydanticCustomError(
                "invalid_resource_type",
                "内容类型必须是：" + "、".join(RESOURCE_TYPES),
            )
        return v

    @field_validator("license_code")
    @classmethod
    def _check_license(cls, v: str) -> str:
        """使用许可必须来自受控词表。

        早前这里是自由文本，而数据库列是 `varchar(32)` 且 MySQL 开着严格模式 ——
        笔记表单的许可 placeholder 是「例如：仅供学习参考，未经许可不得转载」，
        用户很容易填超 32 字符 → **整个创建失败 → 回退本地 → 用户以为提交成功，
        其实数据库里什么都没有**。
        """
        if v not in USAGE_LICENSES:
            raise PydanticCustomError(
                "invalid_license_code",
                "使用许可必须是：" + "、".join(USAGE_LICENSES),
            )
        return v

    @field_validator("cover_title")
    @classmethod
    def _clean_create_cover_title(cls, v: str | None) -> str | None:
        return _clean_cover_title(v)

    @field_validator("cover_template")
    @classmethod
    def _check_create_cover_template(cls, v: str | None) -> str | None:
        return _check_cover_template(v)

    @field_validator("cover_url")
    @classmethod
    def _check_create_cover_url(cls, v: str | None) -> str | None:
        return _check_cover_url(v)

    @field_validator("date_certainty")
    @classmethod
    def _check_date_certainty(cls, v: str) -> str:
        if v not in DATE_CERTAINTIES:
            raise PydanticCustomError(
                "invalid_date_certainty",
                "日期确定性必须是：" + "、".join(DATE_CERTAINTIES),
            )
        return v

    @field_validator("edition_status")
    @classmethod
    def _check_edition_status(cls, v: str) -> str:
        if v not in EDITION_STATUSES:
            raise PydanticCustomError(
                "invalid_edition_status",
                "往届属性必须是：" + "、".join(EDITION_STATUSES),
            )
        return v

    @field_validator("registration_stage")
    @classmethod
    def _check_registration_stage(cls, v: str) -> str:
        if v not in REGISTRATION_STAGES:
            raise PydanticCustomError(
                "invalid_registration_stage",
                "报名阶段必须是：" + "、".join(REGISTRATION_STAGES),
            )
        return v

    @field_validator("content_format")
    @classmethod
    def _check_content_format(cls, v: str) -> str:
        if v not in CONTENT_FORMATS:
            raise PydanticCustomError(
                "invalid_content_format",
                "正文格式必须是：" + "、".join(CONTENT_FORMATS),
            )
        return v

    @field_validator("authorization_state")
    @classmethod
    def _check_authorization(cls, v: str) -> str:
        if v not in AUTHORIZATION_STATES:
            raise PydanticCustomError(
                "invalid_authorization_state",
                "授权状态必须是：" + "、".join(AUTHORIZATION_STATES),
            )
        return v


class NoteUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    base_version: int | None = Field(default=None, ge=1)
    title: str = Field(min_length=1, max_length=255)
    summary: str = Field(default="", max_length=8000)
    body: str = Field(min_length=1, max_length=15000)
    visibility: str = "campus"
    license_code: str = "all_rights_reserved"
    source_note: str | None = Field(default=None, max_length=255)
    tags: list[str] | None = None
    cover_title: str | None = Field(default=None, max_length=80)
    cover_template: str | None = Field(default=None, max_length=32)
    cover_url: str | None = Field(default=None, max_length=500)
    content_format: str | None = Field(default=None, max_length=16)

    @field_validator("content_format")
    @classmethod
    def _check_update_content_format(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if v not in CONTENT_FORMATS:
            raise PydanticCustomError(
                "invalid_content_format",
                "正文格式必须是：" + "、".join(CONTENT_FORMATS),
            )
        return v

    @field_validator("cover_title")
    @classmethod
    def _clean_update_cover_title(cls, v: str | None) -> str | None:
        return _clean_cover_title(v)

    @field_validator("cover_template")
    @classmethod
    def _check_update_cover_template(cls, v: str | None) -> str | None:
        return _check_cover_template(v)

    @field_validator("cover_url")
    @classmethod
    def _check_update_cover_url(cls, v: str | None) -> str | None:
        return _check_cover_url(v)

    @field_validator("license_code")
    @classmethod
    def _check_note_license(cls, v: str) -> str:
        if v not in USAGE_LICENSES:
            raise PydanticCustomError(
                "invalid_license_code",
                "使用许可必须是：" + "、".join(USAGE_LICENSES),
            )
        return v


@router.get("")
def list_resources(
    ctx: CurrentUser,
    db: DbSession,
    resource_type: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    q: str | None = Query(default=None, max_length=100, description="关键词（标题/标签/摘要/正文）"),
    category: str | None = Query(default=None, max_length=64, description="分类码"),
    edition: str | None = Query(default=None, max_length=16, description="竞赛往届属性"),
    stage: str | None = Query(default=None, max_length=16, description="竞赛报名阶段"),
    certainty: str | None = Query(default=None, max_length=32, description="竞赛日期可信度"),
    sort: str = Query("updated", pattern="^(updated|relevance|published)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    scope: str = Query(
        SCOPE_PUBLISHED,
        pattern="^(published|mine|all)$",
        description="published=已发布（默认）；mine=我提交的；all=全部（管理员）",
    ),
) -> dict[str, Any]:
    """列出资源。权限过滤在服务端完成。

    **默认只返回已发布的内容** —— 未过审的草稿、待复核的、被下架的
    都不会出现在这里。需要看自己的草稿用 `scope=mine`。
    """
    try:
        items, total = svc.list_resources(
            db,
            ctx,
            resource_type=resource_type,
            status=status,
            tag=tag,
            limit=limit,
            offset=offset,
            scope=scope,
            q=q,
            category=category,
            sort=sort,
            edition=edition,
            stage=stage,
            certainty=certainty,
        )
    except PermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"total": total, "items": items, "limit": limit, "offset": offset, "scope": scope}


@router.get("/saved")
def list_saved_resources(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """当前用户的收藏；只返回当前仍有权查看的资源。"""
    from app.models.resources import Resource, ResourceFavorite

    favorites = db.execute(
        select(ResourceFavorite)
        .where(ResourceFavorite.user_id == ctx.user_id)
        .order_by(ResourceFavorite.created_at.desc(), ResourceFavorite.resource_id.desc())
    ).scalars().all()
    ids = [row.resource_id for row in favorites]
    if not ids:
        return {"items": []}
    rows = db.execute(select(Resource).where(Resource.id.in_(ids))).scalars().all()
    by_id = {row.id: row for row in rows}
    visible = [
        by_id[resource_id]
        for resource_id in ids
        if resource_id in by_id and can_view_resource(ctx, by_id[resource_id])
    ]
    return {"items": [svc.build_resource_card(db, ctx, row) for row in visible]}


@router.put("/saved/{resource_id}")
def save_resource(resource_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """收藏可见资源；重复请求幂等。"""
    from app.models.resources import Resource, ResourceFavorite

    resource = db.get(Resource, resource_id)
    if resource is None or not can_view_resource(ctx, resource):
        raise HTTPException(status_code=404, detail="资源不存在或当前不可见")
    favorite = db.get(ResourceFavorite, (ctx.user_id, resource_id))
    if favorite is None:
        db.add(ResourceFavorite(user_id=ctx.user_id, resource_id=resource_id))
        db.commit()
    return {"resource_id": resource_id, "saved": True}


@router.delete("/saved/{resource_id}")
def unsave_resource(resource_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """取消当前用户自己的收藏；重复请求幂等。"""
    from app.models.resources import ResourceFavorite

    favorite = db.get(ResourceFavorite, (ctx.user_id, resource_id))
    if favorite is not None:
        db.delete(favorite)
        db.commit()
    return {"resource_id": resource_id, "saved": False}


@router.get("/{resource_id}/draft")
def get_note_working_draft(
    resource_id: str, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """作者读取自己笔记的当前工作稿（含未送审修订）；读者详情不经过这里。"""
    from app.models.resources import Resource

    resource = db.get(Resource, resource_id)
    if resource is None or resource.author_id != ctx.user_id or resource.resource_type != "platform_note":
        raise HTTPException(status_code=404, detail="笔记不存在")
    card = svc.build_resource_card(db, ctx, resource)
    work = note_version_service.current_work_version(db, resource)
    if work is not None:
        card = note_version_service.overlay_card(card, work)
    return card


@router.get("/{resource_id}/related")
def related_to_resource(
    resource_id: str,
    ctx: CurrentUser,
    db: DbSession,
    limit: int = Query(4, ge=1, le=12),
) -> dict[str, Any]:
    """相关推荐：同一分类或共同标签的已授权条目，排除自身与重复项。"""
    resource = svc.require_visible_resource(db, ctx, resource_id)
    items = svc.related_resources(db, ctx, resource, limit=limit)
    return {"resource_id": resource_id, "total": len(items), "items": items}


@router.get("/{resource_id}")
def get_resource(resource_id: str, ctx: CurrentUser, db: DbSession) -> dict[str, Any]:
    """资源详情。无权访问时返回 404（不泄露资源是否存在）。"""
    resource = svc.require_visible_resource(db, ctx, resource_id)
    return svc.build_resource_card(db, ctx, resource)


@router.patch("/{resource_id}/note")
def update_note(
    resource_id: str, payload: NoteUpdate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """作者编辑自己的笔记；每次编辑都回到 draft，必须重新审核。"""
    import uuid

    from app.models.resources import Resource, ResourceNote, ResourceTag, Tag
    from app.services.permission_service import assert_can_publish, require_permission

    require_permission(ctx, "resource:write")
    resource = db.get(Resource, resource_id, with_for_update=True, populate_existing=True)
    if resource is None or resource.author_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="笔记不存在")
    if resource.resource_type != "platform_note" or resource.status not in {
        "draft", "published", "returned", "hidden", "review", "pending"
    }:
        raise HTTPException(status_code=409, detail="该笔记当前状态不允许编辑")
    if payload.base_version is not None and resource.version != payload.base_version:
        raise HTTPException(status_code=409, detail="笔记已更新，请保留输入并重新读取最新版本")
    assert_can_publish(db, ctx)
    if payload.visibility not in {"private", "campus", "public", "members"}:
        raise HTTPException(status_code=422, detail="可见范围不合法")
    if payload.license_code not in USAGE_LICENSES:
        raise HTTPException(status_code=422, detail="使用许可不合法")

    tags_names = [
        (t or "").strip()
        for t in (
            payload.tags
            if payload.tags is not None
            else [rt.tag.name for rt in resource.tags]
        )
        if (t or "").strip()
    ]
    new_version = resource.version + 1
    has_published = bool(resource.published_version)
    current_format = (
        (resource.note.content_format if resource.note is not None else None) or "plain"
    )

    if not has_published:
        # 还没发布过：主表就是工作稿，保持原有「编辑即回到草稿」的行为
        resource.title = payload.title.strip()
        resource.summary = payload.summary.strip()
        resource.visibility = payload.visibility
        resource.license_code = payload.license_code
        resource.source_note = payload.source_note
        # 封面字段按「是否显式提交」更新：不提交保持原值，提交空串表示恢复默认封面
        if "cover_title" in payload.model_fields_set:
            resource.cover_title = payload.cover_title
        if "cover_template" in payload.model_fields_set:
            resource.cover_template = payload.cover_template
        if "cover_url" in payload.model_fields_set:
            resource.cover_url = payload.cover_url
        resource.version = new_version
        resource.status = "draft"
        resource.content_hash = None
        resource.published_at = None
        resource.ft_search_text = (
            f"{resource.title} {resource.summary} {' '.join(tags_names)}"
        )
        note_format = payload.content_format or (resource.note.content_format if resource.note is not None else "plain")
        if resource.note is None:
            db.add(
                ResourceNote(
                    resource_id=resource.id, body=payload.body, content_format=note_format
                )
            )
        else:
            resource.note.body = payload.body
            resource.note.content_format = note_format

        if payload.tags is not None:
            db.query(ResourceTag).filter(ResourceTag.resource_id == resource.id).delete()
            for name in dict.fromkeys(tags_names):
                tag = db.query(Tag).filter(Tag.name == name, Tag.tag_group == "tech").first()
                if tag is None:
                    tag = Tag(
                        id=f"tag_{uuid.uuid4().hex[:8]}", name=name, tag_group="tech", status="active"
                    )
                    db.add(tag)
                    db.flush()
                elif tag.status != "active":
                    raise HTTPException(status_code=422, detail=f"标签「{name}」已停用")
                db.add(ResourceTag(resource_id=resource.id, tag_id=tag.id))

        note_version_service.save_working_version(
            db, resource, new_version,
            title=resource.title, summary=resource.summary, body=payload.body,
            cover_title=resource.cover_title, cover_template=resource.cover_template,
            cover_url=resource.cover_url, visibility=resource.visibility,
            license_code=resource.license_code, source_note=resource.source_note,
            tags=tags_names, state="draft", content_format=note_format,
        )
        db.commit()
        db.refresh(resource)
        return svc.build_resource_card(db, ctx, resource)

    # 已发布过：保存只写工作稿 —— 标题/正文/封面/标签不动主表，读者仍看到已发布版本。
    work = note_version_service.current_work_version(db, resource)
    note_format = payload.content_format or (
        (work.content_format if work is not None else None) or current_format
    )
    cover_title = resource.cover_title
    cover_template = resource.cover_template
    cover_url = resource.cover_url
    if work is not None and work.version != resource.published_version:
        cover_title, cover_template, cover_url = (
            work.cover_title, work.cover_template, work.cover_url
        )
        if payload.tags is None:
            tags_names = note_version_service._tags(work.tags)
    if "cover_title" in payload.model_fields_set:
        cover_title = payload.cover_title
    if "cover_template" in payload.model_fields_set:
        cover_template = payload.cover_template
    if "cover_url" in payload.model_fields_set:
        cover_url = payload.cover_url

    resource.version = new_version
    # 排序时间不因私下编辑变化：显式写回原值，阻止 onupdate 刷新主表时间
    resource.updated_at = resource.updated_at
    # 收窄受众立即限制在读范围；扩大受众只进修订稿，等审核通过再生效
    new_rank = note_version_service.VISIBILITY_RANK.get(payload.visibility, 2)
    cur_rank = note_version_service.VISIBILITY_RANK.get(resource.visibility, 2)
    narrowed = new_rank <= cur_rank
    if narrowed:
        resource.visibility = payload.visibility

    row = note_version_service.save_working_version(
        db, resource, new_version,
        title=payload.title.strip(), summary=payload.summary.strip(), body=payload.body,
        cover_title=cover_title, cover_template=cover_template, cover_url=cover_url,
        visibility=payload.visibility, license_code=payload.license_code,
        source_note=payload.source_note, tags=tags_names, state="draft",
        content_format=note_format,
    )
    db.commit()
    db.refresh(resource)
    card = svc.build_resource_card(db, ctx, resource)
    return note_version_service.overlay_card(card, row)


@router.post("/{resource_id}/withdraw")
def withdraw_note(resource_id: str, ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """作者主动下架自己已发布的笔记。"""
    from app.models.resources import Resource

    resource = db.get(Resource, resource_id, with_for_update=True, populate_existing=True)
    if resource is None or resource.author_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="笔记不存在")
    if resource.resource_type != "platform_note" or resource.status != "published":
        raise HTTPException(status_code=409, detail="只有已发布笔记可以下架")
    resource.status = "hidden"
    resource.version += 1
    resource.content_hash = None
    # 撤回优先于在途审核：清掉发布指向并标记该版已撤回，读者立即不可访问
    if resource.published_version:
        row = note_version_service.get_version(db, resource.id, resource.published_version)
        if row is not None and row.state == "published":
            row.state = "withdrawn"
        resource.published_version = None
    db.commit()
    return {"resource_id": resource_id, "status": resource.status}


@router.post("", status_code=201)
def create_resource(
    payload: ResourceCreate, ctx: RequiredUser, db: DbSession
) -> dict[str, Any]:
    """创建资源。

    新建内容进入 `draft` 状态，需要走审核流程才能发布
    （设计书 §5.4 的流水线）。
    """
    import uuid

    from app.models.resources import (
        Category,
        Resource,
        ResourceCompetition,
        ResourceExternal,
        ResourceNote,
        ResourceOfficialNotice,
        ResourceProjectCase,
        ResourceTag,
        Tag,
    )
    from app.services.permission_service import assert_can_publish, require_permission

    # 被限制发布的用户不能创建内容
    # （此前 users.restriction 只写不读，「限制发布」是一句空话）
    assert_can_publish(db, ctx)

    # 权限码：能不能创建资源（设计书 §3.3 权限矩阵的原子化）。
    #
    # 早前这里**完全没有权限判定** —— 只要登录就能创建任何类型的资源，
    # 连「校级官方通知」都发得出来。权限码定义了、挂在角色上，
    # 却没有一个调用点，整套码等于装饰品。
    require_permission(ctx, "resource:write")
    if not get_settings().local_mode and payload.resource_type in {"competition", "project_case"}:
        raise HTTPException(status_code=403, detail="试点暂不开放案例与竞赛投稿。")
    if payload.visibility not in {"private", "campus", "public", "members"}:
        raise HTTPException(status_code=422, detail="可见范围不合法")
    if payload.resource_type == "official_notice" and not ctx.is_admin:
        raise HTTPException(status_code=403, detail="校级通知只能由平台管理员创建")
    if payload.resource_type in {"platform_note", "official_notice"} and (
        not payload.title.strip() or not payload.body.strip() or len(payload.body) > 15000
    ):
        raise HTTPException(status_code=422, detail="请填写标题和正文，正文不得超过 15000 字")
    if payload.category_id:
        category = db.get(Category, payload.category_id)
        # 统一分类来自受控词表（DEFAULT_CATEGORY_CODES）；历史客户端仍可能发送
        # 尚未迁移到 categories 表的稳定旧码（cat_…），保持兼容不拦；
        # 平台已明确停用的记录与其他未知值一律拒绝。
        if category is None and payload.category_id not in DEFAULT_CATEGORY_CODES:
            if not payload.category_id.startswith("cat_"):
                raise HTTPException(
                    status_code=422,
                    detail="分类必须是：" + "、".join(DEFAULT_CATEGORY_CODES),
                )
        if category is not None and category.status != "active":
            raise HTTPException(status_code=422, detail="资源分类已停用")

    resource = Resource(
        id=f"res_{uuid.uuid4().hex[:12]}",
        resource_type=payload.resource_type,
        title=payload.title,
        summary=payload.summary,
        cover_title=payload.cover_title,
        cover_template=payload.cover_template,
        cover_url=payload.cover_url,
        author_id=ctx.user_id,
        created_by=ctx.user_id,
        status="draft",
        visibility=payload.visibility,
        license_code=payload.license_code,
        difficulty=payload.difficulty,
        category_id=payload.category_id,
        source_type=payload.source_type,
        source_note=payload.source_note,
        source_url=payload.url,
        version=1,
        ft_search_text=f"{payload.title} {payload.summary} {' '.join(payload.tags)}",
        created_at=__import__("datetime").datetime.now(),
        updated_at=__import__("datetime").datetime.now(),
    )
    db.add(resource)

    # ── 扩展表：按内容类型分派 ──
    #
    # 早前这里是「payload 里有 body 就建笔记表、有 url 就建外链表」，
    # 完全不看 resource_type。后果是：
    #   - resource_competitions / resource_project_cases /
    #     resource_official_notices **三张表从来没有过任何一行**
    #   - 竞赛的「主办方」「日期确定性」、案例的「授权状态」
    #     在数据库层面根本不存在，卡片上永远不显示
    #   - 竞赛的 url 被塞进外链表、案例的 body 被塞进笔记表 —— 串表了
    if payload.resource_type == "platform_note":
        db.add(
            ResourceNote(
                resource_id=resource.id,
                body=payload.body,
                content_format=payload.content_format,
            )
        )

    elif payload.resource_type == "external_resource":
        db.add(
            ResourceExternal(
                resource_id=resource.id,
                url=payload.url,
                source_platform=payload.source_platform or payload.source_note or "外部站点",
                link_status="unknown",
            )
        )

    elif payload.resource_type == "competition":
        db.add(
            ResourceCompetition(
                resource_id=resource.id,
                organizer=payload.organizer,
                official_url=payload.official_url or payload.url,
                registration_start=payload.registration_start,
                registration_end=payload.registration_end,
                date_certainty=payload.date_certainty,
                edition_status=payload.edition_status,
                registration_stage=payload.registration_stage,
                categories=payload.category_id,
            )
        )

    elif payload.resource_type == "project_case":
        db.add(
            ResourceProjectCase(
                resource_id=resource.id,
                project_goal=payload.project_goal,
                implementation_summary=payload.implementation_summary or payload.body,
                authorization_state=payload.authorization_state,
                team_members=payload.team_members,
            )
        )

    elif payload.resource_type == "official_notice":
        db.add(
            ResourceOfficialNotice(
                resource_id=resource.id,
                publisher_org=payload.publisher_org,
                effective_at=payload.effective_at,
                expires_at=payload.expires_at,
                importance=payload.importance,
                pinned=payload.pinned,
                body=payload.body,
            )
        )

    for tag_name in dict.fromkeys(t.strip() for t in payload.tags if t.strip()):
        tag = db.query(Tag).filter(Tag.name == tag_name, Tag.tag_group == "tech").first()
        if tag is None:
            tag = Tag(
                id=f"tag_{uuid.uuid4().hex[:8]}",
                name=tag_name,
                tag_group="tech",
                status="active",
            )
            db.add(tag)
            db.flush()
        elif tag.status != "active":
            raise HTTPException(status_code=422, detail=f"标签「{tag_name}」已停用")
        db.add(ResourceTag(resource_id=resource.id, tag_id=tag.id))

    if payload.resource_type == "platform_note":
        db.flush()
        note_version_service.create_initial_version(
            db,
            resource,
            body=payload.body,
            tags=[t.strip() for t in payload.tags if t and t.strip()],
            content_format=payload.content_format,
        )
    db.commit()
    db.refresh(resource)
    return svc.build_resource_card(db, ctx, resource)
