"""图片理解路由：/vision/describe（base64）与 /vision/describe_upload（文件）。"""

from __future__ import annotations

import base64

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

try:
    from .. import vision_service
except ImportError:
    import vision_service

router = APIRouter(tags=["vision"])


class VisionRequest(BaseModel):
    image_base64: str = Field(..., description="图片 base64，可带 data URL 前缀")
    prompt: str | None = None
    timeout: float = 45.0


def _pack(desc: str, model: str) -> dict:
    return {"ok": True, "description": desc, "model": model}


@router.post("/vision/describe")
async def describe(req: VisionRequest):
    try:
        desc, model = await vision_service.describe_image(
            req.image_base64, prompt=req.prompt, timeout=req.timeout)
    except vision_service.VisionError as e:
        status = 413 if e.code == "image_too_large" else 503
        raise HTTPException(status, detail=f"{e.code}: {e.message}")
    return _pack(desc, model)


@router.post("/vision/describe_upload")
async def describe_upload(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(400, detail="empty_image")
    b64 = base64.b64encode(data).decode()
    try:
        desc, model = await vision_service.describe_image(b64)
    except vision_service.VisionError as e:
        status = 413 if e.code == "image_too_large" else 503
        raise HTTPException(status, detail=f"{e.code}: {e.message}")
    return _pack(desc, model)
