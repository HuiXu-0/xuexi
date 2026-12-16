"""权限码与角色授权 —— **单一事实来源**。

## 为什么单独一个文件

早前项目里有**两套**权限码：

| 来源 | 权限码 |
|---|---|
| `scripts/migrate_seed.py` | `content:review`、`account:manage`、`group:create`…（12 个） |
| `tests/conftest.py` | `moderation.review`、`user.manage`、`audit.read`…（7 个） |

两套码**分叉**，而且权限判定**一个调用点都没有** ——
所以「权限码体系」一直是装饰品，谁也没发现它其实有两套，
更没人发现测试里跑的判定和开发库跑的判定根本不是一回事。

把权限判定真正接上之后（`require_permission`），两套码立刻打架：
测试库里没有 `group:create` → 建小组全部 403 → 34 条断言同时挂掉。

现在只有这一份。种子脚本、测试 fixture 都从这里取，
不可能再分叉。

## 两套东西的区别（别混）

- **权限码**（本文件）—— 「能不能做这类事」：建小组、审内容、管账号
- **能力位 + scope_grant**（`user_capabilities` / `scope_grants`）——
  「能对哪些具体对象做」：能管哪几个小组、哪个学科的内容

权限码是必要条件，scope 是范围限制。两道都要过。
"""

from __future__ import annotations

# ── 角色 ──
# (id, code, 名称, 说明)
ROLES: tuple[tuple[str, str, str, str], ...] = (
    (
        "role_student",
        "student",
        "学生",
        "基础角色：搜索、学习、分享、讨论、参与小组、提交反馈",
    ),
    (
        "role_teacher",
        "teacher",
        "教师",
        "基础角色：创建教师小组、推荐资源、按授权处理审核",
    ),
    (
        "role_admin",
        "admin",
        "平台管理员",
        "平台运营与管理，含全部模块权限",
    ),
)

# ── 权限码 ──
# (id, code, scope, 说明)
PERMISSIONS: tuple[tuple[str, str, str | None, str], ...] = (
    ("perm_resource_read", "resource:read", None, "查看资源"),
    ("perm_resource_write", "resource:write", None, "创建与编辑资源"),
    ("perm_resource_publish", "resource:publish", None, "发布内容"),
    ("perm_group_create", "group:create", None, "创建学习小组"),
    ("perm_group_manage", "group:manage", None, "管理学习小组"),
    ("perm_recommend", "case:recommend", None, "推荐优秀案例"),
    ("perm_content_admin", "content:admin", None, "校级内容管理"),
    ("perm_review", "content:review", None, "内容审核职责"),
    ("perm_account_manage", "account:manage", None, "管理账号"),
    ("perm_rule_manage", "rule:manage", None, "管理审核规则"),
    ("perm_audit_view", "audit:view", None, "查看操作审计"),
    ("perm_feedback_manage", "feedback:manage", None, "处理反馈建议"),
)

# ── 角色 → 权限 ──
# 用 permission 的 id（外键指向 permissions.id）
ROLE_PERMISSIONS: dict[str, list[str]] = {
    "role_student": [
        "perm_resource_read",
        "perm_resource_write",
        "perm_resource_publish",
        "perm_group_create",
    ],
    "role_teacher": [
        "perm_resource_read",
        "perm_resource_write",
        "perm_resource_publish",
        "perm_group_create",
        "perm_group_manage",
        "perm_recommend",
    ],
    "role_admin": [p[0] for p in PERMISSIONS],
}

# 权限 code → id 的反查（要按 code 取 id 时用）
PERMISSION_ID_BY_CODE: dict[str, str] = {p[1]: p[0] for p in PERMISSIONS}

# 全部权限 code（断言用：某个码必须存在于体系里）
ALL_PERMISSION_CODES: frozenset[str] = frozenset(p[1] for p in PERMISSIONS)
