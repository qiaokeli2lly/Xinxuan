"""TTS 路由：聊天主流程走后台任务，这里负责音色工坊的试听/配置。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from ..services import tts_service
except ImportError:
    from services import tts_service

router = APIRouter(prefix="/tts", tags=["tts"])


class SynthRequest(BaseModel):
    text: str = ""
    # 以下参数为空时使用当前默认值（滑块试听临时覆盖，不改默认）。
    voice: str | None = None
    rate_pct: int | None = None
    pitch_hz: int | None = None
    # 情绪标签（happy/sad/excited/tired/calm/shy），在默认上叠加韵律偏移。
    emotion: str | None = None
    # True 时同时推送给 3D 角色窗播放（带口型）。
    broadcast: bool = False


class DefaultRequest(BaseModel):
    voice: str
    # None 表示本次不修改该项、保留当前值，避免只提交音色时把语速/音调重置。
    rate_pct: int | None = None
    pitch_hz: int | None = None


@router.get("/options")
async def options():
    """可选音色与当前默认参数（滑块回填）。"""
    return {
        "voices": tts_service.VOICE_OPTIONS,
        "current": tts_service.current_params(),
    }


@router.post("/synthesize")
async def synthesize(req: SynthRequest):
    try:
        voice, rate, pitch = tts_service.resolve_prosody(
            req.emotion, req.voice, req.rate_pct, req.pitch_hz
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    url = await tts_service.synthesize(
        req.text, voice=voice, rate=rate, pitch=pitch, manual=True
    )
    if not url:
        return {"ok": False, "url": "", "reason": "tts_unavailable_or_failed"}

    if req.broadcast:
        await tts_service.notify_character_speak(url)

    return {"ok": True, "url": tts_service.absolute_url(url)}


@router.post("/default")
async def set_default(req: DefaultRequest):
    """保存为默认音色：写 .env.local 并热更新，无需重启。"""
    try:
        current = tts_service.save_defaults(
            req.voice, req.rate_pct, req.pitch_hz
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "current": current}
