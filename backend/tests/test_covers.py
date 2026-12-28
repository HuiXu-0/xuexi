"""资源封面：自定义标题、内置模板、上传图片（V1.0 前端封面改版）。"""

from __future__ import annotations

import base64

from app.core.config import get_settings

# 1x1 透明 PNG
_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def _login(client, seeded, role: str = "student") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"account": role, "password": seeded["password"]})
    assert res.status_code == 200, res.text
    return {"Authorization": "Bearer " + res.json()["access_token"]}


def test_upload_cover_and_read_back(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    headers = _login(client, seeded, "student")

    # 未登录不能上传
    anon = client.post("/api/uploads/cover", files={"file": ("c.png", _PNG_1X1, "image/png")})
    assert anon.status_code == 401

    uploaded = client.post(
        "/api/uploads/cover",
        headers=headers,
        files={"file": ("cover.png", _PNG_1X1, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    url = uploaded.json()["url"]
    assert url.startswith("/api/uploads/covers/") and url.endswith(".png")

    fetched = client.get(url)
    assert fetched.status_code == 200
    assert fetched.content == _PNG_1X1
    assert fetched.headers["content-type"].startswith("image/png")
    assert "immutable" in fetched.headers.get("cache-control", "")


def test_upload_rejects_non_image_and_oversize(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    headers = _login(client, seeded, "student")

    fake = client.post(
        "/api/uploads/cover",
        headers=headers,
        files={"file": ("evil.svg", b"<svg onload=alert(1)>", "image/svg+xml")},
    )
    assert fake.status_code == 422
    assert "JPG" in fake.json()["detail"]

    big = client.post(
        "/api/uploads/cover",
        headers=headers,
        files={"file": ("big.png", _PNG_1X1 + b"\0" * (3 * 1024 * 1024), "image/png")},
    )
    assert big.status_code == 413

    assert client.get("/api/uploads/covers/../../etc/passwd").status_code == 404


def test_create_note_with_cover_fields(client, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    headers = _login(client, seeded, "student")
    uploaded = client.post(
        "/api/uploads/cover",
        headers=headers,
        files={"file": ("cover.png", _PNG_1X1, "image/png")},
    )
    cover_url = uploaded.json()["url"]

    created = client.post(
        "/api/resources",
        headers=headers,
        json={
            "resource_type": "platform_note",
            "title": "电路调试笔记",
            "summary": "记录调试过程",
            "body": "正文内容",
            "cover_title": "  电路调试笔记  ",
            "cover_template": "notes",
            "cover_url": cover_url,
            "visibility": "campus",
        },
    )
    assert created.status_code == 201, created.text
    rid = created.json()["resource_id"]

    detail = client.get(f"/api/resources/{rid}", headers=headers)
    assert detail.status_code == 200, detail.text
    card = detail.json()
    assert card["cover_title"] == "电路调试笔记"
    assert card["cover_template"] == "notes"
    assert card["cover_url"] == cover_url


def test_cover_fields_validation(client, seeded):
    headers = _login(client, seeded, "student")

    bad_template = client.post(
        "/api/resources",
        headers=headers,
        json={
            "resource_type": "platform_note",
            "title": "坏模板",
            "body": "正文",
            "cover_template": "not-a-template",
        },
    )
    assert bad_template.status_code == 422

    bad_url = client.post(
        "/api/resources",
        headers=headers,
        json={
            "resource_type": "platform_note",
            "title": "外链封面",
            "body": "正文",
            "cover_url": "https://evil.example/x.png",
        },
    )
    assert bad_url.status_code == 422


def test_update_note_cover_and_clear(client, seeded):
    headers = _login(client, seeded, "student")
    created = client.post(
        "/api/resources",
        headers=headers,
        json={
            "resource_type": "platform_note",
            "title": "待编辑笔记",
            "summary": "摘要",
            "body": "正文",
            "cover_title": "旧封面标题",
            "cover_template": "notes",
        },
    )
    assert created.status_code == 201, created.text
    rid = created.json()["resource_id"]

    patched = client.patch(
        f"/api/resources/{rid}/note",
        headers=headers,
        json={
            "base_version": 1,
            "title": "待编辑笔记",
            "summary": "摘要",
            "body": "正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
            "cover_title": "新封面标题",
            "cover_template": "python",
            "cover_url": "",
        },
    )
    assert patched.status_code == 200, patched.text
    card = patched.json()
    assert card["cover_title"] == "新封面标题"
    assert card["cover_template"] == "python"
    assert card["cover_url"] is None

    # 不提交封面字段时保持原值；提交空串则恢复默认（清空）
    kept = client.patch(
        f"/api/resources/{rid}/note",
        headers=headers,
        json={
            "base_version": 2,
            "title": "待编辑笔记",
            "summary": "摘要",
            "body": "正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
        },
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["cover_title"] == "新封面标题"
    assert kept.json()["cover_template"] == "python"

    cleared = client.patch(
        f"/api/resources/{rid}/note",
        headers=headers,
        json={
            "base_version": 3,
            "title": "待编辑笔记",
            "summary": "摘要",
            "body": "正文",
            "visibility": "campus",
            "license_code": "all_rights_reserved",
            "cover_title": "",
            "cover_template": "",
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cover_title"] is None
    assert cleared.json()["cover_template"] is None
