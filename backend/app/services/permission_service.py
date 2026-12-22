"""权限服务。

**这是整个后端的安全边界**（设计书 §9.1）。

原则：
1. 权限判断必须由后端完成，不能依赖模型的自然语言判断；
2. 前端传来的 role / is_admin 不可信 —— 用户上下文由服务端解析；
3. 私有资源不能通过 API、搜索、摘要或关联关系泄露
   —— 检索阶段过滤 + 返回前二次校验（设计书 §4.5 第三步）；
4. 能力位（reviewer / content_admin / group_owner）与其 scope_grant 绑定，
   没有范围的授权等于没有授权。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import PermissionDenied
from app.models.resources import Resource
from app.models.users import User, UserCapability


@dataclass
class UserContext:
    """服务端解析出的用户上下文。

    **前端永远不能自己声明这些字段**（设计书 §9.1）。
    """

    user_id: str | None
    display_name: str = "访客"
    role_codes: list[str] = field(default_factory=list)
    permission_codes: set[str] = field(default_factory=set)
    capabilities: dict[str, dict[str, Any]] = field(default_factory=dict)
    is_authenticated: bool = False

    @property
    def is_admin(self) -> bool:
        return "admin" in self.role_codes

    @property
    def is_teacher(self) -> bool:
        return "teacher" in self.role_codes or self.is_admin

    @property
    def is_student(self) -> bool:
        return "student" in self.role_codes

    def has_capability(self, code: str) -> bool:
        return code in self.capabilities

    def capability_scope(self, code: str) -> dict[str, Any]:
        return self.capabilities.get(code, {})

    def has_permission(self, code: str) -> bool:
        """有没有某个可执行权限（设计书 §3.3 权限矩阵的原子化）。

        权限码挂在**角色**上（`roles → role_permissions → permissions.code`），
        与能力位是两套东西：

        - **权限码** —— 「能不能做这类事」（能不能建小组、能不能审内容）
        - **能力位 + scope** —— 「能对哪些具体对象做」（能管哪几个小组）

        早前 `permission_codes` 集合里装的是 `permission_id`，
        而这里比的是 code —— 两边永远不匹配，这套码等于没有。
        """
        return code in self.permission_codes


def load_user_context(db: Session, user_id: str | None) -> UserContext:
    """从数据库加载用户上下文。

    访客（user_id 为 None）返回未认证上下文 —— 只有 public 可见范围的内容可访问。
    """
    if not user_id:
        return UserContext(user_id=None)

    user = db.get(User, user_id)
    if user is None or user.status != "active" or not get_settings().campus_access(user.id, user.email):
        return UserContext(user_id=None)

    role_codes = [ur.role.code for ur in user.roles]
    permission_codes: set[str] = set()
    for ur in user.roles:
        for rp in ur.role.permissions:
            # 存 **code**，不是 permission_id —— 校验时比的就是 code。
            permission = getattr(rp, "permission", None)
            if permission is not None:
                permission_codes.add(permission.code)

    capabilities: dict[str, dict[str, Any]] = {}
    for cap in user.capabilities:
        if cap.revoked_at is not None:
            continue
        scope: dict[str, Any] = {}
        if cap.scope_grant is not None:
            scope = {
                "label": cap.scope_grant.label,
                "resource_types": [
                    t for t in cap.scope_grant.resource_types.split(",") if t
                ],
                "subject_ids": [t for t in cap.scope_grant.subject_ids.split(",") if t],
                "group_ids": [t for t in cap.scope_grant.group_ids.split(",") if t],
            }
        capabilities[cap.code] = scope

    return UserContext(
        user_id=user.id,
        display_name=user.display_name,
        role_codes=role_codes,
        permission_codes=permission_codes,
        capabilities=capabilities,
        is_authenticated=True,
    )


# ══════════════════════════════════════════════════════════════
# 可见性判定
# ══════════════════════════════════════════════════════════════

# 对普通读者可见的内容状态（设计书 §2.5 content_states）。
#
# 语义取自 src/data/dict.js 的 contentStates：
#   draft    仅自己可见，尚未提交
#   published 已公开发布，可被有权用户检索到
#   archived 保留可查但不参与推荐
# 其余（pending / review / returned / hidden / removed / deleted）都属于
# 「还没正式对外」或「已被下线」的状态。
PUBLIC_CONTENT_STATUSES = ("published",)

# 列表接口的 scope 取值
SCOPE_PUBLISHED = "published"  # 默认：已发布 + 可见范围过滤
SCOPE_MINE = "mine"            # 我自己提交的（任何状态）
SCOPE_ALL = "all"              # 管理员专用：任何状态


def can_view_resource(ctx: UserContext, resource: Resource) -> bool:
    """判断用户能否查看该资源。

    **先判内容状态，再判可见范围** —— 顺序不能反。

    早前的实现只看 visibility、从不看 status，结果是：
    未审核的草稿（draft）照样能被检索到、被别人按 ID 读到正文；
    被审核拒绝（removed）的内容也仍然可见 ——
    审核流水线等于没有生效（这是 2026-12-01 实测确认的缺陷）。

    对应设计书 §2.5 的 visibility 四态：
    - private   → 仅作者本人（及管理员在处理事项范围内）
    - campus    → 全体已登录校内用户
    - public    → 任何人（含访客）
    - members   → 指定小组/成员的成员（基于关系，需额外判断）
    """
    # ── 状态闸门 ──
    if resource.status not in PUBLIC_CONTENT_STATUSES:
        # 未发布 / 已下线：只有作者本人与管理员看得到
        if not ctx.is_authenticated:
            return False
        if ctx.is_admin:
            return True
        return resource.author_id == ctx.user_id

    # ── 可见范围 ──
    if resource.visibility == "public":
        return True

    if not ctx.is_authenticated:
        return False

    # 管理员在处理事项所需范围内可访问（设计书 §3.3 权限矩阵）
    if ctx.is_admin:
        return True

    if resource.visibility == "campus":
        return True

    if resource.visibility == "private":
        return resource.author_id == ctx.user_id

    if resource.visibility == "members":
        # 基于关系的可见性：作者 + 已加入该资源所属小组的成员。
        # 小组关系由调用方补充判定（见 resource_service 的成员检查）。
        return resource.author_id == ctx.user_id

    return False


def published_status_filter():
    """生成「只含有已发布内容」的 SQL 条件。

    与 `visible_resource_filter` 分开是有意的：
    **状态**决定「这条内容对外公开了没有」，
    **可见范围**决定「公开了的话谁能看到」——
    两个维度独立，必须分别过滤。

    早前检索只加可见范围、不加状态，于是未审核的草稿（draft）
    会被搜出来 —— 审核流水线等于没有生效。
    """
    return Resource.status.in_(PUBLIC_CONTENT_STATUSES)


def visible_resource_filter(ctx: UserContext):
    """生成 SQL 过滤条件，用于检索阶段「尽早过滤」（设计书 §4.5 第三步）。

    **必须在检索阶段过滤，不能只在前端隐藏** ——
    标题、摘要、数量和作者信息本身也可能泄露隐私。

    **返回约定**（两个调用方都按「单个 SQL 表达式或 None」使用）：
    - 访客 → 单个等值条件
    - 管理员 → **None**（不加限制）
    - 普通登录用户 → 一组条件的 OR 组合

    ⚠️ 早前这里返回的是 **list**，调用方直接 `.where(vis)` 会报
    `ArgumentError: SQL expression for WHERE/HAVING role expected, got [...]`。
    现在统一用 `or_(...)` 包成单个表达式。

    **注意**：这里只管「可见范围」，不管「内容状态」——
    状态由调用方用 `published_status_filter()` 单独加，
    因为两个维度是独立的（visibility=campus 的 published 内容对所有人可见；
    visibility=private 的 published 内容只有作者可见）。
    """
    if not ctx.is_authenticated:
        return Resource.visibility == "public"

    if ctx.is_admin:
        return None  # 管理员不加限制

    clauses = [Resource.visibility.in_(["public", "campus"])]
    # 作者本人可见自己的 private / members 内容
    clauses.append(
        (Resource.author_id == ctx.user_id) & (Resource.visibility.in_(["private", "members"]))
    )
    return or_(*clauses)


def assert_can_publish(db: Session, ctx: UserContext) -> None:
    """被限制发布的用户不能创建/提交内容。

    `users.restriction` 早前只有写入、**没有任何执行点** ——
    管理员点了「限制发布」返回「已限制」，但该用户照样能发布内容，
    限制等于一句空话。

    限制范围：restrict_publish（限制发布）。
    管理员若自我限制同样生效 —— 限制就是限制，解除要显式操作。
    """
    if not ctx.is_authenticated or not ctx.user_id:
        return
    user = db.get(User, ctx.user_id)
    if user is None:
        return
    if user.restriction:
        raise PermissionDenied(
            f"您的账号已被限制发布（{user.restriction}），暂时不能提交内容。"
        )


def require_permission(ctx: UserContext, code: str) -> None:
    if code not in ctx.permission_codes:
        raise PermissionDenied(f"当前用户缺少权限：{code}")


def require_capability(ctx: UserContext, code: str) -> dict[str, Any]:
    """要求用户拥有某能力位。"""
    if not ctx.has_capability(code):
        raise PermissionDenied(f"当前用户未被授予「{code}」能力。")
    return ctx.capability_scope(code)


def require_resource_type_in_scope(scope: dict[str, Any], resource_type: str) -> bool:
    """判断资源类型是否在授权范围内。

    scope 为空表示未限定范围 —— 但 reviewer 必须有范围（设计书 §12），
    没有范围的审核职责等于全站审核。调用方应先用 require_capability 校验。
    """
    types = scope.get("resource_types") or []
    if not types:
        return False
    return resource_type in types


def parse_json_field(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default if default is not None else []
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default if default is not None else []
