"""应用配置。

所有可调项都从环境变量读，敏感项（密钥、数据库口令）不写进代码。
配置集中在这里，避免散落在各模块里。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ 目录 —— 注意是三�� parent：
#   config.py → app/core/config.py → app/core → app → backend
# 早前写成 .parent.parent 得到的是 backend/app，
# 导致 .env 一直没被读到（SECRET_KEY / DATABASE_URL 全在用代码默认值）。
BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """后端配置。字段名对应环境变量名（大小写不敏感）。"""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── 应用 ──
    app_env: str = "development"
    # 仅配置线下核验后已开通的内部 ID；不能用用户自行填写的邮箱充当身份凭证。
    campus_user_ids: str = ""
    # 仅用于预览/演示部署：非本地环境显式开启后，允许种子账号（u_student / u_teacher /
    # u_admin 与 @campus.test 邮箱）登录。默认关闭；真实试点前必须关闭并配置
    # CAMPUS_USER_IDS，否则等于跳过了校园身份核验。
    allow_seed_accounts: bool = False
    # 开放邮箱自助注册（预览/演示部署用）：开启后非本地环境也允许注册新账号，
    # 新账号一律为 student；正式试点前必须关闭并改用受控开通名单。
    allow_self_registration: bool = False

    # ── 邮件发送（注册验证码）──
    # 默认对接 Cloudflare Email Service 的 SMTP 提交入口：
    #   host smtp.mx.cloudflare.net:465（SSL），username 固定 api_token，
    #   密码是带 Email Sending: Edit 权限的 Cloudflare API Token。
    smtp_host: str = "smtp.mx.cloudflare.net"
    smtp_port: int = 465
    smtp_username: str = "api_token"
    smtp_password: str = ""
    mail_from_email: str = ""
    mail_from_name: str = "校园学习平台"
    # 验证码：6 位数字、默认 10 分钟有效、60 秒内不能重发
    email_code_ttl_minutes: int = 10
    email_code_cooldown_seconds: int = 60
    email_code_max_attempts: int = 5
    email_code_email_hourly_limit: int = 5
    email_code_ip_hourly_limit: int = 15
    # Cloudflare Turnstile 人机验证（两把钥匙都配置后启用校验）
    turnstile_site_key: str = ""
    turnstile_secret_key: str = ""
    # 发送验证码入口固定使用的 action 名（与前端 render 时传的 action 一致）
    turnstile_action: str = "register_email_code"
    # 允许通过验证的前端域名（逗号分隔，如 campus.intellilearnhub.com）；留空则不校域名
    turnstile_hostnames: str = ""

    @property
    def email_delivery_configured(self) -> bool:
        return bool(self.smtp_password and self.mail_from_email)

    @property
    def turnstile_enabled(self) -> bool:
        return bool(self.turnstile_secret_key)

    @property
    def local_mode(self) -> bool:
        return self.app_env in {"development", "test"}

    def campus_access(self, user_id: str, email: str | None) -> bool:
        if self.local_mode or self.allow_self_registration:
            return True
        seed_id = user_id in {"u_student", "u_teacher", "u_admin"}
        seed_email = (email or "").lower().endswith("@campus.test")
        if self.allow_seed_accounts and (seed_id or seed_email):
            return True
        if seed_id or seed_email:
            return False
        return user_id in {value.strip() for value in self.campus_user_ids.split(",") if value.strip()}

    debug: bool = True

    # ── 数据库 ──
    database_url: str = (
        "mysql+pymysql://campus:campus_pwd@127.0.0.1:3306"
        "/campus_platform?charset=utf8mb4"
    )

    # ── 认证 ──
    secret_key: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 720

    # ── 跨域 ──
    # 早前只有 `http://localhost:5173` 一个来源，于是：
    #   - 用 `127.0.0.1:5173` 打开开发站点 → 浏览器直接拦掉（两者是不同的 origin）
    #   - **部署站点 `https://huixu-0.github.io` → 也被拦掉**
    # 后者意味着线上站点根本调不通本机后端 —— 登录、注册、搜索全部失效。
    # 部署环境不同就改 .env 的 CORS_ORIGINS。
    cors_origins: str = (
        "http://localhost:5173,"
        "http://127.0.0.1:5173,"
        "http://localhost:4173,"
        "http://127.0.0.1:4173,"
        "https://huixu-0.github.io"
    )
    # 放行公网源访问本机回环（Chrome Private Network Access）
    enable_private_network: bool = True

    # ── 检索 ──
    enable_vector_search: bool = False
    embedding_api_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    # ── LLM ──
    llm_api_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 30

    # ── 限流（M18 生产保障）──
    # 进程内滑动窗口，按客户端 IP 计数。登录/注册/找回密码更严格，
    # 防爆破与批量注册。测试环境在 conftest 里默认关闭。
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 300  # 普通 /api/* 接口：每 IP 每分钟
    rate_limit_auth_per_minute: int = 30  # 登录 / 注册 / 找回密码：每 IP 每分钟
    # 后端只在内网容器网络、由可信反向代理（nginx）转发时开启：
    # 限流按 X-Real-IP 识别真实客户端，而不是把所有人算成代理容器的那一个 IP。
    # 后端直接暴露公网时不要开 —— 那样客户端可以伪造 X-Real-IP 绕过限流。
    trust_proxy_headers: bool = False

    # ── 可观测（M18 生产保障）──
    log_format: str = "text"  # text | json —— 生产用 json 便于日志采集
    slow_request_ms: int = 1000  # 超过这个耗时的请求打 WARNING

    # ── 上传（封面图）──
    # 本地默认 backend/uploads；容器部署用 UPLOAD_DIR=/app/uploads 并挂数据卷。
    upload_dir: str = str(BACKEND_ROOT / "uploads")

    # ── 协议版本（R05）──
    # 注册时同意「内容规则与隐私说明」的记录版本。修改协议文本时把这里改成新值：
    # 老账号的同意记录保留旧版本，登录用户可重新确认（POST /api/auth/agreement）。
    agreement_version: str = "v1"

    # ── 分项功能开关（批次 5：每项可独立关闭，回退方法见 docs/feature-flags.md）──
    # 环境变量 FEATURE_* 置 false 即可退回对应功能，不影响登录、阅读与已保存内容。
    feature_long_form_editor: bool = True
    feature_reading_history: bool = True
    feature_planner_generation: bool = True
    feature_forum_discussion: bool = True
    feature_related_recommendations: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allow_private_network(self) -> bool:
        """是否放行「公网源 → 本机回环」的请求（Chrome PNA）。

        站点部署在 GitHub Pages（公网 https），后端跑在本机 127.0.0.1，
        浏览器默认拦这种请求。开启后**白名单里的公网源能访问本机 8000 端口**，
        所以白名单里不要放不可信域名。

        只做本地开发（localhost:5173，同为回环）时关掉也不影响。
        """
        return self.enable_private_network

    @property
    def llm_enabled(self) -> bool:
        """LLM 是否配置完整。未配置时相关接口走安全降级（设计书 §9.4）。"""
        return bool(self.llm_api_url and self.llm_api_key and self.llm_model)

    @property
    def embedding_enabled(self) -> bool:
        return bool(self.enable_vector_search and self.embedding_api_url and self.embedding_api_key)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()

    # 安全兜底：生产环境不允许用默认密钥。
    # 早前 .env 路径算错导致 SECRET_KEY 一直用默认值，这里补一道显式检查。
    if not settings.local_mode and settings.secret_key == "dev-only-change-me":
        raise RuntimeError(
            "生产环境必须配置 SECRET_KEY（写在 backend/.env），"
            "生成方式：python -c \"import secrets;print(secrets.token_urlsafe(48))\""
        )
    return settings
