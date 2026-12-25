"""案例推荐与展示范围授权（设计书 §6.3）。

## 这条流程的要点

§6.3.3：「平台应保存学生对具体展示范围的确认记录。」
§6.3.4：「学生授权范围是最终公开范围的上限 —— 教师的拟发布范围只能收窄。」

所以流程是：

    教师发起推荐申请  →  学生逐项确认公开范围  →  平台按批准范围展示

**教师不能代学生确认**（§6.3.3）。这不是遗漏，是设计约束 ——
所以本模块里「决定权」的接口只认**案例作者本人**。

## 分项公开的受控词表（§5.6.5 的 8 类）

    summary 标题与摘要 / cover 封面图片 / video 演示视频 / detail 原理详解
    doc 文档附件 / code 源代码 / contact 联系方式 / members 成员名单

每一项有三态：

    ask    待作者确认（默认，不展示）
    show   公开
    hidden 不公开

⚠️ 三态不是布尔值。早前的种子数据用的是 `{"intro": true}` 这种
「自己编的 key + 布尔值」，与前端的 8 类 key 完全对不上 ——
前端拿不到对应项，界面显示不出待确认的内容。

## 与教师端的关系

教师端的「展示范围确认」页读的是同一批记录（`GET /api/teacher/authorizations`），
那边**只能查看和提醒**，不能代确认 —— 两边看到的是同一份数据。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.api.deps import DbSession, RequiredUser
from app.models.resources import Resource
from app.models.account_ops import UserPrivacySetting
from app.models.teacher_ops import ResourceCaseAuthorization
from app.services.audit_service import record_audit

router = APIRouter(prefix="/api/case-authorizations", tags=["cases"])

# ── 受控词表（§5.6.5 的 8 类）──
CASE_SECTIONS = (
    "summary",
    "cover",
    "video",
    "detail",
    "doc",
    "code",
    "contact",
    "members",
)

# 每一项的三态
SECTION_STATES = ("ask", "show", "hidden")

# 授权记录的状态
AUTH_STATES = ("pending", "accepted", "modified", "rejected", "revoked")


def _load_sections(raw: str | None) -> dict[str, str]:
    """把库里的 sections 读成 {key: state}，并补齐缺失的项。

    缺项补成 `ask`（待作者确认）—— 设计书说未经确认的项默认不展示，
    缺项当成 `show` 等于替作者做决定。
    """
    result = {key: "ask" for key in CASE_SECTIONS}
    if not raw:
        return result
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return result
    if not isinstance(data, dict):
        return result
    for key, value in data.items():
        if key in CASE_SECTIONS and value in SECTION_STATES:
            result[key] = value
    return result


def _normalize_sections(sections: dict[str, Any] | None) -> dict[str, str]:
    """校验并归一化传入的 sections。

    - 未知 key → 忽略（不是拒绝 —— 多传一个键不该让整个操作失败）
    - 非法 state → 忽略
    - 未传的项 → 保持 `ask`
    """
    result = {key: "ask" for key in CASE_SECTIONS}
    if not sections:
        return result
    for key, value in sections.items():
        if key in CASE_SECTIONS and value in SECTION_STATES:
            result[key] = value
    return result


def _require_login(ctx) -> None:
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="请先登录")


def _is_author(db: Session, ctx, resource: Resource) -> bool:
    """是不是这个案例的作者。"""
    return bool(ctx.user_id) and resource.author_id == ctx.user_id


def _can_recommend(ctx) -> bool:
    """谁可以发起推荐申请。

    设计书 §6.3.1：教师可以推荐值得展示的案例。
    判定用**权限码** `case:recommend`（设计书 §3.3 权限矩阵的原子化），
    而不是硬判角色 —— 管理员将来去掉某个角色的这项权限，
    这里就会立刻跟着变。

    另外允许**案例作者本人**推荐自己的案例（等于申请进入平台展示）——
    拒绝自己的案例推荐没有任何道理。
    """
    return ctx.has_permission("case:recommend")


def _auth_payload(a: ResourceCaseAuthorization) -> dict[str, Any]:
    return {
        "id": a.id,
        "case_id": a.case_id,
        "case_title": a.case_title or "",
        "student_id": a.student_id or "",
        "state": a.state,
        "sections": _load_sections(a.sections),
        "note": a.note or "",
        "confirmed_at": a.confirmed_at.isoformat() if a.confirmed_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }


# ══════════════════════════════════════════════════════════════
# ① 发起推荐申请
# ══════════════════════════════════════════════════════════════
class RecommendCreate(BaseModel):
    """发起案例推荐申请。"""

    case_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=2000)
    scope: str = Field(default="campus")
    sections: dict[str, str] | None = None


@router.post("")
def create_recommendation(
    payload: RecommendCreate,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """发起推荐申请。

    **只是发起申请，不代表内容已获授权**（§5.6.6）。
    之后必须由案例作者逐项确认，才谈得上按范围展示。
    """
    _require_login(ctx)

    if not get_settings().local_mode:
        raise HTTPException(status_code=403, detail="试点暂不开放新推荐，已有授权仍可查阅和撤回。")
    from app.services.permission_service import can_view_resource

    resource = db.get(Resource, payload.case_id, with_for_update=True)
    if resource is None or not can_view_resource(ctx, resource):
        raise HTTPException(status_code=404, detail="案例不存在")
    if resource.resource_type != "project_case":
        raise HTTPException(status_code=400, detail="只有项目案例可以走推荐流程")
    if not _can_recommend(ctx) and not _is_author(db, ctx, resource):
        raise HTTPException(status_code=403, detail="只有教师或案例作者本人可以发起推荐")

    # 隐私设置（M16）：作者关闭「接受推荐」后，非本人不能发起推荐。
    if resource.author_id and resource.author_id != ctx.user_id:
        privacy = db.get(UserPrivacySetting, resource.author_id)
        if privacy is not None and not privacy.allow_case_recommend:
            raise HTTPException(status_code=409, detail="该案例作者已关闭推荐邀请。")

    existing = db.execute(
        select(ResourceCaseAuthorization).where(
            ResourceCaseAuthorization.case_id == payload.case_id,
            ResourceCaseAuthorization.state == "pending",
        )
    ).scalars().first()
    if existing is not None:
        raise HTTPException(status_code=409, detail="该案例已有待确认的推荐申请")

    # 拟展示范围：没传的项一律 ask（待作者确认），不替作者做决定
    sections = _normalize_sections(payload.sections)
    aid = f"ca_{uuid.uuid4().hex[:12]}"
    auth = ResourceCaseAuthorization(
        id=aid,
        case_id=payload.case_id,
        case_title=resource.title,
        requested_by=ctx.user_id,
        student_id=resource.author_id,
        sections=json.dumps(sections, ensure_ascii=False),
        state="pending",
        note=payload.reason.strip(),
        confirmed_at=None,
        updated_at=datetime.now(),
    )
    db.add(auth)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="case.recommendation_create",
        target_type="resource",
        target_id=payload.case_id,
        reason=payload.reason.strip() or "发起案例推荐申请",
        result=f"{resource.title} → pending",
    )

    return {
        "authorization_id": aid,
        "case_id": payload.case_id,
        "case_title": resource.title,
        "state": "pending",
        "sections": sections,
        "message": "推荐申请已发出，等待案例作者确认展示范围。",
    }


# ══════════════════════════════════════════════════════════════
# ② 我收到的确认请求（案例作者视角）
# ══════════════════════════════════════════════════════════════
@router.get("/mine")
def list_mine(ctx: RequiredUser, db: DbSession) -> dict[str, Any]:
    """我是作者的案例上收到的推荐申请。"""
    _require_login(ctx)

    rows = db.execute(
        select(ResourceCaseAuthorization)
        .where(ResourceCaseAuthorization.student_id == ctx.user_id)
        .order_by(ResourceCaseAuthorization.updated_at.desc())
        .limit(100)
    ).scalars().all()

    return {
        "total": len(rows),
        "items": [_auth_payload(a) for a in rows],
    }


# ══════════════════════════════════════════════════════════════
# ③ 某个案例的授权状态
# ══════════════════════════════════════════════════════════════
@router.get("/case/{case_id}")
def get_case_authorization(
    case_id: str,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """查某个案例当前的授权状态（没有则返回默认「未发起推荐」）。"""
    _require_login(ctx)

    auth = db.execute(
        select(ResourceCaseAuthorization)
        .where(ResourceCaseAuthorization.case_id == case_id)
        # 次级键用 id —— 同一秒内的多条记录排序要稳定，
        # 否则「取最新一条」有时候会取到另一条（更新的那条 id 更大）。
        .order_by(
            ResourceCaseAuthorization.updated_at.desc(),
            ResourceCaseAuthorization.id.desc(),
        )
        .limit(1)
    ).scalars().first()

    if auth is None:
        return {
            "id": "",
            "case_id": case_id,
            "case_title": "",
            "state": "none",
            "sections": _load_sections(None),
            "note": "",
            "confirmed_at": None,
            "updated_at": None,
        }
    if not ctx.is_admin and ctx.user_id not in {auth.student_id, auth.requested_by}:
        raise HTTPException(status_code=404, detail="没有可见的授权记录")
    return _auth_payload(auth)


# ══════════════════════════════════════════════════════════════
# ④ 学生决定（确认 / 拒绝）
# ══════════════════════════════════════════════════════════════
class DecideBody(BaseModel):
    """学生对推荐申请的决定。"""

    decision: str = Field(default="accepted")
    sections: dict[str, str] | None = None
    note: str = Field(default="", max_length=2000)


@router.post("/{auth_id}/decide")
def decide(
    auth_id: str,
    payload: DecideBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """案例作者逐项确认或拒绝推荐申请。

    **只有案例作者本人能决定** —— 教师不能代确认（§6.3.3）。
    """
    _require_login(ctx)

    if payload.decision not in ("accepted", "rejected"):
        raise HTTPException(status_code=400, detail="决定只能是 accepted / rejected")

    auth = db.get(ResourceCaseAuthorization, auth_id)
    if auth is None:
        raise HTTPException(status_code=404, detail="确认记录不存在")
    if auth.state != "pending":
        raise HTTPException(status_code=409, detail="该推荐申请已经处理过了")

    resource = db.get(Resource, auth.case_id)
    if resource is None:
        raise HTTPException(status_code=404, detail="案例不存在")
    if not _is_author(db, ctx, resource):
        raise HTTPException(
            status_code=403, detail="只有案例作者本人可以确认或拒绝展示范围"
        )

    prev = _load_sections(auth.sections)
    sections = _normalize_sections(payload.sections) if payload.sections else prev

    # 「已接受」还是「已接受并调整范围」，看**作者有没有明确关掉某些项**。
    #
    # 早前是「与推荐申请的范围有任何差异就算 modified」——
    # 于是作者把待确认的项点成「公开」也被算成调整。
    # 其实那正是**同意**推荐；调整范围指的是作者把某些项藏起来（收紧）。
    tightened = any(sections.get(k) == "hidden" for k in CASE_SECTIONS)

    if payload.decision == "rejected":
        state = "rejected"
    else:
        state = "modified" if tightened else "accepted"

    auth.state = state
    auth.sections = json.dumps(sections, ensure_ascii=False)
    if payload.note.strip():
        auth.note = payload.note.strip()
    auth.confirmed_at = datetime.now()
    auth.updated_at = datetime.now()
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="case.authorization_decide",
        target_type="resource",
        target_id=auth.case_id,
        reason=payload.note.strip() or "作者确认展示范围",
        result=f"{auth.case_title} → {state}",
    )

    return {
        "authorization_id": auth.id,
        "case_id": auth.case_id,
        "state": state,
        "sections": sections,
        "message": {
            "accepted": "已接受推荐，内容将按批准范围展示。",
            "modified": "已接受推荐，并按你调整后的范围公开。",
            "rejected": "已拒绝本次推荐申请，内容不会进入推荐展示。",
        }[state],
    }


# ══════════════════════════════════════════════════════════════
# ⑤ 撤回部分授权
# ══════════════════════════════════════════════════════════════
class RevokeBody(BaseModel):
    """撤回部分已授权的内容。"""

    sections: list[str] = Field(default_factory=list)


@router.post("/{auth_id}/revoke")
def revoke(
    auth_id: str,
    payload: RevokeBody,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """作者撤回尚未授权继续展示的内容（§5.6.6 第 7 步）。

    撤回**只能收窄** —— 把已公开的项关掉，
    不能借「撤回」把原来不公开的项打开。
    """
    _require_login(ctx)

    auth = db.get(ResourceCaseAuthorization, auth_id)
    if auth is None:
        raise HTTPException(status_code=404, detail="确认记录不存在")

    resource = db.get(Resource, auth.case_id)
    if resource is None:
        raise HTTPException(status_code=404, detail="案例不存在")
    if not _is_author(db, ctx, resource):
        raise HTTPException(status_code=403, detail="只有案例作者本人可以撤回授权")

    sections = _load_sections(auth.sections)
    for key in payload.sections:
        if key in CASE_SECTIONS:
            sections[key] = "hidden"

    auth.state = "revoked"
    auth.sections = json.dumps(sections, ensure_ascii=False)
    auth.updated_at = datetime.now()
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="case.authorization_revoke",
        target_type="resource",
        target_id=auth.case_id,
        reason="撤回部分授权",
        result=f"{auth.case_title} → revoked",
    )

    return {
        "authorization_id": auth.id,
        "case_id": auth.case_id,
        "state": auth.state,
        "sections": sections,
        "message": "已撤回未授权继续展示的内容。",
    }
