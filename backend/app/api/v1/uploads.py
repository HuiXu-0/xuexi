"""封面图上传与读取。

- 上传：`POST /api/uploads/cover`（必须登录，multipart 字段名 `file`）
- 读取：`GET /api/uploads/covers/{filename}`（随机文件名，`<img>` 直接引用）

安全边界：
- 只接受 JPG / PNG / WebP，按文件头魔数判断，不看客户端声明的类型；
- 单文件上限 3MB；随机文件名，禁止路径穿越；
- 拒绝 SVG（可携带脚本）。
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import RequiredUser
from app.core.config import get_settings

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

MAX_COVER_BYTES = 3 * 1024 * 1024
_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")
_MEDIA_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def _covers_dir() -> Path:
    path = Path(get_settings().upload_dir) / "covers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _detect_image_kind(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


@router.post("/cover")
async def upload_cover(ctx: RequiredUser, file: UploadFile = File(...)) -> dict[str, str]:
    """上传封面图，返回可直接放进 `cover_url` 的地址。"""
    data = await file.read(MAX_COVER_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail="请选择要上传的图片。")
    if len(data) > MAX_COVER_BYTES:
        raise HTTPException(status_code=413, detail="封面图不能超过 3MB。")
    kind = _detect_image_kind(data)
    if kind is None:
        raise HTTPException(status_code=422, detail="仅支持 JPG、PNG、WebP 图片。")

    filename = f"{uuid.uuid4().hex}.{kind}"
    target = _covers_dir() / filename
    target.write_bytes(data)
    return {"url": f"/api/uploads/covers/{filename}", "filename": filename}


@router.get("/covers/{filename}")
def get_cover(filename: str) -> FileResponse:
    """读取已上传的封面图（随机文件名，无需鉴权供 `<img>` 直接加载）。"""
    if not _FILENAME_RE.fullmatch(filename):
        raise HTTPException(status_code=404, detail="图片不存在")
    path = _covers_dir() / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    ext = filename.rsplit(".", 1)[-1]
    return FileResponse(
        path,
        media_type=_MEDIA_TYPES.get(ext, "application/octet-stream"),
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
