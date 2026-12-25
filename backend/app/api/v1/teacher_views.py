"""教师端读接口与动作接口。

## 为什么单独一个模块

教师端 6 个页面里，此前只有审核任务页接了后端，其余 5 个
（首页 / 小组 / 审核总览 / 授权 / 内容管理）**读的是前端静态数据** ——
`src/data/teacher.js`、`src/data/pages.js`、`src/stores/demo.js` 里的写死示例。

服务器上其实已经有对应的表（forum_groups / resources /
moderation_cases / user_capabilities），只是前端没去读，
教师端的数据只存在于浏览器内存里 —— 刷新就没了，别的教师也看不到。

## 形状约定

返回字段与前端种子数据**同名**（`title` / `desc` / `joinMode` / `channels` …），
这样前端只需替换数据来源，模板一行都不用改。

## 权限

全部要求 `ctx.is_teacher`（教师或管理员）。
小组操作另有归属校验：教师只能处理**自己创建**或**被明确授权**的小组
（设计书 §6.3.3「教师只能操作自己发起或明确授权给自己的事项」）。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import DbSession, RequiredUser
from app.models.audit import AuditEvent
from app.models.account_ops import UserPrivacySetting
from app.models.moderation import ModerationCase, ModerationReview
from app.models.resources import ForumGroup, ForumGroupMember, Resource
from app.models.teacher_ops import (
    ForumJoinRequest,
    ResourceCaseAuthorization,
    TeacherNotice,
    TeacherQuestion,
)
from app.models.users import User
from app.services.audit_service import record_audit
from app.services.notification_service import notify

router = APIRouter(prefix="/api/teacher", tags=["teacher"])


# ══════════════════════════════════════════════════════════════
# 权限
# ══════════════════════════════════════════════════════════════
def _require_teacher(ctx) -> None:
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="请先登录")
    if not ctx.is_teacher:
        raise HTTPException(status_code=403, detail="仅教师端可访问")


def _require_admin(ctx) -> None:
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="请先登录")
    if not ctx.is_admin:
        raise HTTPException(status_code=403, detail="仅平台管理员可执行")


def _require_content_admin(ctx) -> None:
    """校级内容管理权限。

    校级通知属于学校正式发布内容（设计书 §6.5），只有被授予
    "content_admin" 的账号能看、能改。

    早前这个接口只校验「是不是教师」—— 于是普通教师能拉到
    校级通知，而同一个页面对他明明显示着「你没有校级内容管理权限」。
    界面拦住了、接口没拦住，那条路是通的。
    """
    if not ctx.is_admin and not ctx.has_capability("content_admin"):
        raise HTTPException(status_code=403, detail="仅校级内容管理员可访问")


def _load_json(raw: str | None, fallback: Any) -> Any:
    """宽松地解析 TEXT 列里的 JSON。

    这些列是种子脚本写进去的，早前有些行存的是**逗号分隔的纯文本**
    而不是 JSON —— 所以解析失败要能回落，而不是整个接口 500。
    """
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return fallback


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _day(value: datetime | None) -> str | None:
    """日期型字段（前端用 'YYYY-MM-DD' 展示）。"""
    return value.strftime("%Y-%m-%d") if value else None


# ══════════════════════════════════════════════════════════════
# 小组
# ══════════════════════════════════════════════════════════════
def _group_visible(ctx, group) -> bool:
    """教师能否管理这个小组。

    管理员全部可见；教师只能看到**自己创建的**，
    或能力位范围（scope_grant.group_ids）里明确授权给自己的。
    """
    if ctx.is_admin:
        return True
    if group.creator_id and group.creator_id == ctx.user_id:
        return True
    scope = ctx.capability_scope("group_owner")
    return group.id in (scope.get("group_ids") or [])


def _managed_group_ids(ctx):
    grants = ctx.capability_scope("group_owner").get("group_ids", [])
    return select(ForumGroup.id).where(
        (ForumGroup.creator_id == ctx.user_id) | ForumGroup.id.in_(grants)
    )


def _group_payload(db: Session, group, pending_count: int) -> dict[str, Any]:
    """小组的展示形状（与 src/data/teacher.js 的 teacherGroups 同名）。"""
    channels = _load_json(group.channels, [])
    if isinstance(channels, list):
        channels = [
            c if isinstance(c, dict) else {"key": str(c), "enabled": True, "count": 0}
            for c in channels
        ]
    else:
        channels = []

    rules = _load_json(group.rules, [])
    if isinstance(rules, str):
        rules = [r for r in rules.split("\n") if r.strip()]
    if not isinstance(rules, list):
        rules = []

    tags = _load_json(getattr(group, "tags", None), [])
    if isinstance(tags, str):
        tags = [t for t in tags.split(",") if t.strip()]

    return {
        "id": group.id,
        "icon": getattr(group, "icon", None) or "i-users",
        "title": group.name,
        "desc": group.description or "",
        "goal": getattr(group, "goal", None) or "",
        "joinMode": group.join_policy,
        # 小组的「面向哪些学生」是描述性文本，不是可见范围词表
        "scope": getattr(group, "scope_text", None) or group.visibility,
        "tags": tags,
        "members": group.member_count,
        "pending": pending_count,
        "channels": channels,
        "rules": rules,
        "status": group.status,
        "updatedAt": _day(getattr(group, "updated_at", None) or group.created_at),
    }


@router.get("/groups")
def list_teacher_groups(
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """教师端可见的学习小组。

    只返回教师有权管理的那些 —— 不是全站小组列表。
    """
    _require_teacher(ctx)

    # 待处理申请数：按小组分组统计。
    # 早前这里是 `{r[0]: 0 for r in ...}` —— 字典推导把值写成了 0，
    # 于是每个小组的「待处理」永远显示 0，看起来就是「没有申请要处理」。
    pending_by_group = {
        r[0]: r[1]
        for r in db.execute(
            select(ForumJoinRequest.group_id, func.count())
            .where(ForumJoinRequest.status == "pending")
            .group_by(ForumJoinRequest.group_id)
        ).all()
    }


    groups = db.execute(select(ForumGroup).order_by(ForumGroup.created_at.desc())).scalars().all()
    visible = [g for g in groups if _group_visible(ctx, g)]
    return {
        "total": len(visible),
        "items": [_group_payload(db, g, pending_by_group.get(g.id, 0)) for g in visible],
    }


@router.get("/groups/{group_id}/requests")
def list_join_requests(
    group_id: str,
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
) -> dict[str, Any]:
    """某个小组的成员加入申请。"""
    _require_teacher(ctx)

    group = db.get(ForumGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _group_visible(ctx, group):
        raise HTTPException(status_code=403, detail="无权查看该小组的申请")

    stmt = select(ForumJoinRequest).where(ForumJoinRequest.group_id == group_id)
    if status:
        stmt = stmt.where(ForumJoinRequest.status == status)
    rows = db.execute(stmt.order_by(ForumJoinRequest.created_at.desc())).scalars().all()

    return {
        "total": len(rows),
        "group": {"id": group.id, "title": group.name},
        "items": [
            {
                "id": r.id,
                "groupId": r.group_id,
                "groupTitle": group.name,
                "applicant": r.applicant_name or "匿名同学",
                "reason": r.reason or "",
                "appliedAt": _day(r.created_at),
                "status": r.status,
            }
            for r in rows
        ],
    }


class JoinDecision(BaseModel):
    """加入申请的处置。"""

    approved: bool
    reason: str = Field(default="", max_length=1000)


@router.post("/groups/{group_id}/requests/{request_id}/handle")
def handle_join_request(
    group_id: str,
    request_id: str,
    payload: JoinDecision,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """处理加入申请：批准或拒绝。

    这是**高影响动作** —— 批准意味着对方真的成为小组成员，
    所以要写审计日志（设计书 §7.2.2 的留痕要求）。
    """
    _require_teacher(ctx)

    # 权限码：能不能管理学习小组（设计书 §3.3 权限矩阵的原子化）。
    #
    # 权限码管「能不能做这类事」，`_group_visible` 管「能管哪几个」——
    # 两道都要过：权限码是必要条件，归属检查限定范围。
    if not ctx.has_permission("group:manage"):
        raise HTTPException(status_code=403, detail="当前账号没有管理学习小组的权限")

    group = db.get(ForumGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None:
        raise HTTPException(status_code=404, detail="小组不存在")
    if not _group_visible(ctx, group):
        raise HTTPException(status_code=403, detail="无权处理该小组的申请")
    req = db.get(ForumJoinRequest, request_id, with_for_update=True, populate_existing=True)
    if req is None or req.group_id != group_id:
        raise HTTPException(status_code=404, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"该申请已被处理（当前状态 {req.status}）")

    if payload.approved:
        if group.status != "active":
            raise HTTPException(status_code=409, detail="小组已归档，不能批准加入。")
        applicant = db.get(User, req.applicant_id) if req.applicant_id else None
        if not applicant or applicant.status != "active":
            raise HTTPException(status_code=409, detail="申请未关联有效账号，请联系申请人重新提交。")
        member = db.scalar(select(ForumGroupMember).where(
            ForumGroupMember.group_id == group_id, ForumGroupMember.user_id == applicant.id
        ).with_for_update())
        if member is None:
            db.add(ForumGroupMember(
                id=f"{group_id}:{applicant.id}", group_id=group_id, user_id=applicant.id,
            ))
            group.member_count += 1
    req.status = "approved" if payload.approved else "rejected"
    req.handled_by = ctx.user_id
    req.handled_at = datetime.now()
    # 通知申请人处理结果（设计书 §10.5）。**要在 record_audit 之前**：
    # record_audit 内部会 commit —— 之后再 add 的通知会跟着会话关闭丢掉。
    notify(
        db,
        user_id=req.applicant_id,
        kind="join_request_result",
        title=f"加入「{group.name}」的申请{'已通过' if payload.approved else '未通过'}",
        body=(payload.reason or "").strip()
        or (
            "审批通过，可以进入小组查看公告与讨论。"
            if payload.approved
            else "本次申请未通过。"
        ),
        link="/forum",
        ref_type="forum_group",
        ref_id=group_id,
        dedupe_key=f"join_request:{req.id}",
    )

    # 审计与成员关系、人数、申请结果一起提交。
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="group.join_request_handle",
        target_type="forum_group",
        target_id=group_id,
        reason=payload.reason or "未填写理由",
        result=f"{req.applicant_name or '匿名同学'} → {req.status}",
    )

    return {
        "id": req.id,
        "status": req.status,
        "member_count": group.member_count,
        "message": "已批准加入申请。" if payload.approved else "已拒绝该申请。",
    }


# ══════════════════════════════════════════════════════════════
# 通知
# ══════════════════════════════════════════════════════════════
@router.get("/notices")
def list_teacher_notices(
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """教师发布的官方通知。"""
    _require_content_admin(ctx)

    rows = db.execute(
        select(TeacherNotice).where(TeacherNotice.group_id.is_(None)).order_by(
            TeacherNotice.pinned.desc(), TeacherNotice.published_at.desc()
        )
    ).scalars().all()

    labels = {"normal": "普通", "important": "重要", "urgent": "紧急"}
    return {
        "total": len(rows),
        "items": [
            {
                "id": n.id,
                "title": n.title,
                "publisher": n.publisher or "",
                "publisherUnit": n.publisher_unit or "",
                "publishedAt": _day(n.published_at or n.created_at),
                "expireAt": _day(n.expires_at),
                "importance": n.importance,
                "importanceLabel": labels.get(n.importance, n.importance),
                "pinned": bool(n.pinned),
                "state": n.state,
                "scope": n.visibility,
                "body": n.body or "",
                # changes 存的是 JSON 文本（变更记录数组），要解析成数组
                "changes": _load_json(n.changes, []),
            }
            for n in rows
        ],
    }


# ══════════════════════════════════════════════════════════════
# 学生提问
# ══════════════════════════════════════════════════════════════
@router.get("/questions")
def list_teacher_questions(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
) -> dict[str, Any]:
    """待回复的学生问题。"""
    _require_teacher(ctx)

    stmt = select(TeacherQuestion)
    if not ctx.is_admin:
        stmt = stmt.where(TeacherQuestion.group_id.in_(_managed_group_ids(ctx)))
    if status:
        stmt = stmt.where(TeacherQuestion.status == status)
    rows = db.execute(stmt.order_by(TeacherQuestion.created_at.desc())).scalars().all()

    kind_labels = {"ask": "提问", "consult": "咨询", "report": "反馈"}
    return {
        "total": len(rows),
        "items": [
            {
                "id": q.id,
                "kind": q.kind,
                "kindIcon": "i-help",
                "title": q.title,
                "from": q.asker_name or "匿名同学",
                "group": q.group_title or "",
                "excerpt": (q.body or "")[:120],
                "askedAt": _day(q.created_at),
                "dueAt": _day(q.due_at),
                "priority": q.priority,
                "status": q.status,
                "kindLabel": kind_labels.get(q.kind, q.kind),
            }
            for q in rows
        ],
    }


class QuestionReply(BaseModel):
    """教师对问题的回复。"""

    reply: str = Field(min_length=1, max_length=4000)


@router.post("/questions/{question_id}/reply")
def reply_teacher_question(
    question_id: str,
    payload: QuestionReply,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """回复学生问题。"""
    _require_teacher(ctx)

    stmt = select(TeacherQuestion).where(TeacherQuestion.id == question_id)
    if not ctx.is_admin:
        stmt = stmt.where(TeacherQuestion.group_id.in_(_managed_group_ids(ctx)))
    q = db.scalar(stmt.with_for_update())
    if q is None:
        raise HTTPException(status_code=404, detail="问题不存在")
    if q.status == "closed":
        raise HTTPException(status_code=409, detail="该问题已关闭")

    q.answer = payload.reply
    q.status = "replied"
    q.answered_at = datetime.now()
    db.commit()
    db.refresh(q)

    return {
        "id": q.id,
        "status": q.status,
        "answer": q.answer,
        "answeredAt": _iso(q.answered_at),
        "message": "回复已保存。",
    }


# ══════════════════════════════════════════════════════════════
# 案例展示范围确认（设计书 §6.3.3）
# ══════════════════════════════════════════════════════════════
@router.get("/authorizations")
def list_case_authorizations(
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """学生对案例展示范围的确认记录。

    **教师只能查看**（§6.3.3）—— 平台应保存学生对具体展示范围的确认记录，
    教师端的责任是盯着哪些还等着学生确认，不是替学生确认。
    """
    _require_teacher(ctx)

    rows = db.execute(
        select(ResourceCaseAuthorization).where(
            True if ctx.is_admin else ResourceCaseAuthorization.requested_by == ctx.user_id
        ).order_by(
            ResourceCaseAuthorization.updated_at.desc()
        )
    ).scalars().all()

    # 学生显示名：一次查出来，别在循环里查（N+1）
    names = {
        u.id: u.display_name
        for u in db.execute(select(User)).scalars().all()
    }

    return {
        "total": len(rows),
        "items": [
            {
                "id": a.id,
                "caseId": a.case_id,
                "caseTitle": a.case_title or "",
                "studentId": a.student_id or "",
                "studentName": names.get(a.student_id or "", ""),
                "state": a.state,
                "sections": _load_json(a.sections, {}),
                "note": a.note or "",
                "updatedAt": _day(a.updated_at),
                "confirmedAt": _day(a.confirmed_at),
            }
            for a in rows
        ],
    }


class AuthorizationRemind(BaseModel):
    """提醒学生确认展示范围。"""

    note: str = Field(default="", max_length=1000)


@router.post("/authorizations/{auth_id}/remind")
def remind_case_authorization(
    auth_id: str,
    payload: AuthorizationRemind,
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """提醒学生确认展示范围。

    **这里只能提醒，不能代确认** —— §6.3.4 说「学生授权范围是最终公开范围的上限」，
    教师代确认等于教师替学生决定公开什么，那不是授权而是代办。
    """
    _require_teacher(ctx)

    a = db.get(ResourceCaseAuthorization, auth_id)
    if a is None or (not ctx.is_admin and a.requested_by != ctx.user_id):
        raise HTTPException(status_code=404, detail="确认记录不存在")
    if a.state not in ("pending", "modified"):
        raise HTTPException(status_code=409, detail=f"该记录无需提醒（当前状态 {a.state}）")

    # 隐私设置（M16）：学生关闭「教师提醒」后，提醒接口直接拒绝。
    if a.student_id:
        privacy = db.get(UserPrivacySetting, a.student_id)
        if privacy is not None and not privacy.allow_teacher_remind:
            raise HTTPException(status_code=409, detail="该同学已关闭展示范围提醒。")

    # 通知学生本人（设计书 §10.5）。只能提醒，不能代确认（§6.3.3）。
    # dedupe 按授权记录：同一条授权被提醒多次只发一条，避免刷屏。
    notify(
        db,
        user_id=a.student_id,
        kind="authorization_remind",
        title=f"教师提醒你确认「{a.case_title or a.case_id}」的展示范围",
        body=(payload.note or "").strip() or "请在「我的案例」中确认展示范围。",
        link="/cases",
        ref_type="resource_case_authorization",
        ref_id=a.id,
        dedupe_key=f"authorization_remind:{a.id}",
    )

    db.commit()
    record_audit(
        db,
        actor_type="user",
        actor_id=ctx.user_id,
        action="case.authorization_remind",
        target_type="resource_case",
        target_id=a.case_id,
        reason=payload.note or "提醒学生确认展示范围",
        result=f"{a.case_title or a.case_id} → 已提醒",
    )

    return {
        "id": a.id,
        "state": a.state,
        "message": "已记录一次提醒。正式平台需要向学生发送通知，并保留提醒时间与确认记录。",
    }


# ══════════════════════════════════════════════════════════════
# 教师发布的内容
# ══════════════════════════════════════════════════════════════
@router.get("/content")
def list_teacher_content(
    ctx: RequiredUser,
    db: DbSession,
    status: str | None = None,
) -> dict[str, Any]:
    """教师自己发布的内容。

    校级通知管理权不是查看他人私人草稿的授权。
    """
    _require_teacher(ctx)

    stmt = select(Resource)
    if not ctx.is_admin:
        stmt = stmt.where(
            (Resource.author_id == ctx.user_id) | (Resource.created_by == ctx.user_id)
        )
    if status:
        stmt = stmt.where(Resource.status == status)
    rows = db.execute(stmt.order_by(Resource.updated_at.desc())).scalars().all()

    kind_labels = {
        "platform_note": "笔记",
        "external_resource": "外部资源",
        "project_case": "实践案例",
        "competition": "竞赛",
    }
    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "kind": r.resource_type,
                "kindIcon": "i-note",
                "kindLabel": kind_labels.get(r.resource_type, r.resource_type),
                "title": r.title,
                "desc": r.summary or "",
                "publishedAt": _day(r.published_at or r.created_at),
                "scope": r.visibility,
                "state": r.status,
            }
            for r in rows
        ],
    }


# ══════════════════════════════════════════════════════════════
# 首页汇总
# ══════════════════════════════════════════════════════════════
@router.get("/overview")
def teacher_overview(
    ctx: RequiredUser,
    db: DbSession,
) -> dict[str, Any]:
    """教师端首页的汇总数字。

    早前这些数字全是从「演示队列」在前端算出来的 —— 与服务器上的真实情况无关。
    """
    _require_teacher(ctx)

    my_groups = [
        g for g in db.execute(select(ForumGroup)).scalars().all()
        if _group_visible(ctx, g)
    ]
    group_ids = [g.id for g in my_groups]

    pending_requests = 0
    if group_ids:
        pending_requests = db.execute(
            select(func.count())
            .select_from(ForumJoinRequest)
            .where(
                ForumJoinRequest.status == "pending",
                ForumJoinRequest.group_id.in_(group_ids),
            )
        ).scalar_one()

    # 「待回复」= 不是 replied / closed 的都算。
    # 不写死 "open"：提问状态在库里是 pending / replied 两个值
    # （与前端 teacher.js 的词表一致），写死 open 会永远数到 0。
    open_questions = db.execute(
        select(func.count())
        .select_from(TeacherQuestion)
        .where(True if ctx.is_admin else TeacherQuestion.group_id.in_(group_ids))
        .where(TeacherQuestion.status.notin_(("replied", "closed")))
    ).scalar_one()

    pending_auth = db.execute(
        select(func.count())
        .select_from(ResourceCaseAuthorization)
        .where(True if ctx.is_admin else ResourceCaseAuthorization.requested_by == ctx.user_id)
        .where(ResourceCaseAuthorization.state.in_(("pending", "modified")))
    ).scalar_one()

    scope = ctx.capability_scope("reviewer")
    allowed_types = scope.get("resource_types") or []
    review_stmt = select(func.count()).select_from(ModerationCase).where(
        ModerationCase.status.in_(("analyzing", "pending_human_review"))
    )
    if not ctx.is_admin:
        review_stmt = review_stmt.where(ModerationCase.content_type.in_(allowed_types))
    pending_reviews = db.execute(review_stmt).scalar_one()

    my_content = db.execute(
        select(func.count())
        .select_from(Resource)
        .where(
            Resource.status == "published",
            (Resource.author_id == ctx.user_id) | (Resource.created_by == ctx.user_id),
        )
    ).scalar_one()

    return {
        "groups": len(my_groups),
        "pending_requests": pending_requests,
        "open_questions": open_questions,
        "pending_authorizations": pending_auth,
        "pending_reviews": pending_reviews,
        "published_content": my_content,
    }
