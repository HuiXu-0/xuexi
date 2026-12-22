"""V1.0 发布门槛，按需单独运行；汇总页面观察和数据库结果后统一断言。"""

import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import (
    Category, ForumGroup, ForumGroupMember, ForumJoinRequest, LearningProfile,
    ModerationCase, ModerationRule, ModerationRuleVersion, Resource, ResourceExternal, ResourceNote,
    ResourceTag, Tag, TeacherNotice,
)
from tests.test_governance_browser import run_browser

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_RELEASE_CHECK") != "1", reason="仅在隔离测试库手动运行发布验收"
)


def test_release_journeys(db, seeded, tmp_path, monkeypatch):
    from app.services import agent_llm
    monkeypatch.setattr(agent_llm, "analyze_content", lambda *a, **kw: {"recommendation": "review"})
    group = ForumGroup(id="lab", name="电路研习组", creator_id="u_teacher", member_count=1)
    db.add_all([
        group,
        LearningProfile(user_id="u_student", basics='{"grade":"大二"}',
                        preferences='{"weekly_minutes":120}'),
        Category(id="old", name="实验课"), Category(id="new", name="实践课"),
        Tag(id="a", name="电工"), Tag(id="b", name="电路"),
        Resource(id="mine", title="我的课堂笔记", resource_type="platform_note",
                 author_id="u_student", status="published"),
        ModerationRule(id="length", name="内容长度超限", rule_type="deterministic",
                       body="limit = 20000"),
    ])
    for rid, kind, title in [
        ("note", "platform_note", "基尔霍夫定律笔记"),
        ("link", "external_resource", "电路教材入口"),
        ("case", "project_case", "课程案例样本"),
        ("contest", "competition", "竞赛样本"),
    ]:
        db.add(Resource(id=rid, title=title, summary="课堂资料", ft_search_text=title,
                        resource_type=kind, author_id="u_teacher", status="published",
                        category_id="old"))
    db.flush()
    db.add_all([
        ForumGroupMember(id="lab:u_teacher", group_id="lab", user_id="u_teacher", role="owner"),
        ResourceNote(resource_id="note", body="节点电流实验正文"),
        ResourceNote(resource_id="mine", body="课堂笔记原稿"),
        ResourceExternal(resource_id="link", url="https://example.test/course"),
        ResourceTag(resource_id="note", tag_id="a"),
        ResourceTag(resource_id="note", tag_id="b"),
        ModerationRuleVersion(id="length-v1", rule_id="length", version=1, body="limit = 20000"),
    ])
    db.add(Resource(id="reviewable", title="实验读数复核", resource_type="platform_note",
                    status="review", visibility="campus", author_id="u_student"))
    db.flush()
    db.add(ResourceNote(resource_id="reviewable", body="复核后的电压记录"))
    db.add(ModerationCase(id="review-note", content_type="platform_note", content_id="reviewable",
                          status="pending_human_review", submitter_id="u_student", content_version=1,
                          snapshot=json.dumps({"title": "实验读数复核", "body": "复核后的电压记录"})))
    db.commit()
    report = tmp_path / "observations.json"
    run_browser("verify-release.mjs", seeded, str(report))
    findings = json.loads(report.read_text(encoding="utf-8"))
    db.expire_all()
    profile = db.get(LearningProfile, "u_student")
    assert json.loads(profile.preferences)["weekly_minutes"] == 120
    assert json.loads(profile.basics)["direction"] == "电路设计"
    assert db.get(Resource, "reviewable").status == "published"
    assert db.get(ModerationCase, "review-note").status == "approved"
    assert db.get(Resource, "mine").status == "draft"
    assert db.get(ResourceNote, "mine").body == "修改后的课堂笔记"
    assert db.scalar(select(ModerationCase.id).where(ModerationCase.content_id == "mine")) is None
    saved = db.scalars(select(Resource).where(Resource.title == "独立存稿实验")).one()
    assert saved.version == 2 and saved.status == "review"
    assert db.get(ResourceNote, saved.id).body == "重新编辑后保留的正文"
    case = db.scalars(select(ModerationCase).where(ModerationCase.content_id == saved.id)).one()
    assert case.content_version == 2 and case.status == "pending_human_review"
    notice = db.scalars(select(Resource).where(Resource.title == "内测通知草稿")).one()
    assert notice.status == "draft" and notice.notice.body == "只在测试库使用"
    assert db.scalar(select(ForumJoinRequest.status).where(
        ForumJoinRequest.applicant_id == "u_student", ForumJoinRequest.group_id == "lab"
    )) == "approved"
    assert db.scalar(select(TeacherNotice.body).where(TeacherNotice.group_id == "lab")) == "带实验板"
    assert json.loads(group.rules) == ["先读教材", "附实验记录"]
    assert db.get(ModerationRule, "length").body == "limit = 20000"
    assert db.get(Category, "old").status == "disabled"
    assert all(db.get(Resource, rid).category_id == "new" for rid in ("note", "link", "case", "contest"))
    assert db.get(Tag, "a").canonical_tag_id == "b"
    assert list(db.scalars(select(ResourceTag.tag_id).where(ResourceTag.resource_id == "note"))) == ["b"]
    members = set(db.scalars(select(ForumGroupMember.user_id).where(ForumGroupMember.group_id == "lab")))
    checks = {
        "保留未编辑年级": json.loads(profile.basics).get("grade") == "大二",
        "批准后申请人成为成员": "u_student" in members and group.member_count == len(members),
    }
    print(f"数据库：小组人数={group.member_count}，成员关系数={len(members)}，{checks}")
    findings.extend(name for name, passed in checks.items() if not passed)
    assert not findings, "\n".join(findings)


def test_review_only_applies_to_submitted_revision(db, seeded, monkeypatch):
    """作者送审后继续改稿；审核员的旧任务不得发布新稿。"""
    from app.services import agent_llm

    monkeypatch.setattr(agent_llm, "analyze_content", lambda *a, **kw: {"recommendation": "review"})
    with TestClient(app) as api:
        def login(role):
            result = api.post("/api/auth/login", json={"account": role, "password": seeded["password"]})
            assert result.status_code == 200
            return {"Authorization": "Bearer " + result.json()["access_token"]}

        student, admin = login("student"), login("admin")
        original = {"title": "课程笔记", "body": "初稿"}
        created = api.post("/api/resources", headers=student,
                           json={"resource_type": "platform_note", **original})
        assert created.status_code == 201
        rid = created.json()["resource_id"]
        submitted = api.post("/api/moderation/check", headers=student, json={
            "content_type": "platform_note", "content_id": rid, "content_version": 1,
            "snapshot": original,
        })
        assert submitted.status_code == 200
        case_id = submitted.json()["data"]["case_id"]
        edit = api.patch(f"/api/resources/{rid}/note", headers=student,
                         json={**original, "body": "尚未提交的第二稿"})
        if edit.status_code == 409:
            assert db.get(Resource, rid).version == 1
            return
        assert edit.status_code == 200 and edit.json()["version"] == 2
        review = api.post(f"/api/moderation/cases/{case_id}/review", headers=admin,
                          json={"action": "approve", "reason": "初稿复核完成"})
        row = db.get(Resource, rid)
        print(f"复核初稿：HTTP {review.status_code}，当前 v{row.version} 状态 {row.status}")
        assert row.status != "published"
        assert review.status_code in (409, 422)
