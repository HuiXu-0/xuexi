"""FastAPI 应用入口。

对应设计书 §11 的模块化单体结构 —— 一个进程内跑完，
但按领域分层，Agent 只能通过领域服务访问数据。
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    account_ops,
    admin,
    admin_views,
    auth,
    forum,
    forum_actions,
    case_authorizations,
    config_api,
    feedback,
    learning,
    llm_providers,
    moderation,
    notifications,
    reading_history,
    resources,
    reports,
    teacher_views,
    search,
    uploads,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import setup_logging
from app.core.rate_limit import limiter

settings = get_settings()
setup_logging(fmt=settings.log_format)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用启动/关闭。"""
    logger.info("后端启动 · env=%s", settings.app_env)

    # 补齐新增列。
    #
    # schema.sql 的 `CREATE TABLE IF NOT EXISTS` 不会给**已存在的表**补列，
    # 所以开发库比 schema.sql 少列时会报 Unknown column（M7 的建小组 500
    # 就是这么来的）。这里在启动时兜一次底。
    #
    # 补列失败不阻断启动 —— 数据库连不上时后端应该起来、报清楚的错，
    # 而不是整个进程起不来。
    try:
        from app.core.db import SessionLocal, ensure_columns

        db = SessionLocal()
        try:
            added = ensure_columns(db)
            if added:
                logger.info("已补齐列：%s", "、".join(added))
            from app.services.prompt_service import ensure_default_prompts

            ensure_default_prompts(db)
            from app.services.note_version_service import backfill_published_pointers

            backfilled = backfill_published_pointers(db)
            if backfilled:
                logger.info("已为 %s 篇已发布笔记建立版本指向", backfilled)
            # 旧竞赛数据迁移：原先「往届参考」只写在日期可信度里，
            # 补齐独立的往届属性与报名阶段（幂等；已有明确值的行不覆盖）。
            from sqlalchemy import text as _sql_text

            db.execute(
                _sql_text(
                    "UPDATE resource_competitions SET edition_status = 'past', "
                    "registration_stage = 'ended' "
                    "WHERE date_certainty = 'estimated_from_previous_year' "
                    "AND edition_status = 'unknown'"
                )
            )
            db.commit()
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("补列未执行（不阻断启动）：%s", exc)

    yield
    logger.info("后端关闭")


app = FastAPI(
    title="校园学习资源共享与知识协作平台 · 后端",
    description=(
        "对应《校园学习资源共享平台_三大Agent可执行设计与领域本体_V1.0》。\n\n"
        "三个 Agent 通过共享领域服务访问数据，不互相调用；"
        "所有权限判定在服务端完成。"
    ),
    version="0.1.0",
    lifespan=lifespan,
)

# ── 限流（M18 生产保障）──
# 必须在 CORSMiddleware 之前注册 —— Starlette 后注册的中间件在外层，
# CORS 放最外层，429 响应才会带上跨域头，浏览器才能读到错误信息。
_AUTH_RATE_PREFIXES = (
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/password-reset",
)


def _client_ip(request: Request) -> str:
    """限流用的客户端标识。

    直连部署时取 TCP 对端地址（不可伪造）。放在可信反向代理后面时由
    部署环境显式开启 TRUST_PROXY_HEADERS，改读代理写入的 X-Real-IP ——
    否则所有人都算成代理容器的那一个 IP，额度会被全站共用。
    ⚠️ 后端直接暴露公网时必须保持关闭，否则 X-Real-IP 可被伪造绕过限流。
    """
    if settings.trust_proxy_headers:
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if not settings.rate_limit_enabled or not path.startswith("/api/"):
        return await call_next(request)

    is_auth = path.startswith(_AUTH_RATE_PREFIXES)
    limit = settings.rate_limit_auth_per_minute if is_auth else settings.rate_limit_per_minute
    if limit <= 0:
        return await call_next(request)

    bucket = "auth" if is_auth else "api"
    allowed, retry_after = limiter.hit(f"{_client_ip(request)}|{bucket}", limit, 60.0)
    if not allowed:
        trace_id = uuid.uuid4().hex[:16]
        logger.warning(
            "[%s] 触发限流 %s %s（%s 桶，每分钟 %d 次）",
            trace_id,
            request.method,
            path,
            bucket,
            limit,
        )
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            content={
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "请求过于频繁，请稍后再试。",
                    "retryable": True,
                    "trace_id": trace_id,
                    "details": {"retry_after_seconds": retry_after},
                }
            },
        )
    return await call_next(request)


# ── 请求日志（M18 生产保障）──
@app.middleware("http")
async def request_log_middleware(request: Request, call_next):
    request_id = (request.headers.get("x-request-id") or uuid.uuid4().hex[:16])[:32]
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    response.headers["X-Request-Id"] = request_id

    # 健康检查太频繁，不刷访问日志
    if request.url.path != "/api/health":
        logger.info(
            "%s %s %s %dms rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        if elapsed_ms >= settings.slow_request_ms:
            logger.warning(
                "慢请求 %s %s %dms（阈值 %dms）rid=%s",
                request.method,
                request.url.path,
                elapsed_ms,
                settings.slow_request_ms,
                request_id,
            )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # 放行「公网源 → 本机回环地址」的请求（Private Network Access）。
    #
    # 站点部署在 GitHub Pages（https://huixu-0.github.io），后端跑在**本机**
    # http://127.0.0.1:8000。Chrome 的 PNA 保护规定：公网源不能直接访问
    # 回环/内网地址，除非服务端在预检响应里回
    # Access-Control-Allow-Private-Network: true。
    # 不开这个，浏览器直接拦并报「Permission was denied for this request
    # to access the `loopback` address space」。
    #
    # ⚠️ 风险：开了之后，**任何在 cors_origin_list 白名单里的公网源都能访问
    # 你本机的 8000 端口**。所以白名单里不要放不可信的域名。
    # 只需要本地开发（http://localhost:5173）时，把白名单里的公网域名去掉即可。
    allow_private_network=settings.allow_private_network,
)

# ── 路由 ──
app.include_router(auth.router)
app.include_router(config_api.router)
app.include_router(resources.router)
app.include_router(reports.router)
app.include_router(forum.router)
app.include_router(forum_actions.router)
app.include_router(case_authorizations.router)
app.include_router(feedback.router)
app.include_router(notifications.router)
app.include_router(reading_history.router)
app.include_router(account_ops.router)
app.include_router(account_ops.admin_router)
app.include_router(search.router)
app.include_router(teacher_views.router)
app.include_router(moderation.router)
app.include_router(learning.router)
app.include_router(learning.agent_router)
app.include_router(admin.router)
app.include_router(admin_views.router)
app.include_router(llm_providers.router)
app.include_router(uploads.router)


# ── 统一错误处理（设计书 §3.4）──
@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    logger.warning(
        "[%s] %s %s -> %s: %s",
        exc.trace_id,
        request.method,
        request.url.path,
        exc.code,
        exc.message,
    )
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    trace_id = uuid.uuid4().hex[:16]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_FAILED",
                "message": "请求数据不符合要求。",
                "retryable": False,
                "trace_id": trace_id,
                "details": exc.errors(),
            }
        },
    )


@app.exception_handler(Exception)
async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    trace_id = uuid.uuid4().hex[:16]
    logger.exception("[%s] 未处理异常 %s %s", trace_id, request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "服务内部错误。",
                "retryable": True,
                "trace_id": trace_id,
            }
        },
    )


@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查。同时报告 LLM 与向量检索是否已配置 ——
    没配置时相关接口会走安全降级（设计书 §9.4）。

    **模型服务是否可用要从数据库判断** —— 它现在是管理员在界面上可切换的
    （llm_providers 表），不再是环境变量说了算。
    """
    llm_state: dict[str, object] = {"available": False, "provider": None, "model": None}
    try:
        from app.core.db import SessionLocal
        from app.services.llm_service import get_active_provider

        db = SessionLocal()
        try:
            provider = get_active_provider(db)
            if provider is not None:
                llm_state = {
                    "available": bool(provider.api_key_enc and provider.default_model),
                    "provider": provider.code,
                    "model": provider.default_model,
                }
        finally:
            db.close()
    except Exception:
        pass

    return {
        "status": "ok",
        "env": settings.app_env,
        "llm_enabled": bool(llm_state["available"]),
        "llm_provider": llm_state["provider"],
        "llm_model": llm_state["model"],
        "vector_search_enabled": settings.embedding_enabled,
    }


@app.get("/api/health/ready")
def health_ready() -> JSONResponse:
    """就绪探针（M18 生产保障）：数据库连得上才返回 200。

    `/api/health` 是**存活探针**（进程活着就 200，用于判断要不要重启）；
    这个是**就绪探针**（数据库连不上返回 503，用于负载均衡是否放流量、
    以及监控告警）。两者分开是因为「进程活着」不等于「能提供服务」——
    数据库挂了时进程还在，但所有业务接口都会 500。
    """
    from sqlalchemy import text

    try:
        from app.core.db import SessionLocal

        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("就绪检查失败：%s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "db": "error",
                "detail": str(exc)[:200],
            },
        )
    return JSONResponse(
        status_code=200,
        content={"status": "ready", "db": "ok", "env": settings.app_env},
    )
