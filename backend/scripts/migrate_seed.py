"""数据迁移：把前端 src/data/*.js 的静态演示数据导入 MySQL。

对应设计书 §16.1 的「前后端职责边界」——
后端落地后，前端的数据层要从 `import { notes } from '../data/pages.js'`
改成 API 调用。

这个脚本**可重复执行**（幂等）：先清空目标表再写入，
避免重复导入产生脏数据。

用法：
    cd backend
    python -m scripts.migrate_seed
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))


class _Mod:
    """把 dict 包成支持属性访问的对象。

    原来直接用 importlib 加载前端 .js 模块，拿到的是 module 对象（能点属性）。
    换成 JSON 之后是普通 dict，这里包一层保持调用点不变。
    """

    def __init__(self, data: dict):
        self.__dict__.update(data)


_FRONTEND_JSON = BACKEND_ROOT / "scripts" / "_frontend_data.json"
_FRONTEND_CACHE: dict | None = None


def _frontend_data() -> dict:
    """取前端静态数据。

    **为什么不让 Python 直接加载 .js**：
    前端数据是 ES 模块，而 Python 没有 JS 加载器 ——
    `importlib.util.spec_from_file_location()` 对 .js 返回 None
    （spec.loader 为 None），一执行就 AttributeError。

    所以改成：先让 Node 导出成 JSON（scripts/dump_frontend_data.mjs），
    Python 再读 JSON。Node 原生支持 ESM，package.json 里已有 "type": "module"。
    """
    global _FRONTEND_CACHE
    if _FRONTEND_CACHE is not None:
        return _FRONTEND_CACHE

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

    _FRONTEND_CACHE = json.loads(_FRONTEND_JSON.read_text(encoding="utf-8"))
    return _FRONTEND_CACHE

from sqlalchemy import delete, select  # noqa: E402

from app.core.db import SessionLocal, engine  # noqa: E402
from app.models import *  # noqa: E402,F403
from app.models.learning import (  # noqa: E402
    KnowledgeConcept,
    KnowledgeDomain,
    KnowledgeRelation,
    ResourceConcept,
    Skill,
    SkillConceptRelation,
)
from app.models.agent_ops import AgentConfig  # noqa: E402
from app.models.resources import (  # noqa: E402
    Category,
    ForumGroup,
    ForumPost,
        ForumGroupMember,
    Resource,
    ResourceCompetition,
    ResourceExternal,
    ResourceOfficialNotice,
    ResourceProjectCase,
    ResourceNote,
    ResourceTag,
    Tag,
)
from app.models.users import (  # noqa: E402
    Permission,
    Role,
    RolePermission,
    ScopeGrant,
    User,
    UserCapability,
    UserRole,
)
from app.services.auth_service import hash_password  # noqa: E402

# ══════════════════════════════════════════════════════════════
# 基础角色与权限（设计书 §12 角色 + 能力位模型）
# ══════════════════════════════════════════════════════════════

# 权限码与角色授权统一从 app.core.permissions 取 ——
# 早前这里和 tests/conftest.py 各有一份，两套码分叉
# （种子是 content:review/account:manage，fixture 是 moderation.review/user.manage），
# 而权限判定从没被调用过，所以谁也没发现。
from app.core.permissions import PERMISSIONS, ROLE_PERMISSIONS, ROLES

# 一次运行内的资源去重集合：(resource_type, title)
def _edition_status(status: str | None, label: str | None = None) -> str:
    """往届属性与日期可信度分开：往届参考同时可以是官方已确认。"""
    text = f"{status or ''} {label or ''}"
    if status == "history" or "往届" in text:
        return "past"
    if status == "current" or "当届" in text or "本届" in text:
        return "current"
    return "unknown"


def _registration_stage(status: str | None, label: str | None = None) -> str:
    text = f"{status or ''} {label or ''}"
    if status == "history" or "往届" in text:
        return "ended"
    if "报名中" in text:
        return "open"
    if "未开始" in text:
        return "not_started"
    if "截止" in text or "结束" in text:
        return "closed"
    return "unknown"


def _date_certainty(status: str | None, label: str | None = None) -> str:
    """从演示数据的 status 推断日期确定性。

    两路数据的 status 写法不同：
      - pages.competitionTimeline 用英文 slug（verify / history），中文在 statusLabel
      - content.homeCompetitions 直接用中文（信息待核实 / 往届参考）

    演示数据里竞赛的日期写的是「日期待官方核实」—— 对应的确定性是
    user_submitted_unverified，**不能当官方日期用**（设计书 §0.3）。
    """
    text = f"{status or ""} {label or ""}"
    if status == "official":
        return "official_confirmed"
    if status == "history" or "往届" in text:
        return "estimated_from_previous_year"
    if status == "verify" or "待核实" in text or "待确认" in text:
        return "user_submitted_unverified"
    return "unknown"


def _team_from_metas(metas: list | None) -> str | None:
    """从展示用的 metas 里捞出团队信息。

    演示数据的 metas 形如 [["i-users", "团队：需由作者确认"]]，
    不是结构化字段，只能取第一条含「团队」的那条。
    """
    for item in metas or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            text = str(item[1])
            if "团队" in text:
                return text
    return None


_SEEN_RESOURCE_KEYS: set[tuple[str, str]] = set()

# Agent 平台配置种子（与前端 data/admin.js 的 agentConfigSeeds 对齐）
AGENT_CONFIG_SEEDS = [
    (
        "search",
        "全站检索与推荐",
        0.62,
        "置信度低于阈值时回退到关键词检索，不做二次生成。",
    ),
    (
        "moderation",
        "内容审核（笔记 / 帖子 / 外部资源 / 案例 / 竞赛）",
        0.75,
        "阈值下调意味着更多内容转人工复核，上调意味着更多内容由 Agent 直接放行。",
    ),
    (
        "planner",
        "学习路径规划与任务拆分",
        0.6,
        "学习计划以草案生成，需用户确认后才生效。",
    ),
]


DEMO_USERS = [
    ("u_student", "学生演示账号", "student@campus.test", "student", "role_student"),
    ("u_teacher", "教师演示账号", "teacher@campus.test", "teacher", "role_teacher"),
    ("u_admin", "管理员演示账号", "admin@campus.test", "admin", "role_admin"),
]

DEMO_PASSWORD = "campus2026"


def seed_roles_and_users(db) -> None:
    for rid, code, name, desc in ROLES:
        if db.get(Role, rid) is None:
            db.add(Role(id=rid, code=code, name=name, description=desc))
    for pid, code, scope, desc in PERMISSIONS:
        if db.get(Permission, pid) is None:
            db.add(Permission(id=pid, code=code, scope=scope, description=desc))
    db.flush()

    for role_id, perm_ids in ROLE_PERMISSIONS.items():
        for pid in perm_ids:
            exists = db.execute(
                select(RolePermission).where(
                    RolePermission.role_id == role_id,
                    RolePermission.permission_id == pid,
                )
            ).scalar_one_or_none()
            if exists is None:
                db.add(RolePermission(role_id=role_id, permission_id=pid))

    for uid, name, email, _kind, role_id in DEMO_USERS:
        if db.get(User, uid) is None:
            db.add(
                User(
                    id=uid,
                    display_name=name,
                    email=email,
                    password_hash=hash_password(DEMO_PASSWORD),
                    status="active",
                    violations=0,
                    created_at=datetime.now(),
                    updated_at=datetime.now(),
                )
            )
            db.add(UserRole(user_id=uid, role_id=role_id, granted_at=datetime.now()))

    # ── 教师账号的审核职责 ──
    #
    # 不种这个能力位的话：教师端「审核任务队列」永远是空的，
    # 而且学生新建的内容永远是 draft —— 没有任何人能把它流转到 published。
    # 审核职责必须带 scope_grant（设计书 §12）：没有范围的审核职责
    # 等于全站审核，那不是授权而是管理员。
    sg = db.get(ScopeGrant, "sg_reviewer_default")
    if sg is None:
        sg = ScopeGrant(
            id="sg_reviewer_default",
            label="笔记/外部资源/案例/竞赛审核范围",
            resource_types="platform_note,external_resource,project_case,competition",
        )
        db.add(sg)
        db.flush()
    if db.get(UserCapability, "cap_seed_teacher_reviewer") is None:
        db.add(
            UserCapability(
                id="cap_seed_teacher_reviewer",
                user_id="u_teacher",
                code="reviewer",
                scope_grant_id=sg.id,
                granted_by="u_admin",
                granted_at=datetime.now(),
            )
        )
    db.commit()

    # ── Agent 平台配置 ──
    #
    # 三个 Agent 的阈值与启停是**平台配置**：管理员在管理端调了必须真的生效，
    # 不能刷新一下就回到前端写死的默认值。
    for key, scope, threshold, note in AGENT_CONFIG_SEEDS:
        if db.get(AgentConfig, key) is None:
            db.add(
                AgentConfig(
                    agent_key=key,
                    enabled=True,
                    threshold=threshold,
                    scope=scope,
                    note=note,
                    updated_at=datetime.now(),
                )
            )


def clear_content(db) -> None:
    """清空内容表（保留用户/角色/权限）。"""
    for model in (
        # 教师端这几张表也要清 —— 否则重跑种子时旧记录会留着，
        # 而 seed_teacher_data 是「存在则跳过」，数据改了也不会更新。
        ResourceCaseAuthorization,
        ForumJoinRequest,
        TeacherNotice,
        TeacherQuestion,
        LearningTaskResource,
        LearningTaskConcept,
        LearningTaskSkill,
        LearningTask,
        PlanStage,
        LearningPlan,
        CapabilityEvidence,
        LearningGoal,
        LearningProfile,
        ResourceConcept,
        SkillConceptRelation,
        KnowledgeRelation,
        Skill,
        KnowledgeConcept,
        KnowledgeDomain,
        ResourceTag,
        Tag,
        Category,
        ForumPost,
        ForumGroup,
        ResourceNote,
        ResourceCompetition,
        Resource,
        ResourceExternal,
        ResourceProjectCase,
        ResourceOfficialNotice,
    ):
        db.execute(delete(model))
    db.commit()


def seed_content(db) -> None:
    """导入前端静态数据。

    数据源是前端的 data/*.js —— 保持两边内容一致，
    迁移后前端就能改成调 API 而不用重录内容。
    """
    def load_js(name: str):
        """加载前端 ES 模块数据。

        实际是读 Node 导出的 JSON —— Python 不能执行 .js，详见
        `_frontend_data()` 的说明。
        """
        return _Mod(_frontend_data()[name])

    pages = load_js("pages")
    content = load_js("content")
    dict_mod = load_js("dict")

    teacher = load_js("teacher")

    # ── 标签 ──
    # dict.js 的 tagGroups 是对象数组 [{key,label,desc}]，不是 [key,label] 元组
    tag_ids: dict[tuple[str, str], str] = {}
    for group in dict_mod.tagGroups:
        group_key = group["key"]
        for name in dict_mod.tagOptions.get(group_key, []):
            tid = f"tag_{uuid.uuid4().hex[:8]}"
            db.add(
                Tag(id=tid, name=name, tag_group=group_key, status="active")
            )
            tag_ids[(group_key, name)] = tid
    db.flush()

    # ── 分类（与前端 src/models/data/categories.js、后端 DEFAULT_CATEGORY_CODES 同源）──
    cat_ids: dict[str, str] = {}
    for cid, name in [
        ("programming", "编程基础"),
        ("ai", "人工智能"),
        ("hardware", "硬件与嵌入式"),
        ("practice", "项目复盘"),
        ("math", "数学基础"),
        ("software", "软件项目"),
        ("competition", "竞赛资源"),
        ("other", "其他"),
    ]:
        db.add(Category(id=cid, name=name, kind="resource", status="active"))
        cat_ids[name] = cid
    db.flush()

    def add_resource(
        *,
        rid: str,
        rtype: str,
        title: str,
        summary: str,
        desc: str,
        tags: list[str],
        author_id: str | None,
        updated_at: str | None = None,
        quality: float = 0.5,
        recommended: bool = False,
        featured: bool = False,
        visibility: str = "campus",
        extra: dict | None = None,
    ) -> Resource:
        # 去重：同一类型下同标题只留一条。
        #
        # 早前 notes/resources/cases 走 pages.*，而 homeDiscover/homeCompetitions
        # 走 content.* —— 两路数据里有 5 组同标题内容，库里于是出现重复卡片。
        # 这里按 (类型, 标题) 去重，保留先出现的那条。
        dedup_key = (rtype, (title or "").strip())
        if dedup_key in _SEEN_RESOURCE_KEYS:
            return None
        _SEEN_RESOURCE_KEYS.add(dedup_key)
        existing = db.query(Resource.id).filter(
            Resource.resource_type == rtype, Resource.title == title
        ).first()
        if existing is not None:
            return None
        dt = _parse_date(updated_at)
        search_text = f"{title} {summary} {' '.join(tags)}"
        resource = Resource(
            id=rid,
            resource_type=rtype,
            title=title,
            summary=summary,
            author_id=author_id,
            created_by=author_id,
            status="published",
            visibility=visibility,
            license_code="allow_share_with_attribution",
            quality_score=quality,
            teacher_recommended=recommended,
            featured=featured,
            version=1,
            ft_search_text=search_text,
            published_at=dt,
            updated_at=dt or datetime.now(),
            created_at=dt or datetime.now(),
        )
        db.add(resource)

        # ── 扩展表：按类型建行 ──
        #
        # 早前种子只建 resources 主表，扩展表一行都没有 ——
        # 于是竞赛的「主办方 / 日期确定性」、案例的「授权状态」
        # 在库里根本不存在，卡片上永远不显示。
        extra = extra or {}
        if rtype == "platform_note":
            db.add(ResourceNote(resource_id=resource.id, body=desc))
        elif rtype == "external_resource":
            db.add(
                ResourceExternal(
                    resource_id=resource.id,
                    url=extra.get("url"),
                    source_platform=extra.get("source_platform"),
                    link_status="unknown",
                )
            )
        elif rtype == "competition":
            db.add(
                ResourceCompetition(
                    resource_id=resource.id,
                    organizer=extra.get("organizer"),
                    official_url=extra.get("official_url"),
                    registration_start=extra.get("registration_start"),
                    registration_end=extra.get("registration_end"),
                    date_certainty=extra.get("date_certainty", "unknown"),
                    edition_status=extra.get("edition_status", "unknown"),
                    registration_stage=extra.get("registration_stage", "unknown"),
                    categories=extra.get("categories"),
                )
            )
        elif rtype == "project_case":
            db.add(
                ResourceProjectCase(
                    resource_id=resource.id,
                    project_goal=extra.get("project_goal") or desc,
                    implementation_summary=extra.get("implementation_summary") or desc,
                    authorization_state=extra.get("authorization_state", "pending"),
                    team_members=extra.get("team_members"),
                )
            )
        elif rtype == "official_notice":
            db.add(
                ResourceOfficialNotice(
                    resource_id=resource.id,
                    publisher_org=extra.get("publisher_org"),
                    effective_at=dt,
                    expires_at=extra.get("expires_at"),
                    importance=extra.get("importance", "normal"),
                    pinned=extra.get("pinned", False),
                    body=desc,
                )
            )
        for tag_name in tags:
            key = ("tech", tag_name)
            if key in tag_ids:
                db.add(ResourceTag(resource_id=rid, tag_id=tag_ids[key]))
        return resource

    # ── 官方通知 ──
    for notice in teacher.officialNotices:
        add_resource(
            rid=notice["id"],
            rtype="official_notice",
            title=notice["title"],
            summary=notice["body"],
            desc=notice["body"],
            tags=[],
            author_id="u_admin",
            updated_at=notice.get("publishedAt"),
            quality=0.95,
            featured=True,
            extra={
                "publisher_org": "教务处",
                "importance": "normal",
                "pinned": True,
            },
        )

    # ── 学习笔记 ──
    for note in pages.notes:
        add_resource(
            rid=f"note_{note['id']}",
            rtype="platform_note",
            title=note["title"],
            summary=note["desc"],
            desc=note["desc"],
            tags=note.get("tags", []),
            author_id="u_student",
            updated_at="2026-10-30",
            quality=0.65,
        )

    # ── 外部资源 ──
    for res in pages.resources:
        add_resource(
            rid=f"res_{res['id']}",
            rtype="external_resource",
            title=res["title"],
            summary=res["desc"],
            desc=res["desc"],
            tags=res.get("tags", []),
            author_id="u_teacher",
            updated_at="2026-10-25",
            quality=0.75,
        )

    # ── 优秀案例 ──
    for case in pages.cases:
        add_resource(
            rid=f"case_{case['id']}",
            rtype="project_case",
            title=case["title"],
            summary=case["desc"],
            desc=case["desc"],
            tags=case.get("tags", []),
            author_id="u_student",
            updated_at="2026-11-03",
            quality=0.7,
            extra={
                "project_goal": case.get("desc"),
                "implementation_summary": case.get("desc"),
                # 演示数据里案例的团队与授权都还没确认（§5.6）
                "authorization_state": "pending",
                "team_members": _team_from_metas(case.get("metas")),
            },
        )

    # ── 竞赛 ──
    for comp in pages.competitionTimeline:
        add_resource(
            rid=f"comp_{comp['id']}",
            rtype="competition",
            title=comp["title"],
            summary=comp["desc"],
            desc=comp["desc"],
            tags=comp.get("category", "") and [comp["category"]] or [],
            author_id="u_admin",
            updated_at="2026-10-18",
            quality=0.9,
            extra={
                "organizer": comp.get("sourceNote"),
                "date_certainty": _date_certainty(comp.get("status"), comp.get("statusLabel")),
                "edition_status": _edition_status(comp.get("status"), comp.get("statusLabel")),
                "registration_stage": _registration_stage(comp.get("status"), comp.get("statusLabel")),
                "categories": comp.get("category"),
            },
        )

    # ── 首页竞赛与发现（内容模块）──
    for comp in content.homeCompetitions:
        add_resource(
            rid=f"hcomp_{uuid.uuid4().hex[:8]}",
            rtype="competition",
            title=comp["title"],
            summary=comp["desc"],
            desc=comp["desc"],
            tags=comp.get("category", "") and [comp["category"]] or [],
            author_id="u_admin",
            updated_at="2026-10-20",
            quality=0.85,
            extra={
                # 演示数据里没有主办方字段 —— 留空，别拿 sourceNote 冒充
                "date_certainty": _date_certainty(comp.get("status"), comp.get("statusLabel")),
                "edition_status": _edition_status(comp.get("status"), comp.get("statusLabel")),
                "registration_stage": _registration_stage(comp.get("status"), comp.get("statusLabel")),
                "categories": comp.get("category"),
            },
        )
    for disc in content.homeDiscover:
        rtype = {
            "case": "project_case",
            "resource": "external_resource",
            "note": "platform_note",
        }.get(disc.get("type"), "platform_note")
        add_resource(
            rid=f"disc_{uuid.uuid4().hex[:8]}",
            rtype=rtype,
            title=disc["title"],
            summary=disc["desc"],
            desc=disc["desc"],
            tags=disc.get("tags", []),
            author_id="u_student",
            updated_at="2026-11-02",
            quality=0.7,
            extra=(
                {
                    "project_goal": disc.get("desc"),
                    "authorization_state": "pending",
                }
                if rtype == "project_case"
                else {}
            ),
        )

    db.flush()

    # ── 小组 ──
    for group in pages.forumGroups:
        gid = f"fg_{group['id']}"
        db.add(
            ForumGroup(
                id=gid,
                name=group["title"],
                description=group.get("desc", ""),
                creator_id="u_teacher",
                join_policy="approve",
                visibility="campus",
                status="active",
                channels=json.dumps(
                    [
                        {"key": "notice", "label": "公告/通知", "enabled": True, "count": 2},
                        {"key": "discussion", "label": "讨论", "enabled": True, "count": 5},
                        {"key": "question", "label": "问题求助", "enabled": True, "count": 3},
                        {"key": "resource", "label": "资源分享", "enabled": True, "count": 4},
                        {"key": "task", "label": "活动/任务", "enabled": False, "count": 0},
                        {"key": "feedback", "label": "反馈建议", "enabled": False, "count": 0},
                    ],
                    ensure_ascii=False,
                ),
                rules=json.dumps(
                    ["提问时贴出复现步骤", "资源分享需注明来源", "禁止发布与主题无关的推广"],
                    ensure_ascii=False,
                ),
                # 与 forum_group_members 里的真实成员数保持一致（见下方成员写入）
                member_count=2,
                created_at=datetime.now(),
            )
        )
        # 成员关系：创建者是 owner，再加一个学生成员。
        # 成员数与上面的 member_count 保持一致（2 人）。
        db.add(
            ForumGroupMember(
                id=f"{gid}:u_teacher",
                group_id=gid,
                user_id="u_teacher",
                role="owner",
                joined_at=datetime.now(),
            )
        )
        db.add(
            ForumGroupMember(
                id=f"{gid}:u_student",
                group_id=gid,
                user_id="u_student",
                role="member",
                joined_at=datetime.now(),
            )
        )

    # ── 帖子 ──
    for post in pages.forumPostsSeed:
        db.add(
            ForumPost(
                id=f"fp_{post['id']}",
                group_id=None,
                author_id="u_student",
                title=post["title"],
                body=post.get("desc", ""),
                kind=post.get("kind"),
                status="published",
                created_at=datetime.now() - timedelta(days=7),
            )
        )

    db.flush()


    # ── 审核规则（确定性 + 语义）──
    rules = [
        ("mr_required", "必填字段缺失", "deterministic", "全部提交字段", "high", "标题与正文不得为空"),
        ("mr_length", "内容长度超限", "deterministic", "全部提交字段", "medium", "limit = 20000"),
        ("mr_badlink", "恶意链接域名", "deterministic", "帖子 / 资源链接", "high", ""),
        ("mr_repeat", "高频重复提交", "deterministic", "全部提交字段", "medium", ""),
        (
            "mr_abuse",
            "辱骂与人身攻击",
            "semantic",
            "全部文字字段",
            "high",
            "判断是否针对具体用户；引用、教学讨论、批评不计入",
        ),
        (
            "mr_spam",
            "垃圾广告与刷屏",
            "semantic",
            "笔记 / 帖子 / 资源简介",
            "medium",
            "结合频率与内容特征判断明显无关推广",
        ),
        (
            "mr_malicious",
            "恶意链接与诈骗",
            "semantic",
            "帖子 / 资源链接",
            "high",
            "识别诱导下载、虚假中奖、仿冒官方",
        ),
        (
            "mr_privacy",
            "未授权公开敏感信息",
            "semantic",
            "头像名称 / 个人简介",
            "high",
            "识别手机号、身份证号、住址等",
        ),
        (
            "mr_infringe",
            "侵权与未经授权转载",
            "semantic",
            "优秀案例 / 附件",
            "high",
            "只标记疑点，不自动作法律定性",
        ),
        (
            "mr_policy",
            "违反平台社区规则",
            "semantic",
            "全部文字字段",
            "medium",
            "必须对应已发布规则，不得自行扩充禁止范围",
        ),
    ]
    for rid, name, rtype, scope, severity, body in rules:
        # 幂等：规则表不在 clear_content 的清理范围内，
        # 早前这里无条件 insert → 种子脚本**只能跑一次**，
        # 第二次就撞主键（Duplicate entry 'mr_required'）整个迁移失败。
        if db.get(ModerationRule, rid) is not None:
            continue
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
        db.add(
            ModerationRuleVersion(
                id=f"mrv_{rid}_1",
                rule_id=rid,
                version=1,
                body=body,
                change_reason="初始版本",
                created_by="u_admin",
                created_at=datetime.now(),
                is_current=True,
            )
        )

    db.flush()

    # ── 知识本体（最小可用集：够跑通规划流程）──
    domain = KnowledgeDomain(id="kd_embedded", name="嵌入式系统")
    db.add(domain)

    concepts = [
        ("kc_c", "C 语言基础", "kd_embedded", "beginner"),
        ("kc_espt", "ESP32 入门", "kd_embedded", "beginner"),
        ("kc_sensor", "传感器与采样", "kd_embedded", "intermediate"),
        ("kc_control", "闭环控制基础", "kd_embedded", "intermediate"),
        ("kc_project", "小车项目实践", "kd_embedded", "advanced"),
    ]
    for cid, name, did, diff in concepts:
        db.add(
            KnowledgeConcept(
                id=cid,
                canonical_name=name,
                description=f"{name}相关知识",
                domain_id=did,
                difficulty=diff,
                status="active",
            )
        )
    db.flush()

    # 先修关系（构成 DAG：c → espt → sensor → control → project）
    prereq = [
        ("kc_c", "kc_espt"),
        ("kc_espt", "kc_sensor"),
        ("kc_sensor", "kc_control"),
        ("kc_control", "kc_project"),
    ]
    for src, tgt in prereq:
        db.add(
            KnowledgeRelation(
                id=f"kr_{src}_{tgt}",
                source_id=src,
                relation_type="prerequisite_of",
                target_id=tgt,
                confidence_label="reviewed",
                source_type="teacher",
                version=1,
                created_at=datetime.now(),
            )
        )

    skills = [
        ("sk_c", "C 语言编程", "kc_c"),
        ("sk_embedded", "嵌入式开发", "kc_espt"),
        ("sk_sensor", "传感器应用", "kc_sensor"),
        ("sk_project", "完整项目交付", "kc_project"),
    ]
    for sid, sname, cid in skills:
        db.add(Skill(id=sid, name=sname, description=f"{sname}能力"))
        db.add(
            SkillConceptRelation(
                id=f"scr_{sid}",
                skill_id=sid,
                concept_id=cid,
                confidence_label="reviewed",
                source_type="teacher",
            )
        )

    # 资源 ↔ 知识点
    concept_resource_map = {
        "kc_c": [f"note_{n['id']}" for n in pages.notes[:2]],
        "kc_espt": [f"res_{r['id']}" for r in pages.resources[:2]],
        "kc_sensor": [f"res_{r['id']}" for r in pages.resources[2:]],
        "kc_project": [f"case_{c['id']}" for c in pages.cases],
    }
    for cid, rids in concept_resource_map.items():
        for rid in rids:
            if db.get(Resource, rid) is not None:
                db.add(
                    ResourceConcept(
                        id=f"rc_{uuid.uuid4().hex[:8]}",
                        resource_id=rid,
                        concept_id=cid,
                        relation_type="about",
                        confidence_label="reviewed",
                        source_type="teacher",
                    )
                )

    db.commit()


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y/%m/%d"):
        try:
            return datetime.strptime(str(value), fmt)
        except ValueError:
            continue
    return None


def main() -> None:
    from app.core.config import get_settings
    if not get_settings().local_mode:
        raise RuntimeError("预发布和生产环境禁止导入演示数据。")
    print("开始迁移…")
    db = SessionLocal()
    try:
        print("  1/4 角色与权限…")
        seed_roles_and_users(db)
        print("  2/4 清空内容表…")
        clear_content(db)
        print("  3/4 导入内容数据…")
        seed_content(db)
        print("  4/4 导入教师端数据…")
        # 教师端的小组 / 通知 / 提问 / 加入申请此前只在前端的静态文件里，
        # 教师端五个页面读的是写死的示例数据。放在独立模块里
        # （scripts/seed_teacher_data.py），单独可读、可改、可跑。
        #
        # scripts 目录没有 __init__.py，所以按文件路径加载，
        # 不走 `from scripts.xxx import`。
        import importlib.util

        _spec = importlib.util.spec_from_file_location(
            "seed_teacher_data", BACKEND_ROOT / "scripts" / "seed_teacher_data.py"
        )
        _mod = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        _mod.migrate_columns(db)
        _mod.seed_teacher_data(db)

        counts = {
            "资源": db.execute(select(Resource.id)).scalars().all(),
            "小组": db.execute(select(ForumGroup.id)).scalars().all(),
            "帖子": db.execute(select(ForumPost.id)).scalars().all(),
            "标签": db.execute(select(Tag.id)).scalars().all(),
            "知识点": db.execute(select(KnowledgeConcept.id)).scalars().all(),
            "规则": db.execute(select(ModerationRule.id)).scalars().all(),
            "用户": db.execute(select(User.id)).scalars().all(),
        }
        print("\n导入完成：")
        for name, ids in counts.items():
            print(f"  {name}: {len(ids)}")
        print(f"\n演示账号密码：{DEMO_PASSWORD}")
        print("  学生演示账号 / teacher@campus.test / admin@campus.test")
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    main()
