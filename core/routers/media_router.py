"""表情包 / 图片素材库：本地保存、列表、静态访问。

设计原则：
- 文件落在 data/media/ 下，数据库不存二进制；
- 内置表情仍在 data/stickers/，自定义表情在 data/media/stickers/；
- 图片在 data/media/images/；
- 只通过 /static/media 暴露 media 目录，避免把 data/ 整体挂出去。
"""

from __future__ import annotations

import base64
import binascii
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

try:
    from ..config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings

router = APIRouter(prefix="/media", tags=["media"])

DATA_DIR = Path(settings.pet_data_dir)
BUILTIN_STICKER_DIR = DATA_DIR / "stickers"
MEDIA_DIR = DATA_DIR / "media"
CUSTOM_STICKER_DIR = MEDIA_DIR / "stickers"
IMAGE_DIR = MEDIA_DIR / "images"

for _d in (BUILTIN_STICKER_DIR, CUSTOM_STICKER_DIR, IMAGE_DIR):
    _d.mkdir(parents=True, exist_ok=True)

MAX_BYTES = 12 * 1024 * 1024
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


class MediaUploadRequest(BaseModel):
    kind: Literal["sticker", "image"]
    name: str = ""
    data_base64: str = Field(..., min_length=8)


def _detect_ext(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    if raw[:2] == b"BM":
        return ".bmp"
    return None


def _clean_name(name: str, fallback: str) -> str:
    raw = (name or "").strip().replace("\\", "/").split("/")[-1]
    raw = re.sub(r'[\\/:*?"<>|\[\]\x00-\x1f]', "_", raw)
    raw = re.sub(r"\.(png|jpe?g|gif|webp|bmp)$", "", raw, flags=re.IGNORECASE)
    raw = raw.strip(" ._")
    return (raw[:40] or fallback)


def _display_name(filename: str) -> str:
    # 用户上传文件名形如 <12位uuid>_<名字>.png，展示时去掉存储前缀。
    name = re.sub(r"^[0-9a-f]{12}_", "", filename)
    for _ in range(3):
        stripped = re.sub(r"\.(png|jpe?g|gif|webp|bmp)$", "", name, flags=re.IGNORECASE)
        if stripped == name:
            break
        name = stripped
    return name or filename


def _item(kind: str, filename: str, source: str, url: str) -> dict:
    return {
        "id": f"{source}:{kind}:{filename}",
        "kind": kind,
        "name": _display_name(filename),
        "url": url,
        "source": source,
    }


def _builtin_stickers() -> list[dict]:
    items = []
    for p in sorted(BUILTIN_STICKER_DIR.glob("*"), key=lambda x: x.name):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            items.append(_item(
                "sticker", p.name, "builtin",
                f"/static/stickers/{quote(p.name)}",
            ))
    return items


def _custom_files(directory: Path, kind: str) -> list[dict]:
    items = []
    for p in sorted(directory.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            items.append(_item(
                kind, p.name, "user",
                f"/static/media/{'stickers' if kind == 'sticker' else 'images'}/{quote(p.name)}",
            ))
    return items


def _all_items() -> list[dict]:
    return _builtin_stickers() + _custom_files(CUSTOM_STICKER_DIR, "sticker") + _custom_files(IMAGE_DIR, "image")


@router.get("/library")
def media_library() -> dict:
    """返回内置表情、用户保存的表情和用户保存的图片。"""
    return {"items": _all_items()}


@router.post("/upload")
def upload_media(req: MediaUploadRequest) -> dict:
    """上传一张图片，按 kind 保存为表情包或图片素材。

    前端把本地图片读成 base64 后调用；保存成功即进入素材库。
    """
    raw_text = re.sub(r"\s+", "", req.data_base64 or "")
    if raw_text.startswith("data:") and "," in raw_text:
        raw_text = raw_text.split(",", 1)[1]
    try:
        raw = base64.b64decode(raw_text, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "图片 base64 解析失败")

    if not raw:
        raise HTTPException(400, "图片内容为空")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "图片超过 12MB，请压缩后再发")

    ext = _detect_ext(raw)
    if ext is None:
        raise HTTPException(400, "只支持 png、jpg、gif、webp、bmp 图片")

    fallback = ("sticker" if req.kind == "sticker" else "image") + "_" + datetime.now().strftime("%H%M%S")
    name = _clean_name(req.name, fallback)
    filename = f"{uuid.uuid4().hex[:12]}_{name}{ext}"
    target_dir = CUSTOM_STICKER_DIR if req.kind == "sticker" else IMAGE_DIR
    target = target_dir / filename
    target.write_bytes(raw)

    return _item(
        req.kind, filename, "user",
        f"/static/media/{'stickers' if req.kind == 'sticker' else 'images'}/{quote(filename)}",
    )


@router.delete("/{kind}/{filename}")
def delete_media(kind: str, filename: str) -> dict:
    """删除用户上传的表情或图片；内置表情不允许删除。"""
    if kind not in ("sticker", "image"):
        raise HTTPException(400, "kind 只能是 sticker 或 image")
    directory = CUSTOM_STICKER_DIR if kind == "sticker" else IMAGE_DIR
    target = (directory / filename).resolve()
    if directory.resolve() not in target.parents:
        raise HTTPException(400, "非法文件名")
    if not target.is_file():
        raise HTTPException(404, "素材不存在")
    target.unlink()
    return {"ok": True}
