"""教师端数据入库。

## 为什么单独一个模块

教师端 6 个页面里，此前只有审核任务页接了后端，其余 5 个读的是
`src/data/teacher.js` 里的静态示例 —— 服务器上没有任何对应记录。
这些数据散在四个表里：

    forum_groups                 学习小组（含目标 / 标签 / 频道 / 规则）
    forum_join_requests          成员加入申请
    teacher_notices              教师发布的官方通知
    teacher_questions            学生向教师提出的问题

另有两条走既有表：
    resources                     教师发布的内容（公告 / 资源）
    resource_case_authorizations  案例展示范围的确认记录（§6.3.3）

单独成文件而不是塞进 `migrate_seed.py`（已 900 行），
是为了让「教师端」这一条线能单独读、单独跑、单独改。

## 幂等

`migrate_columns` 补列、`seed_teacher_data` 种数据，都设计成可以重复跑：
先查后写，不重复插入。种子脚本早前因为审核规则不判存在而撞主键整个失败，
所以这里一律走「存在则跳过」。
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.resources import (  # noqa: E402
    ForumGroup,
    Resource,
    ResourceExternal,
    ResourceProjectCase,
)
from app.models.teacher_ops import (  # noqa: E402
    ForumJoinRequest,
    ResourceCaseAuthorization,
    TeacherNotice,
    TeacherQuestion,
)

_FRONTEND_JSON = BACKEND_ROOT / "scripts" / "_frontend_data.json"

# 教师端小组的可见范围词表映射：
# 前端的 scope 是描述性文本（"面向电子信息工程 2023 级…"），
# 不是可见范围词表，所以描述存 scope_text，visibility 走受控值。
_VISIBILITY = "campus"


def _frontend_data() -> dict:
    """取前端静态数据（与 migrate_seed.py 同一份导出）。"""
    dump_script = BACKEND_ROOT / "scripts" / "dump_frontend_data.mjs"
    result = subprocess.run(
        ["node", str(dump_script), str(_FRONTEND_JSON)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise RuntimeError(
            "导出前端数据失败（需要 Node.js）：\n" + (result.stderr or result.stdout)
        )
    return json.loads(_FRONTEND_JSON.read_text(encoding="utf-8"))


def _date(value: str | None) -> datetime | None:
    """解析 'YYYY-MM-DD'；解析不了就返回 None（不猜、不抛）。"""
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(value)[: len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


# ══════════════════════════════════════════════════════════════
# 补列
# ══════════════════════════════════════════════════════════════
_COLUMN_ADDITIONS = [
    ("forum_groups", "goal", "TEXT NULL"),
    ("forum_groups", "tags", "TEXT NULL"),
    ("forum_groups", "icon", "VARCHAR(64) NULL"),
    ("forum_groups", "scope_text", "TEXT NULL"),
    (
        "forum_groups",
        "updated_at",
        "DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP",
    ),
]


def migrate_columns(db: Session) -> None:
    """幂等地补齐新增列。

    MySQL 不支持 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`，
    所以先查 information_schema 再决定要不要 ALTER。
    """
    for table, column, ddl in _COLUMN_ADDITIONS:
        found = db.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = :c"
            ),
            {"t": table, "c": column},
        ).scalar_one()
        if not found:
            db.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{column}` {ddl}"))
            print(f"    · 新增列 {table}.{column}")
    db.commit()


# ══════════════════════════════════════════════════════════════
# 种子
# ══════════════════════════════════════════════════════════════
def seed_teacher_data(db: Session) -> None:
    """导入教师端数据（src/data/teacher.js）。"""
    data = _frontend_data()
    teacher = data.get("teacher") or {}

    groups = teacher.get("teacherGroups") or []
    requests = teacher.get("pendingJoinRequests") or []
    notices = teacher.get("officialNotices") or []
    questions = teacher.get("studentQuestions") or []
    published = teacher.get("teacherPublishedItems") or []

    # ── 小组 ──
    for g in groups:
        gid = g["id"]
        if db.get(ForumGroup, gid) is not None:
            continue
        db.add(
            ForumGroup(
                id=gid,
                name=g["title"],
                description=g.get("desc", ""),
                goal=g.get("goal", ""),
                tags=json.dumps(g.get("tags", []), ensure_ascii=False),
                icon=g.get("icon", "i-users"),
                scope_text=g.get("scope", ""),
                creator_id="u_teacher",
                join_policy=g.get("joinMode", "approve"),
                visibility=_VISIBILITY,
                status=g.get("status", "active"),
                channels=json.dumps(g.get("channels", []), ensure_ascii=False),
                rules=json.dumps(g.get("rules", []), ensure_ascii=False),
                member_count=int(g.get("members", 0)),
                created_at=datetime.now(),
                updated_at=datetime.now(),
            )
        )
    db.flush()

    # ── 加入申请 ──
    for r in requests:
        rid = r["id"]
        if db.get(ForumJoinRequest, rid) is not None:
            continue
        db.add(
            ForumJoinRequest(
                id=rid,
                group_id=r["groupId"],
                applicant_name=r.get("applicant", ""),
                reason=r.get("reason", ""),
                status=r.get("status", "pending"),
                created_at=_date(r.get("appliedAt")) or datetime.now(),
            )
        )
    db.flush()

    # ── 官方通知 ──
    for n in notices:
        nid = n["id"]
        if db.get(TeacherNotice, nid) is not None:
            continue
        db.add(
            TeacherNotice(
                id=nid,
                title=n["title"],
                publisher=n.get("publisher", ""),
                publisher_unit=n.get("publisherUnit", ""),
                body=n.get("body", ""),
                importance=n.get("importance", "normal"),
                visibility=_VISIBILITY,
                pinned=bool(n.get("pinned")),
                state=n.get("state", "published"),
                changes=json.dumps(n.get("changes", []), ensure_ascii=False),
                published_at=_date(n.get("publishedAt")),
                expires_at=_date(n.get("expireAt")),
                created_at=datetime.now(),
            )
        )
    db.flush()

    # ── 学生提问 ──
    for q in questions:
        qid = q["id"]
        if db.get(TeacherQuestion, qid) is not None:
            continue
        db.add(
            TeacherQuestion(
                id=qid,
                kind=q.get("kind", "小组提问"),
                title=q["title"],
                body=q.get("excerpt", ""),
                asker_name=q.get("from", ""),
                group_title=q.get("group", ""),
                priority=q.get("priority", "normal"),
                status=q.get("status", "pending"),
                due_at=_date(q.get("dueAt")),
                created_at=_date(q.get("askedAt")) or datetime.now(),
            )
        )
    db.flush()

    # ── 教师发布的内容 ──
    #
    # 这些内容是要给学生看的（教师发布的内容本来就该被学生看到），
    # 所以走正常的 resources 表 —— 学生端列表页会读到它们。
    for p in published:
        pid = p["id"]
        if db.get(Resource, pid) is not None:
            continue
        kind = p.get("kind", "资源")
        rtype = "platform_note" if kind == "公告" else "external_resource"
        # scope 是描述性文本（"课程范围可见" / 小组名）→ 落到受控词表
        visibility = "campus" if "课程" in str(p.get("scope", "")) else "members"
        db.add(
            Resource(
                id=pid,
                resource_type=rtype,
                title=p["title"],
                summary=p.get("desc", ""),
                author_id="u_teacher",
                created_by="u_teacher",
                status=p.get("state", "published"),
                visibility=visibility,
                license_code="all_rights_reserved",
                published_at=_date(p.get("publishedAt")),
                created_at=datetime.now(),
            )
        )
        if rtype == "external_resource":
            # 外部资源要配套的链接行，否则卡片的链接字段是空的
            db.add(
                ResourceExternal(
                    resource_id=pid,
                    url="",
                    source_platform="课程组",
                    link_status="unknown",
                )
            )
    db.flush()

    # ── 案例展示范围的确认记录（§6.3.3）──
    #
    # 挂在**已有的案例**上 —— 案例是 resources 里的一条记录，
    # 所以外键指向 resources(id)。
    cases = [
        c
        for c in db.execute(
            text(
                "SELECT r.id, r.title FROM resources r "
                "JOIN resource_project_cases p ON p.resource_id = r.id "
                "ORDER BY r.id LIMIT 4"
            )
        ).all()
    ]
    states = ["pending", "accepted", "partial", "pending"]
    for idx, (case_id, case_title) in enumerate(cases):
        auth_id = f"CA-{idx + 1:03d}"
        if db.get(ResourceCaseAuthorization, auth_id) is not None:
            continue
        db.add(
            ResourceCaseAuthorization(
                id=auth_id,
                case_id=case_id,
                case_title=case_title,
                student_id="u_student",
                sections=json.dumps(
                    {
                        "intro": True,
                        "process": idx != 3,
                        "doc": idx in (0, 1),
                        "source": idx == 1,
                        "screenshot": idx == 0,
                        "contact": False,
                        "members": idx in (0, 2),
                        "license": True,
                    },
                    ensure_ascii=False,
                ),
                state=states[idx % len(states)],
                note="等待学生确认最终公开范围" if states[idx % len(states)] == "pending" else "",
                confirmed_at=None if states[idx % len(states)] == "pending" else datetime.now(),
                updated_at=datetime.now(),
            )
        )

    db.commit()


def main() -> None:
    from app.core.db import SessionLocal, engine

    db = SessionLocal()
    try:
        print("补列…")
        migrate_columns(db)
        print("导入教师端数据…")
        seed_teacher_data(db)
        print("\n完成：")
        for label, model in (
            ("小组", ForumGroup),
            ("加入申请", ForumJoinRequest),
            ("通知", TeacherNotice),
            ("提问", TeacherQuestion),
            ("确认记录", ResourceCaseAuthorization),
        ):
            print(f"  {label}: {db.execute(text(f'SELECT COUNT(*) FROM {model.__tablename__}')).scalar_one()}")
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    main()
