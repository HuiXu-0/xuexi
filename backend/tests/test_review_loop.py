"""审核闭环的语义断言。

## 背景

M5 之前的实现有三个问题，把「学生提交 → 教师审核 → 内容可见」这条路彻底堵死了：

1. **「必填字段缺失」规则把选填字段也当必填**
   它的实现是「遍历所有字段，任一为空就命中」——
   而笔记的 `url` / `source_note` 本来就是空的（选填），
   于是**发一篇不带链接的笔记会被硬规则直接拒绝**，
   哪怕模型明明白白写着「未发现任何风险特征」。

2. **模型判 reject 会自动拒绝，案件直接进终态**
   设计书 §5.7：「自动拒绝只允许用于经过平台确认、可解释、可测试的硬规则。
   其余模型判断默认 REVIEW。」
   于是模型一次误判 → 案件 `rejected` → 教师再也 approve 不了 → 内容永远发不出去。

3. **案件状态与内容状态各走各的**
   Agent 判 ALLOW 时只把案件置成 `approved`，**内容却永远卡在 `draft`** ——
   案件批了、内容发不出去。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from app.models.moderation import ModerationCase, ModerationRule
from app.models.resources import Resource
from app.models.users import ScopeGrant, UserCapability
from app.services import moderation_service as svc
from app.services.moderation_rules import check_deterministic


# ═════════════════════════════════════════════════════════════
# 种子辅助
# ═════════════════════════════════════════════════════════════
def _seed_rules(db) -> None:
    """写入确定性规则（与 scripts/migrate_seed.py 的清单一致）。

    **此前全项目没有任何测试种过规则** —— 规则引擎零覆盖，
    于是「必填字段缺失把选填字段也当必填」这个缺陷一直没被发现。
    """
    rows = [
        ("mr_required", "必填字段缺失", "deterministic", "全部提交字段", "high", "标题与正文不得为空"),
        ("mr_length", "内容长度超限", "deterministic", "全部提交字段", "medium", "limit = 20000"),
        ("mr_badlink", "恶意链接域名", "deterministic", "帖子 / 资源链接", "high", ""),
        ("mr_repeat", "高频重复提交", "deterministic", "全部提交字段", "medium", ""),
    ]
    for rid, name, rtype, scope, severity, body in rows:
        db.add(
            ModerationRule(
                id=rid,
                name=name,
                rule_type=rtype,
                scope=scope,
                severity=severity,
                enabled=True,
                body=body,
                created_at=datetime.now(),
            )
        )
    db.commit()


def _seed_reviewer(db) -> None:
    """给教师账号的审核能力位补上**范围**。

    设计书 §5.12：审核职责必须带 scope_grant ——
    没有范围的审核权等于全站审核，那不是授权而是管理员。

    seeded fixture 已经给教师种了 reviewer 能力位（但没有范围），
    所以这里是**补范围**而不是新增 —— user_capabilities 对 (user_id, code) 有唯一约束。
    """
    sg_id = "sg_test_reviewer"
    sg = db.get(ScopeGrant, sg_id)
    if sg is None:
        db.add(
            ScopeGrant(
                id=sg_id,
                label="测试审核范围",
                resource_types="platform_note,external_resource,project_case,competition",
            )
        )
        db.flush()
    cap = (
        db.query(UserCapability)
        .filter(UserCapability.user_id == "u_teacher", UserCapability.code == "reviewer")
        .first()
    )
    if cap is None:
        db.add(
            UserCapability(
                id="cap_test_reviewer",
                user_id="u_teacher",
                code="reviewer",
                scope_grant_id=sg_id,
                granted_by="u_admin",
                granted_at=datetime.now(),
            )
        )
    else:
        cap.scope_grant_id = sg_id
    db.commit()


def _make_resource(db, title: str = "一篇笔记", body: str = "正文内容") -> str:
    rid = f"res_{uuid.uuid4().hex[:12]}"
    db.add(
        Resource(
            id=rid,
            resource_type="platform_note",
            title=title,
            summary=body[:100],
            status="draft",
            visibility="campus",
            license_code="all_rights_reserved",
            source_type="student",
            author_id="u_student",
            created_by="u_student",
            version=1,
            ft_search_text=f"{title} {body}",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
    )
    db.commit()
    return rid


def _make_case(db, resource_id: str, snapshot: dict) -> str:
    cid = f"MOD-{uuid.uuid4().hex[:12].upper()}"
    db.add(
        ModerationCase(
            id=cid,
            content_type="platform_note",
            content_id=resource_id,
            content_version=1,
            snapshot=json.dumps(snapshot, ensure_ascii=False),
            submitter_id="u_student",
            status="created",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
    )
    db.commit()
    return cid


def _get_case(db, cid: str) -> ModerationCase:
    return db.get(ModerationCase, cid)


def _get_resource(db, rid: str) -> Resource:
    return db.get(Resource, rid)


def _allow(fields) -> dict:
    return {"recommendation": "allow", "risk_level": "low", "reasoning": "未发现任何风险特征。"}


def _reject(fields) -> dict:
    return {
        "recommendation": "reject",
        "risk_level": "high",
        "reasoning": "判断为垃圾广告。",
        "evidence": [{"text_span": "限时免费领取各类证书", "rule_category": "垃圾广告"}],
    }


# ═════════════════════════════════════════════════════════════
# ① 必填字段规则：只看真必填的
# ═════════════════════════════════════════════════════════════
def test_required_rule_ignores_optional_empty_fields(db, seeded):
    """url / source_note 为空不该命中必填规则。

    这是实际发生的场景：发一篇不带链接的笔记被硬规则直接拒绝，
    而模型说「未发现任何风险特征」。
    """
    _seed_rules(db)
    res = check_deterministic(
        db,
        fields={
            "title": "数据结构复习总结",
            "summary": "复习笔记",
            "body": "正文内容",
            "url": "",
            "source_note": "",
        },
        submitter_id="u_student",
    )
    assert not res.hard_fail, f"选填字段为空不该硬拒：{res.hard_fail_detail}"


def test_required_rule_hits_when_title_empty(db, seeded):
    """标题为空 → 命中。"""
    _seed_rules(db)
    res = check_deterministic(
        db,
        fields={"title": "", "body": "正文内容", "url": ""},
        submitter_id="u_student",
    )
    assert res.hard_fail, "标题为空应该命中必填规则"


def test_required_rule_hits_when_body_and_url_both_empty(db, seeded):
    """正文与链接都空 → 命中（有内容才能审）。"""
    _seed_rules(db)
    res = check_deterministic(
        db,
        fields={"title": "标题", "body": "", "url": "", "summary": ""},
        submitter_id="u_student",
    )
    assert res.hard_fail, "正文与链接都为空应该命中必填规则"


def test_required_rule_accepts_resource_with_url_only(db, seeded):
    """外部资源只填链接（没有正文）→ 不该命中。"""
    _seed_rules(db)
    res = check_deterministic(
        db,
        fields={"title": "ESP-IDF 编程指南", "body": "", "url": "https://docs.espressif.com"},
        submitter_id="u_student",
    )
    assert not res.hard_fail, f"只填链接的外部资源不该硬拒：{res.hard_fail_detail}"


# ═════════════════════════════════════════════════════════════
# ② 模型判 reject → 待人工复核，不是终态
# ═════════════════════════════════════════════════════════════
def test_model_reject_goes_to_human_review_not_terminal(db, seeded):
    """模型说 reject → 案件 pending_human_review，教师还有机会推翻。

    设计书 §5.7：「自动拒绝只允许用于经过平台确认、可解释、可测试的硬规则。
    其余模型判断默认 REVIEW。」
    """
    _seed_rules(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "限时免费领取各类证书", "body": "内部资料低价出售"})

    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_reject)

    case = _get_case(db, cid)
    assert case.status == "pending_human_review", (
        f"模型判 reject 后案件状态应是待人工复核，实际 {case.status}"
    )
    # 内容保持 draft，等人工处置
    assert _get_resource(db, rid).status == "draft", "待人工复核的内容不该被自动改状态"


# ═════════════════════════════════════════════════════════════
# ③ ALLOW → 内容自动发布
# ═════════════════════════════════════════════════════════════
def test_allow_publishes_content_with_published_at(db, seeded):
    """模型判 allow → 案件 approved，内容 published 且有发布时间。

    设计书 §5.7：ALLOW 的后续是「由业务服务推进发布」。
    早前这里只改案件状态，内容永远卡在 draft —— 案件批了却发不出去。
    """
    _seed_rules(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "Python 学习笔记", "body": "一段正常的笔记内容"})

    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_allow)

    case = _get_case(db, cid)
    assert case.status == "approved", f"案件状态应为 approved，实际 {case.status}"
    res = _get_resource(db, rid)
    assert res.status == "published", f"内容应自动发布，实际 {res.status}"
    assert res.published_at is not None, "发布的内容必须有发布时间"


def test_allow_does_not_republish_already_published_content(db, seeded):
    """已经是 published 的内容被再次 ALLOW → 不该改状态。"""
    _seed_rules(db)
    rid = _make_resource(db)
    db.get(Resource, rid).status = "published"
    db.commit()
    cid = _make_case(db, rid, {"title": "标题", "body": "正文"})

    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_allow)
    assert _get_resource(db, rid).status == "published"


# ═════════════════════════════════════════════════════════════
# ④ 硬规则拒绝 → 内容置 removed
# ═════════════════════════════════════════════════════════════
def test_hard_rule_reject_removes_content(db, seeded):
    """命中硬规则 → 案件 rejected，内容 removed。"""
    _seed_rules(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "", "body": ""})

    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_allow)

    case = _get_case(db, cid)
    assert case.status == "rejected", f"案件状态应为 rejected，实际 {case.status}"
    assert _get_resource(db, rid).status == "removed", "被硬规则拒的内容应置为 removed"


# ═════════════════════════════════════════════════════════════
# ⑤ 人工处置 → 内容跟着变
# ═════════════════════════════════════════════════════════════
def test_teacher_approve_publishes_pending_content(db, seeded):
    """教师对「待人工复核」的案件点通过 → 内容 published + 有发布时间。"""
    _seed_rules(db)
    _seed_reviewer(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "标题", "body": "正文"})
    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_reject)
    assert _get_case(db, cid).status == "pending_human_review"

    svc.apply_review_action(
        db,
        case=_get_case(db, cid),
        actor_id="u_teacher",
        actor_type="teacher",
        action="approve",
        reason="内容完整，同意发布。",
    )

    case = _get_case(db, cid)
    res = _get_resource(db, rid)
    assert case.status == "approved", f"案件状态应为 approved，实际 {case.status}"
    assert res.status == "published", f"内容应变成 published，实际 {res.status}"
    assert res.published_at is not None, "发布的内容必须有发布时间"


def test_teacher_return_sends_content_back(db, seeded):
    """教师退回 → 内容回到 returned（可修改后重投）。"""
    _seed_rules(db)
    _seed_reviewer(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "标题", "body": "正文"})
    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_reject)

    svc.apply_review_action(
        db,
        case=_get_case(db, cid),
        actor_id="u_teacher",
        actor_type="teacher",
        action="return",
        reason="请补充来源。",
    )
    assert _get_resource(db, rid).status == "returned"


def test_cannot_approve_a_rejected_case(db, seeded):
    """已 rejected 的案件不能再 approve（状态机守住终态）。"""
    _seed_rules(db)
    rid = _make_resource(db)
    cid = _make_case(db, rid, {"title": "", "body": ""})
    svc.analyze_case(db, _get_case(db, cid), llm_analyzer=_allow)
    assert _get_case(db, cid).status == "rejected"

    try:
        svc.apply_review_action(
            db,
            case=_get_case(db, cid),
            actor_id="u_admin",
            actor_type="admin",
            action="approve",
            reason="想翻案",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("已 rejected 的案件不该能被 approve")

    assert _get_resource(db, rid).status == "removed", "被拒内容不该因为翻案成功而变成 published"


# ═════════════════════════════════════════════════════════════
# ⑥ envelope 的状态映射（与 §8.2 的六种状态对齐）
# ═════════════════════════════════════════════════════════════
def test_hard_rule_reject_envelope_is_failed(client, db, seeded, monkeypatch):
    """硬规则命中 → envelope status 是 failed（内容确实被拒）。

    与「模型判断 → pending_review」配对：
    设计书 §8.2.1 说 failed=内容有问题、safe_fallback=服务挂了，
    混成同一个提示就是在跟用户说错话。
    """
    from app.api.v1 import moderation as mod_api

    _seed_rules(db)

    # 模型说「没问题」，但确定性规则会硬拒（标题与正文都空）
    monkeypatch.setattr(
        mod_api.agent_llm,
        "analyze_content",
        lambda db, fields, **kwargs: {
            "recommendation": "allow",
            "risk_categories": [],
            "risk_level": "low",
            "evidence": [],
            "uncertainty_reasons": [],
            "reasoning": "测试",
        },
    )

    rid = _make_resource(db, "", "")
    r = client.post(
        "/api/moderation/check",
        headers={"Authorization": "Bearer " + _login_token(client, seeded, "student")},
        json={
            "content_type": "platform_note",
            "content_id": rid,
            "snapshot": {"title": "", "body": ""},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["decision"] == "REJECT", (
        f"硬规则命中应是 REJECT，实际 {r.json()['data']['decision']}"
    )
    assert r.json()["status"] == "failed", (
        f"硬规则拒绝的 envelope 应为 failed，实际 {r.json()['status']}"
    )


def _login_token(client, seeded, role="student") -> str:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    return r.json()["access_token"]
