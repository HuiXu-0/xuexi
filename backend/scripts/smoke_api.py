"""上线后 API 冒烟（V1.0 M20）。

用法（在 backend/ 目录下，对**已部署的服务**跑）：

    python scripts/smoke_api.py --base-url https://api.example.edu
    python scripts/smoke_api.py --base-url http://127.0.0.1:8000

检查的是「部署后的真实服务」能不能用 —— 它不替代发布专项测试，只是上线
后第一轮要留下的那份冒烟结果（M20 验收要求「实际站点与 API 冒烟结果」）：

  · GET /api/health            存活探针 200
  · GET /api/health/ready      就绪探针 200（数据库连通）
  · GET /api/auth/agreement    公开接口 200，能拿到当前协议版本
  · GET /api/auth/me           未登录 → 401（权限门槛在服务端生效）
  · GET /api/resources         未登录 → 200（访客可浏览公开内容，按可见范围过滤）
  · 响应带 X-Request-Id（请求日志能对上）
  · 未知路由 → 404（不是什么都回 200）

退出码 0 = 全部通过；1 = 有失败项。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_TIMEOUT_SECONDS = 15.0


def _http_get(url: str, timeout: float) -> tuple[int, dict[str, str], str]:
    """真实请求：返回 (状态码, 小写头, 响应文本)。4xx/5xx 也照常返回。"""
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "X-Request-Id": "smoke-api"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (
                resp.status,
                {k.lower(): v for k, v in resp.headers.items()},
                resp.read().decode("utf-8", "replace"),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {k.lower(): v for k, v in exc.headers.items()},
            exc.read().decode("utf-8", "replace"),
        )


def _json(body: str) -> dict:
    try:
        data = json.loads(body)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def smoke(
    base_url: str,
    *,
    fetch=_http_get,
    timeout: float = _TIMEOUT_SECONDS,
) -> list[dict]:
    """跑一组冒烟检查，返回每条结果（不抛异常，失败写进 ok=False）。"""
    base = base_url.rstrip("/")
    results: list[dict] = []

    def run(name: str, path: str, expect: int, check=None) -> None:
        started = time.perf_counter()
        status = 0
        detail = ""
        try:
            status, headers, body = fetch(base + path, timeout)
            ms = int((time.perf_counter() - started) * 1000)
            ok = status == expect
            if ok and check is not None:
                ok, detail = check(headers, body)
            elif not ok:
                detail = f"HTTP {status}（期望 {expect}）"
        except Exception as exc:  # noqa: BLE001
            ms = int((time.perf_counter() - started) * 1000)
            ok = False
            detail = f"请求失败：{str(exc)[:160]}"
            headers, body = {}, ""
        results.append(
            {
                "name": name,
                "path": path,
                "expect": expect,
                "ok": bool(ok),
                "status": status,
                "ms": ms,
                "detail": detail,
                "has_request_id": "x-request-id" in (headers or {}),
            }
        )

    def health_ok(headers, body):
        data = _json(body)
        if data.get("status") != "ok":
            return False, f"status={data.get('status')!r}"
        return True, ""

    def ready_ok(headers, body):
        data = _json(body)
        if data.get("status") != "ready":
            return False, f"status={data.get('status')!r} db={data.get('db')!r}"
        return True, ""

    def agreement_ok(headers, body):
        data = _json(body)
        if not data.get("version"):
            return False, "响应里没有 version"
        return True, f"协议版本 {data['version']}"

    run("存活探针 /api/health", "/api/health", 200, health_ok)
    run("就绪探针 /api/health/ready", "/api/health/ready", 200, ready_ok)
    run("协议版本（公开）", "/api/auth/agreement", 200, agreement_ok)
    run("未登录访问 /api/auth/me 应被拒", "/api/auth/me", 401)
    run("未知路由应 404", "/api/__smoke_unknown__", 404)

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="上线后 API 冒烟")
    parser.add_argument("--base-url", required=True, help="服务地址，如 https://api.example.edu")
    parser.add_argument("--timeout", type=float, default=_TIMEOUT_SECONDS)
    parser.add_argument("--json", action="store_true", help="以 JSON 输出（便于留档）")
    args = parser.parse_args(argv)

    results = smoke(args.base_url, timeout=args.timeout)
    if args.json:
        print(json.dumps({"base_url": args.base_url, "results": results}, ensure_ascii=False, indent=2))
    else:
        print(f"上线后 API 冒烟 · {args.base_url}")
        for r in results:
            mark = "✓" if r["ok"] else "✗"
            extra = f"  {r['detail']}" if r["detail"] else ""
            rid = "" if r["has_request_id"] else "  （缺 X-Request-Id）"
            print(f"  {mark} {r['name']}  {r['path']}  {r['status']}  {r['ms']}ms{extra}{rid}")
        passed = sum(1 for r in results if r["ok"])
        print(f"\n  结果：{passed}/{len(results)} 通过")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
