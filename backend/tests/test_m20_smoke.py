"""M20 上线后 API 冒烟脚本。"""

from __future__ import annotations

from scripts.smoke_api import smoke


def _fetch_ok(url: str, timeout: float):
    path = url.split("://", 1)[1].split("/", 1)[1]
    path = "/" + path
    headers = {"x-request-id": "smoke-test"}
    if path == "/api/health":
        return 200, headers, '{"status":"ok","env":"production"}'
    if path == "/api/health/ready":
        return 200, headers, '{"status":"ready","db":"ok"}'
    if path == "/api/auth/agreement":
        return 200, headers, '{"version":"v1","title":"内容规则与隐私说明"}'
    if path == "/api/auth/me":
        return 401, headers, '{"error":{"code":"AUTH_REQUIRED"}}'
    if path == "/api/__smoke_unknown__":
        return 404, headers, '{"detail":"Not Found"}'
    raise AssertionError("未预料的路径：" + path)


def test_smoke_passes_when_service_healthy():
    results = smoke("https://api.example.edu/", fetch=_fetch_ok)
    assert len(results) == 5
    assert all(r["ok"] for r in results), results
    by_name = {r["path"]: r for r in results}
    assert by_name["/api/auth/agreement"]["detail"].startswith("协议版本 v1")
    assert by_name["/api/auth/me"]["status"] == 401


def test_smoke_reports_failure_when_db_not_ready():
    def fetch(url: str, timeout: float):
        if url.endswith("/api/health/ready"):
            return 503, {"x-request-id": "x"}, '{"status":"not_ready","db":"error"}'
        return _fetch_ok(url, timeout)

    results = smoke("https://api.example.edu", fetch=fetch)
    by_path = {r["path"]: r for r in results}
    assert by_path["/api/health/ready"]["ok"] is False
    assert by_path["/api/health"]["ok"] is True
    assert all(r["ok"] for p, r in by_path.items() if p != "/api/health/ready")


def test_smoke_reports_connection_error_without_raising():
    def fetch(url: str, timeout: float):
        raise ConnectionError("连接被拒绝")

    results = smoke("https://down.example.edu", fetch=fetch)
    assert all(r["ok"] is False for r in results)
    assert all("请求失败" in r["detail"] for r in results)
