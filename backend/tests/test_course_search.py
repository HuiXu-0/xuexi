"""批次 4：按课程/主题找资料 —— 服务端筛选、关键词覆盖正文、分页与可见范围。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from app.models.resources import Resource, ResourceNote


def _login(client, seeded, role: str = "student") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"account": role, "password": seeded["password"]},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _note(
    db,
    *,
    title: str,
    summary: str,
    body: str,
    updated_at: datetime,
    category: str = "programming",
    visibility: str = "campus",
    status_: str = "published",
    author: str = "u_teacher",
) -> str:
    rid = f"res_t_{uuid.uuid4().hex[:10]}"
    db.add(
        Resource(
            id=rid,
            resource_type="platform_note",
            title=title,
            summary=summary,
            status=status_,
            visibility=visibility,
            license_code="all_rights_reserved",
            category_id=category,
            source_type="teacher",
            author_id=author,
            created_by=author,
            version=1,
            published_at=updated_at if status_ == "published" else None,
            created_at=updated_at,
            updated_at=updated_at,
        )
    )
    db.flush()
    db.add(ResourceNote(resource_id=rid, body=body))
    return rid


def test_keyword_finds_note_body_at_25th_position(client, db, seeded):
    """T08：目标排在第 25 条、独有词只在正文后半段，也能被服务端筛选找到。"""
    now = datetime.now()
    filler_ids = []
    for i in range(24):
        filler_ids.append(
            _note(
                db,
                title=f"普通课堂笔记 {i}",
                summary="课堂内容整理",
                body="这是用于占位的普通正文内容。",
                updated_at=now - timedelta(minutes=i),
            )
        )
    target = _note(
        db,
        title="电路基础课堂笔记",
        summary="实验记录",
        body="前半部分是实验目的与器材。" + "。" * 120 + "这里记录节点电压法的独有步骤Kx9Q。",
        updated_at=now - timedelta(hours=3),
    )
    # 私有笔记包含同样的独有词：对其他人不可见，也不应出现在结果里
    private_id = _note(
        db,
        title="私有电路笔记",
        summary="草稿",
        body="私有内容 独有步骤Kx9Q 仅自己可见",
        updated_at=now,
        visibility="private",
        author="u_student",
    )
    db.commit()

    teacher = _login(client, seeded, "teacher")
    first_page = client.get(
        "/api/resources?resource_type=platform_note&scope=published&limit=10", headers=teacher
    ).json()
    assert len(first_page["items"]) == 10
    assert target not in {i["resource_id"] for i in first_page["items"]}, "前提：目标不在第一页"

    found = client.get(
        "/api/resources?resource_type=platform_note&scope=published&q=独有步骤Kx9Q",
        headers=teacher,
    ).json()
    ids = [i["resource_id"] for i in found["items"]]
    assert ids == [target], f"应只命中正文含独有词的目标：{ids}"
    assert found["total"] == 1
    assert private_id not in ids, "私有笔记不得因关键词命中泄露给他人"

    # 作者本人可以搜到自己的私有笔记
    student = _login(client, seeded, "student")
    own = client.get(
        "/api/resources?resource_type=platform_note&scope=published&q=独有步骤Kx9Q",
        headers=student,
    ).json()
    assert private_id in [i["resource_id"] for i in own["items"]]


def test_category_filter_sort_and_paging(client, db, seeded):
    now = datetime.now()
    a = _note(db, title="编程笔记 A", summary="x", body="正文", updated_at=now, category="hardware")
    b = _note(db, title="编程笔记 B", summary="x", body="正文", updated_at=now - timedelta(hours=1), category="programming")
    c = _note(db, title="编程笔记 C", summary="x", body="正文", updated_at=now - timedelta(hours=2), category="hardware")
    db.commit()
    headers = _login(client, seeded, "teacher")

    cat = client.get(
        "/api/resources?resource_type=platform_note&scope=published&category=hardware",
        headers=headers,
    ).json()
    assert {i["resource_id"] for i in cat["items"]} == {a, c}

    page1 = client.get(
        "/api/resources?resource_type=platform_note&scope=published&sort=updated&limit=2&offset=0",
        headers=headers,
    ).json()
    page2 = client.get(
        "/api/resources?resource_type=platform_note&scope=published&sort=updated&limit=2&offset=2",
        headers=headers,
    ).json()
    assert [i["resource_id"] for i in page1["items"]] == [a, b]
    assert [i["resource_id"] for i in page2["items"]] == [c]
    assert page1["total"] == 3 and page2["total"] == 3

    # 相关度排序：标题命中排在仅正文命中之前
    rel = client.get(
        "/api/resources?resource_type=platform_note&scope=published&q=编程笔记&sort=relevance",
        headers=headers,
    ).json()
    assert [i["resource_id"] for i in rel["items"]][:2] == [a, b]

    bad_sort = client.get(
        "/api/resources?resource_type=platform_note&scope=published&sort=hot",
        headers=headers,
    )
    assert bad_sort.status_code == 422


def test_keyword_search_agent_finds_body_word(client, db, seeded):
    """首页搜索走 /api/agents/search：关键词降级路径也要能命中笔记正文独有词。"""
    now = datetime.now()
    target = _note(
        db,
        title="数字电路复习",
        summary="触发器与计数器",
        body="前文略。" * 30 + "最后一段出现独有词 Zk7wQ。",
        updated_at=now,
    )
    db.commit()
    headers = _login(client, seeded, "teacher")
    res = client.post("/api/agents/search", headers=headers, json={"query": "Zk7wQ"})
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    ids = [item["resource_id"] for group in data["groups"] for item in group["items"]]
    assert target in ids, f"正文独有词应被首页搜索找到：{ids}"
