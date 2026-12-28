# 校园学习平台后端镜像（FastAPI + uvicorn）
# 仅用于服务器 Docker 部署；不在镜像里构建前端。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 依赖与 pyproject.toml 保持一致；显式列出来便于利用 Docker 层缓存
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} \
    "fastapi>=0.115.0" \
    "uvicorn[standard]>=0.32.0" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.6.0" \
    "sqlalchemy>=2.0.36" \
    "pymysql>=1.1.1" \
    "cryptography>=43.0.0" \
    "alembic>=1.14.0" \
    "pyjwt>=2.10.0" \
    "passlib[bcrypt]>=1.7.4" \
    "bcrypt==4.0.1" \
    "python-multipart>=0.0.12" \
    "aiofiles>=24.1.0" \
    "httpx>=0.27.0"

COPY app ./app
COPY scripts ./scripts
COPY migrations ./migrations

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
