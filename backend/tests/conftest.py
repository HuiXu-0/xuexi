"""pytest 夹具：跑在 **MySQL** 上（不用 SQLite）。

为什么必须是 MySQL：
- 本项目的检索走 InnoDB FULLTEXT + **ngram 解析器**（中文必需），
  这是 SQLite 模拟不出来的；
- `scripts/schema.sql` 里的 ngram 索引只有 MySQL 支持；
- 目标库就是 MySQL，测试环境应该跟生产同构。

**前置**：MySQL 已安装并已建库（见 backend/README.md）。
未连通时整个测试套件自动 skip，不会误报失败。

    DATABASE_URL=mysql+pymysql://campus:campus_pwd@127.0.0.1:3306/campus_platform \
        python -m pytest tests/ -v
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

# 必须在导入 app 之前设置（config 用 lru_cache 缓存）
# 默认指向**独立的测试库**，避免测试的 drop/create 冲掉开发数据。
os.environ.setdefault(
    "DATABASE_URL",
    "mysql+pymysql://campus:campus_pwd@127.0.0.1:3306/campus_platform_test?charset=utf8mb4",
)
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("APP_ENV", "test")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.users import (  # noqa: E402
    Permission,
    Role,
    RolePermission,
    User,
    UserCapability,
    UserRole,
)
from app.services.auth_service import hash_password  # noqa: E402

TEST_DB_URL = os.environ["DATABASE_URL"]


def _mysql_available() -> tuple[bool, str]:
    """检查 MySQL 是否可连。返回 (可用, 原因)。"""
    try:
        eng = create_engine(
            TEST_DB_URL,
            future=True,
            pool_pre_ping=True,
            connect_args={"connect_timeout": 3},
        )
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        eng.dispose()
        return True, ""
    except SQLAlchemyError as exc:
        return False, str(exc).split("\n")[0][:160]


_MYSQL_OK, _MYSQL_ERR = _mysql_available()

_SKIP_REASON = (
    f"MySQL 不可用，跳过整个测试套件。\n"
    f"  连接串: {TEST_DB_URL}\n"
    f"  原因: {_MYSQL_ERR}\n"
    f"  请先安装 MySQL 并执行 scripts/schema.sql 建库（见 backend/README.md）。"
)


@pytest.fixture(scope="session")
def engine():
    # 放在 fixture 里 skip —— conftest 模块级的 pytestmark 对测试模块无效
    if not _MYSQL_OK:
        # CI 里必须**失败**，不能跳过。
        #
        # 全部跳过的套件退出码是 0 —— CI 会把它当成「测试通过」。
        # 那等于装了一条永远绿的流水线：后端代码全挂了，CI 也是绿的。
        if os.environ.get("CI"):
            pytest.exit(
                "CI 环境下 MySQL 不可用，测试无法进行：\n" f"  {_MYSQL_ERR}\n"
                f"  连接串: {TEST_DB_URL}",
                returncode=1,
            )
        pytest.skip(_SKIP_REASON, allow_module_level=True)

    eng = create_engine(
        TEST_DB_URL,
        future=True,
        pool_pre_ping=True,
        pool_recycle=3600,
        pool_size=5,
        max_overflow=10,
    )
    import app.models  # noqa: F401  —— 导入所有模型让 metadata 收齐表定义

    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine) -> Iterator:
    """每个测试一张干净表。

    做法：删表重建。种子数据带唯一约束（role.code / permission.code /
    user_capabilities），复用同一批数据会撞 IntegrityError。

    **重建时要关掉外键检查** —— 测试库是用完整的 `scripts/schema.sql` 建的，
    里面有些表（如 resource_embedding_chunks）在 ORM 的 metadata 里没有对应模型。
    它们带着指向 resources 的外键，于是 drop_all 删 resources 时被拦下来：
    「Cannot drop table 'resources' referenced by a foreign key constraint」。

    注意 FOREIGN_KEY_CHECKS 是**会话级**变量 —— 必须让关外键、删表、建表
    **走同一条连接**，否则关掉的设置作用不到 drop_all 自己开的那条连接上。
    """
    with engine.connect() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        Base.metadata.drop_all(conn)
        Base.metadata.create_all(conn)
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
        conn.commit()

    # ORM 建不出 ngram 全文索引（那是 MySQL 专有语法），
    # 手动补上，让检索测试走的是真实的中文全文检索路径而不是 LIKE 降级。
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE resources "
                "ADD FULLTEXT KEY ft_search_text (ft_search_text) WITH PARSER ngram"
            )
        )

    Session = sessionmaker(bind=engine, autoflush=False, future=True)
    session = Session()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def client(db) -> Iterator[TestClient]:
    def _override_get_db():
        yield db

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded(db) -> dict:
    """写入基础角色/权限与三个演示账号。"""
    roles = {}
    for code, name in [
        ("student", "学生"),
        ("teacher", "教师"),
        ("admin", "平台管理员"),
    ]:
        role = Role(id=f"role_{code}", code=code, name=name)
        db.add(role)
        roles[code] = role
    db.flush()

    perms = {}
    for code in [
        "resource.read",
        "resource.write",
        "moderation.review",
        "moderation.rule.manage",
        "user.manage",
        "audit.read",
        "config.manage",
    ]:
        p = Permission(id=f"perm_{code}", code=code)
        db.add(p)
        perms[code] = p
    db.flush()

    grants = {
        "student": ["resource.read", "resource.write"],
        "teacher": ["resource.read", "resource.write", "moderation.review"],
        "admin": list(perms.keys()),
    }
    for role_code, perm_codes in grants.items():
        for pc in perm_codes:
            # 外键指向 permissions.id，不是 permissions.code
            db.add(
                RolePermission(
                    role_id=roles[role_code].id, permission_id=perms[pc].id
                )
            )
    db.flush()

    pwd = hash_password("demo-pass-2026")
    accounts: dict[str, str] = {}
    for role_code in ("student", "teacher", "admin"):
        uid = f"u_{role_code}"
        u = User(
            id=uid,
            # display_name 直接用角色代号，方便测试用账号登录
            display_name=role_code,
            email=f"{role_code}@campus.test",
            password_hash=pwd,
            status="active",
        )
        db.add(u)
        db.flush()
        db.add(UserRole(user_id=uid, role_id=roles[role_code].id))
        accounts[role_code] = uid

    # 能力位：教师给 reviewer，管理员给 content_admin
    db.add(
        UserCapability(
            id="cap_t_reviewer", user_id=accounts["teacher"], code="reviewer"
        )
    )
    db.add(
        UserCapability(
            id="cap_a_content", user_id=accounts["admin"], code="content_admin"
        )
    )
    db.commit()

    return {"accounts": accounts, "password": "demo-pass-2026"}


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
