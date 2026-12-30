"""批次 4 剩余项 + 批次 5 分项功能的接口回归。

覆盖：
- 分类来源统一（人工智能/其他可投稿、可筛选）；
- 竞赛往届属性、报名阶段、日期可信度分开（往届 + 官方确认可并存）；
- 列表/详情返回 author_name 等展示字段；相关推荐只返回可见条目并排除自身；
- 长文笔记 content_format=markdown 与作者工作稿读取接口；
- 最近阅读：仅本人、版本变化提示、撤权不返回、清空不影响收藏；
- 学习规划：试算不落库、确认一次建目标+计划+阶段+任务、同请求标识只落一份、
  超预算拒绝且不留正式目标；
- 论坛讨论：帖子详情、回复通知、解决标记权限与版本号。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.models.learning import (
    KnowledgeConcept,
    KnowledgeDomain,
    LearningGoal,
    LearningPlan,
    Skill,
    SkillConceptRelation,
)
from app.models.resources import (
    Resource,
    ResourceCompetition,
    ResourceNote,
    ResourceTag,
    Tag,
)


def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _make_resource(
    db,
    rid: str,
    *,
    rtype: str = "platform_note",
    title: str = "资料",
    body: str = "正文",
    status: str = "published",
    author_id: str = "u_student",
    visibility: str = "campus",
    category_id: str | None = "ai",
    tags: list[str] | None = None,
) -> Resource:
    now = datetime.now()
    row = Resource(
        id=rid,
        resource_type=rtype,
        title=title,
        summary="摘要",
        author_id=author_id,
        created_by=author_id,
        status=status,
        visibility=visibility,
        category_id=category_id,
        version=1,
        ft_search_text=f"{title} 摘要 {body}",
        published_at=now if status == "published" else None,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    if rtype == "platform_note":
        db.add(ResourceNote(resource_id=rid, body=body, content_format="plain"))
    for name in tags or []:
        tag = db.query(Tag).filter(Tag.name == name, Tag.tag_group == "tech").first()
        if tag is None:
            tag = Tag(id=f"tag_{name}", name=name, tag_group="tech", status="active")
            db.add(tag)
            db.flush()
        db.add(ResourceTag(resource_id=rid, tag_id=tag.id))
    db.commit()
    return row


# ══════════════════════════════════════════════════════════════
# 批次 4：分类、竞赛属性、展示字段、相关推荐
# ══════════════════════════════════════════════════════════════
def test_categories_ai_and_other_can_submit_and_filter(client, db, seeded):
    student = _login(client, seeded, "student")
    for category in ("ai", "other"):
        r = client.post(
            "/api/resources",
            headers=student,
            json={
                "resource_type": "platform_note",
                "title": f"{category} 方向笔记",
                "body": "正文",
                "category_id": category,
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["category_id"] == category

    r_bad = client.post(
        "/api/resources",
        headers=student,
        json={"resource_type": "platform_note", "title": "错分类", "body": "x", "category_id": "nope"},
    )
    assert r_bad.status_code == 422

    _make_resource(db, "res_ai_ok", title="人工智能公开笔记", category_id="ai")
    r_list = client.get("/api/resources?category=ai", headers=student)
    assert r_list.status_code == 200
    ids = [i["resource_id"] for i in r_list.json()["items"]]
    assert "res_ai_ok" in ids
    r_other = client.get("/api/resources?category=other", headers=student)
    assert all(i["category_id"] == "other" for i in r_other.json()["items"])


def test_competition_attributes_are_independent_and_filterable(client, db, seeded):
    student = _login(client, seeded, "student")
    r = client.post(
        "/api/resources",
        headers=student,
        json={
            "resource_type": "competition",
            "title": "电子设计竞赛（往届）",
            "summary": "往届资料",
            "category_id": "hardware",
            "edition_status": "past",
            "registration_stage": "ended",
            "date_certainty": "official_confirmed",
        },
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]
    row = db.get(Resource, rid)
    row.status = "published"
    row.published_at = datetime.now()
    db.commit()

    r_list = client.get(
        "/api/resources?resource_type=competition&edition=past&certainty=official_confirmed",
        headers=student,
    )
    items = r_list.json()["items"]
    assert any(i["resource_id"] == rid for i in items)
    card = next(i for i in items if i["resource_id"] == rid)
    assert card["edition_status"] == "past"
    assert card["registration_stage"] == "ended"
    assert card["date_certainty"] == "official_confirmed"

    r_cur = client.get("/api/resources?resource_type=competition&edition=current", headers=student)
    assert all(i["resource_id"] != rid for i in r_cur.json()["items"])

    bad = client.post(
        "/api/resources",
        headers=student,
        json={"resource_type": "competition", "title": "非法属性", "edition_status": "unknown_x"},
    )
    assert bad.status_code == 422


def test_display_fields_and_related_recommendations(client, db, seeded):
    student = _login(client, seeded, "student")
    teacher = _login(client, seeded, "teacher")
    _make_resource(db, "res_rel_a", title="节点电压法笔记", category_id="hardware", tags=["电路"])
    _make_resource(db, "res_rel_b", title="节点电压法案例", category_id="hardware", tags=["电路"])
    _make_resource(db, "res_rel_private", title="私有同标签", category_id="hardware", tags=["电路"], visibility="private", author_id="u_admin")
    _make_resource(db, "res_rel_other", title="无关笔记", category_id="programming", tags=["Python"])

    r_detail = client.get("/api/resources/res_rel_a", headers=student)
    assert r_detail.status_code == 200
    assert r_detail.json()["author_name"] == "student"

    r_list = client.get("/api/resources?q=节点电压法", headers=student)
    assert all("author_name" in i for i in r_list.json()["items"])

    r_rel = client.get("/api/resources/res_rel_a/related?limit=4", headers=student)
    assert r_rel.status_code == 200, r_rel.text
    ids = [i["resource_id"] for i in r_rel.json()["items"]]
    assert "res_rel_b" in ids
    assert "res_rel_a" not in ids          # 排除自身
    assert "res_rel_private" not in ids    # 无权/私有不返回
    assert len(ids) == len(set(ids))
    b_card = next(i for i in r_rel.json()["items"] if i["resource_id"] == "res_rel_b")
    assert "电路" in b_card["related_reason"]

    # 教师也看不到私有条目（不是自己的）
    r_rel_teacher = client.get("/api/resources/res_rel_a/related?limit=8", headers=teacher)
    assert "res_rel_private" not in [i["resource_id"] for i in r_rel_teacher.json()["items"]]


# ══════════════════════════════════════════════════════════════
# 批次 5：长文格式、最近阅读、学习规划、论坛讨论
# ══════════════════════════════════════════════════════════════
def test_long_form_note_markdown_format_and_working_draft(client, db, seeded):
    student = _login(client, seeded, "student")
    teacher = _login(client, seeded, "teacher")
    r = client.post(
        "/api/resources",
        headers=student,
        json={
            "resource_type": "platform_note",
            "title": "Markdown 实验笔记",
            "summary": "摘要",
            "body": "## 目标\n\n```python\nprint(1)\n```",
            "content_format": "markdown",
            "category_id": "programming",
        },
    )
    assert r.status_code == 201, r.text
    rid = r.json()["resource_id"]
    assert r.json()["content_format"] == "markdown"

    r_draft = client.get(f"/api/resources/{rid}/draft", headers=student)
    assert r_draft.status_code == 200
    assert r_draft.json()["content_format"] == "markdown"
    assert "```python" in r_draft.json()["body"]

    # 别人不能读作者工作稿
    assert client.get(f"/api/resources/{rid}/draft", headers=teacher).status_code == 404

    r_patch = client.patch(
        f"/api/resources/{rid}/note",
        headers=student,
        json={
            "base_version": 1,
            "title": "Markdown 实验笔记（修订）",
            "summary": "摘要",
            "body": "## 目标\n\n修订正文",
            "content_format": "markdown",
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["content_format"] == "markdown"
    r_draft2 = client.get(f"/api/resources/{rid}/draft", headers=student)
    assert "修订正文" in r_draft2.json()["body"]
    assert r_draft2.json()["working_version"] == 2

    bad = client.patch(
        f"/api/resources/{rid}/note",
        headers=student,
        json={"base_version": 2, "title": "x", "body": "y", "content_format": "html"},
    )
    assert bad.status_code == 422


def test_reading_history_private_version_change_and_visibility(client, db, seeded):
    student = _login(client, seeded, "student")
    teacher = _login(client, seeded, "teacher")
    _make_resource(db, "res_read_1", title="要读的资料", category_id="hardware")
    # 收藏应不受清除历史影响
    assert client.put("/api/resources/saved/res_read_1", headers=student).status_code == 200

    r_put = client.put(
        "/api/reading-history/res_read_1",
        headers=student,
        json={"version": 1, "paragraph": 3, "progress": 0.4},
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["paragraph"] == 3

    r_one = client.get("/api/reading-history/res_read_1", headers=student)
    assert r_one.json()["found"] is True and r_one.json()["version_changed"] is False

    # 别人看不到我的记录
    assert client.get("/api/reading-history", headers=teacher).json()["items"] == []
    assert client.get("/api/reading-history/res_read_1", headers=teacher).json()["found"] is False

    # 资料换版本后提示 version_changed，旧段落仍记录
    row = db.get(Resource, "res_read_1")
    row.version = 2
    db.commit()
    r_changed = client.get("/api/reading-history/res_read_1", headers=student)
    assert r_changed.json()["version_changed"] is True

    # 撤权后不再出现在列表（不返回受限标题）
    row = db.get(Resource, "res_read_1")
    row.visibility = "private"
    row.author_id = "u_teacher"
    db.commit()
    assert client.get("/api/reading-history", headers=student).json()["items"] == []

    # 恢复可见后可清空；收藏仍在
    row = db.get(Resource, "res_read_1")
    row.visibility = "campus"
    row.author_id = "u_student"
    db.commit()
    r_clear = client.delete("/api/reading-history", headers=student)
    assert r_clear.status_code == 200
    assert client.get("/api/reading-history", headers=student).json()["items"] == []
    saved = client.get("/api/resources/saved", headers=student).json()["items"]
    assert any(i["resource_id"] == "res_read_1" for i in saved)


def _seed_learning_ontology(db):
    db.add(KnowledgeDomain(id="kd_1", name="嵌入式"))
    db.add(
        KnowledgeConcept(
            id="kc_1",
            canonical_name="C 语言基础",
            domain_id="kd_1",
            difficulty="beginner",
            status="active",
        )
    )
    db.add(Skill(id="sk_1", name="C 语言编程", description="基础语法"))
    db.add(
        SkillConceptRelation(
            id="scr_1", skill_id="sk_1", concept_id="kc_1", confidence_label="reviewed"
        )
    )
    db.commit()


def test_planner_trial_confirm_idempotent_and_budget(client, db, seeded):
    _seed_learning_ontology(db)
    student = _login(client, seeded, "student")

    trial_body = {
        "title": "学习 C 语言",
        "goal_type": "skill_learning",
        "duration_weeks": 4,
        "weekly_available_minutes": 180,
        "required_skill_ids": [],
        "material_refs": [],
    }
    r_trial = client.post("/api/learning/plans/trial", headers=student, json=trial_body)
    assert r_trial.status_code == 200, r_trial.text
    data = r_trial.json()
    assert data["budget"]["budget_minutes"] == 720
    assert data["validation_errors"] == []
    assert len(data["draft"]["stages"]) >= 1
    # 试算不创建正式目标
    assert db.execute(select(LearningGoal)).scalars().all() == []

    # 周数不合规：试算返回校验问题
    r_bad = client.post(
        "/api/learning/plans/trial", headers=student, json={**trial_body, "duration_weeks": 5}
    )
    assert any("周数" in e for e in r_bad.json()["validation_errors"])

    confirm_body = {
        "goal": {
            "title": "学习 C 语言",
            "goal_type": "skill_learning",
            "duration_weeks": 4,
            "weekly_available_minutes": 180,
            "required_skill_ids": [],
            "material_refs": [],
        },
        "draft": data["draft"],
        "request_id": "req_confirm_001",
    }
    r_conf = client.post("/api/learning/plans/confirm", headers=student, json=confirm_body)
    assert r_conf.status_code == 201, r_conf.text
    plan_id = r_conf.json()["plan_id"]
    assert r_conf.json()["duration_weeks"] == 4

    # 同请求标识重试：返回同一份计划，不重复创建目标/计划
    r_again = client.post("/api/learning/plans/confirm", headers=student, json=confirm_body)
    assert r_again.status_code == 201
    assert r_again.json()["plan_id"] == plan_id
    assert r_again.json().get("deduplicated") is True
    assert len(db.execute(select(LearningPlan)).scalars().all()) == 1
    assert len(db.execute(select(LearningGoal)).scalars().all()) == 1

    # 计划详情回读目标类型、周数与每周分钟
    detail = client.get(f"/api/learning/plans/{plan_id}", headers=student)
    assert detail.status_code == 200
    assert detail.json()["duration_weeks"] == 4
    assert detail.json()["weekly_available_minutes"] == 180
    assert detail.json()["goal_type"] == "skill_learning"

    # 超预算草案被拒绝：不落新目标、不落新计划
    over = dict(confirm_body)
    over["draft"] = {
        **data["draft"],
        "stages": [
            {
                **data["draft"]["stages"][0],
                "tasks": [
                    {**data["draft"]["stages"][0]["tasks"][0], "estimated_minutes": 800}
                ],
            }
        ],
    }
    over["request_id"] = "req_confirm_over"
    r_over = client.post("/api/learning/plans/confirm", headers=student, json=over)
    assert r_over.status_code == 422
    assert len(db.execute(select(LearningGoal)).scalars().all()) == 1
    assert len(db.execute(select(LearningPlan)).scalars().all()) == 1


def test_forum_discussion_detail_reply_notify_and_resolve(client, db, seeded):
    student = _login(client, seeded, "student")
    teacher = _login(client, seeded, "teacher")

    r_group = client.post(
        "/api/forum/groups",
        headers=student,
        json={
            "title": "讨论测试组",
            "description": "用于验证帖子详情",
            "join_policy": "open",
            "visibility": "campus",
        },
    )
    assert r_group.status_code in (200, 201), r_group.text
    group_id = r_group.json().get("group_id") or r_group.json().get("id")
    assert group_id

    r_post = client.post(
        "/api/forum/posts",
        headers=student,
        json={"title": "如何调试串口？", "body": "已经检查了波特率。", "group_id": group_id, "kind": "question"},
    )
    assert r_post.status_code == 200, r_post.text
    post_id = r_post.json()["post_id"]

    # 回复：通知楼主一条（去重键绑定回复编号）
    r_reply = client.post(
        f"/api/forum/posts/{post_id}/replies",
        headers=teacher,
        json={"body": "再看一下引脚复用配置。"},
    )
    assert r_reply.status_code == 200, r_reply.text
    r_notif = client.get("/api/notifications?limit=10", headers=student)
    items = r_notif.json()["items"]
    assert any(n["kind"] == "forum_reply" and post_id in (n.get("link") or "") for n in items)

    # 详情：回复可回读，带作者显示名与小组名；楼主可标记解决
    detail = client.get(f"/api/forum/posts/{post_id}", headers=student)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["author_name"] == "student"
    assert body["group_name"] == "讨论测试组"
    assert len(body["replies"]) == 1
    assert body["replies"][0]["author_name"] == "teacher"
    assert body["can_resolve"] is True

    # 非楼主/非管理者（且不是本组成员）不能标记解决
    r_forbidden = client.post(
        f"/api/forum/posts/{post_id}/resolve", headers=teacher, json={"resolved": True}
    )
    assert r_forbidden.status_code == 403

    r_resolve = client.post(
        f"/api/forum/posts/{post_id}/resolve", headers=student, json={"resolved": True}
    )
    assert r_resolve.status_code == 200, r_resolve.text
    assert r_resolve.json()["resolved"] is True
    assert r_resolve.json()["version"] == 2
