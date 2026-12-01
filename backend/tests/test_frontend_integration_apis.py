"""前后端核心衔接所依赖的新增/增强接口回归测试。"""

from __future__ import annotations

from tests.conftest import auth_header


def _login(client, seeded, account: str) -> str:
    r = client.post(
        "/api/auth/login",
        json={"account": account, "password": seeded["password"]},
    )
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_learning_skills_and_plans_list(client, db, seeded):
    from app.models.learning import (
        KnowledgeConcept,
        KnowledgeDomain,
        Skill,
        SkillConceptRelation,
    )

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

    token = _login(client, seeded, "student")
    h = auth_header(token)

    r_skills = client.get("/api/learning/skills")
    assert r_skills.status_code == 200
    skills = r_skills.json()
    assert any(s["skill_id"] == "sk_1" and "kc_1" in s["concept_ids"] for s in skills)

    r_goal = client.post(
        "/api/learning/goals",
        headers=h,
        json={"title": "学习 C 语言", "weekly_available_minutes": 300},
    )
    assert r_goal.status_code == 201
    goal_id = r_goal.json()["id"]

    # 即使前端不显式传 required_skill_ids，也能根据目标匹配知识本体
    r_gen = client.post(
        "/api/agents/learning-plans/generate",
        headers=h,
        json={"goal_id": goal_id, "required_skill_ids": []},
    )
    assert r_gen.status_code == 200, r_gen.text
    draft = r_gen.json()["data"]["draft"]
    assert len(draft["stages"]) >= 1

    r_conf = client.post(
        "/api/learning/plans/confirm",
        headers=h,
        json={"goal_id": goal_id, "draft": draft},
    )
    assert r_conf.status_code == 201, r_conf.text
    plan_id = r_conf.json()["plan_id"]

    r_list = client.get("/api/learning/plans", headers=h)
    assert r_list.status_code == 200
    plans = r_list.json()["items"]
    assert any(p["plan_id"] == plan_id and p["goal_title"] == "学习 C 语言" for p in plans)


def test_admin_assign_reviewer_and_enriched_teacher_queue(client, db, seeded):
    admin_token = _login(client, seeded, "admin")
    teacher_token = _login(client, seeded, "teacher")
    student_token = _login(client, seeded, "student")

    # 1. 管理员授予 teacher `reviewer` 能力位（不显式传 scope_grant_id 时自动绑定默认范围）
    r_assign = client.post(
        f"/api/admin/accounts/{seeded['accounts']['teacher']}/action",
        headers=auth_header(admin_token),
        json={"action": "assign", "capability": "reviewer", "reason": "分配课程内容审核职责"},
    )
    assert r_assign.status_code == 200, r_assign.text

    # 2. 教师登录后可见 reviewer 能力位
    r_me = client.get("/api/auth/me", headers=auth_header(teacher_token))
    assert r_me.status_code == 200
    assert "reviewer" in r_me.json()["capabilities"]

    # 3. 学生创建外部资源（带 url）并提交审核
    r_res = client.post(
        "/api/resources",
        headers=auth_header(student_token),
        json={
            "resource_type": "external_resource",
            "title": "ESP32 官方指南",
            "summary": "官方硬件文档入口",
            "url": "https://docs.espressif.com",
            "visibility": "campus",
        },
    )
    assert r_res.status_code == 201, r_res.text
    card = r_res.json()
    assert card["url"] == "https://docs.espressif.com"

    r_mod = client.post(
        "/api/moderation/check",
        headers=auth_header(student_token),
        json={
            "content_type": "external_resource",
            "content_id": card["resource_id"],
            "snapshot": {"title": card["title"], "summary": card["summary"]},
        },
    )
    assert r_mod.status_code == 200

    # 4. 教师查看队列能看到富化后的 title/snippet/agent_decision
    r_q = client.get("/api/moderation/teacher/queue", headers=auth_header(teacher_token))
    assert r_q.status_code == 200, r_q.text
    items = r_q.json()["items"]
    assert any(
        it["content_id"] == card["resource_id"]
        and it["title"] == "ESP32 官方指南"
        and "agent_decision" in it
        for it in items
    )

    # 5. 管理员审计日志包含本次授权动作
    r_audit = client.get("/api/admin/audit", headers=auth_header(admin_token))
    assert r_audit.status_code == 200
    assert any(e["action"] == "account.assign" for e in r_audit.json()["items"])
