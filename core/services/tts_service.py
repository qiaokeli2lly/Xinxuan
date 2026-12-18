"""TTS 语音合成服务。

- 豆包语音 2.0（火山引擎，新版 API Key 单头鉴权）为默认通道，音色 ID 形如 doubao:<speaker>；
- edge-tts 在线神经语音保留为免费备选 + 豆包失败时的自动兜底；
- 合成结果按“音色+语速+音调+情绪+文本”哈希缓存到 data/tts，同句不重复请求；
- 连续失败自动熔断，避免每条回复都卡超时（手动试听不参与熔断）；
- 合成失败返回 None，由上层回落到前端假口型，绝不影响聊天主链路；
- 默认音色/语速/音调可由音色工坊热更新，并持久化到 core/.env.local。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
import uuid
from pathlib import Path

import httpx

try:
    from ..config import CORE_DIR, settings
except ImportError:  # 脚本模式
    from config import CORE_DIR, settings

try:
    from .speech_text import prepare_for_speech
except ImportError:  # 直接以脚本方式运行时
    from speech_text import prepare_for_speech

try:
    from . import tts_doubao
except ImportError:  # 脚本模式
    import tts_doubao

_TTS_DIR = Path(settings.pet_data_dir) / "tts"
_ENV_FILE = CORE_DIR / ".env.local"

DOUBAO_PREFIX = "doubao:"

# 豆包语音 2.0 预置少女音（已逐个实测），排在最前面作为默认。
VOICE_OPTIONS = [
    {
        "id": f"{DOUBAO_PREFIX}{v['speaker']}",
        "name": v["name"],
        "tag": v["tag"],
        "provider": "doubao",
    }
    for v in tts_doubao.VOICE_OPTIONS
] + [
    {"id": "zh-CN-XiaoxiaoNeural", "name": "晓晓", "tag": "edge · 温柔自然", "provider": "edge"},
    {"id": "zh-CN-XiaoyiNeural", "name": "晓伊", "tag": "edge · 活泼清脆", "provider": "edge"},
    {"id": "zh-TW-HsiaoChenNeural", "name": "晓辰", "tag": "edge · 台湾腔软", "provider": "edge"},
    {"id": "zh-HK-HiuGaaiNeural", "name": "曉佳", "tag": "edge · 港式女声", "provider": "edge"},
    {"id": "zh-CN-XiaobeiNeural", "name": "晓北", "tag": "edge · 东北女声", "provider": "edge"},
    {"id": "zh-CN-XiaoniNeural", "name": "晓妮", "tag": "edge · 陕西女声", "provider": "edge"},
]

_VOICE_RE = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z0-9-]+Neural$")
_DOUBAO_SPEAKER_RE = re.compile(r"^[A-Za-z0-9_.-]{3,96}$")
_NUM_RE = re.compile(r"(-?\d+)")
_ENV_KEY_RE = re.compile(r"^\s*([A-Z0-9_]+)\s*=")

# 滑块允许范围，防止异常值被拼进 edge-tts 参数。
_RATE_RANGE = (-50, 80)
_PITCH_RANGE = (-50, 120)

# L0 情绪韵律：在用户默认语速/音调上的偏移量（语速百分点, 音调 Hz）。
# edge-tts 无情感风格参数，这里只用韵律近似；集中成常量便于按听感微调。
EMOTION_PROSODY = {
    "excited": (8, 25),
    "happy": (4, 15),
    "calm": (0, 0),
    "tired": (-6, -12),
    "sad": (-8, -18),
    # 点击互动专用（后端 PAD 情绪里没有 shy）。
    "shy": (-2, 18),
}

# 熔断：连续失败 N 次后，在冷却期内直接跳过。
_FAIL_LIMIT = 3
_BREAK_SECONDS = 300
_fail_count = 0
_disabled_until = 0.0
# 豆包通道独立的短路计数：连续失败时聊天直接走 edge 兜底，不再每条等超时。
_doubao_fail_count = 0
_doubao_disabled_until = 0.0

def clean_for_speech(text: str) -> str:
    """把聊天文本整理成适合朗读的文本（停顿/分句/非朗读内容清理）。

    具体规则沉淀在 services.speech_text，便于单独测试与调参。
    """
    return prepare_for_speech(text)


def _parse_int(value, default: int) -> int:
    match = _NUM_RE.search(str(value))
    return int(match.group(1)) if match else default


def _signed(value: int, unit: str) -> str:
    return f"{int(value):+d}{unit}"


def split_voice(voice: str) -> tuple[str, str]:
    """校验并拆分音色 ID：返回 (provider, 原始音色/复刻 speaker)。"""
    voice = (voice or "").strip()
    if voice.startswith(DOUBAO_PREFIX):
        speaker = voice[len(DOUBAO_PREFIX):]
        if not _DOUBAO_SPEAKER_RE.match(speaker):
            raise ValueError(f"不支持的豆包音色 ID：{voice!r}")
        return "doubao", speaker
    if _VOICE_RE.match(voice):
        return "edge", voice
    raise ValueError(f"不支持的音色 ID：{voice!r}")


def doubao_available() -> bool:
    return tts_doubao.is_available(settings.doubao_speech_api_key)


def current_params() -> dict:
    """当前生效参数（数值形式，供滑块回填）。"""
    voice = settings.tts_voice
    return {
        "voice": voice,
        "provider": "doubao" if str(voice).startswith(DOUBAO_PREFIX) else "edge",
        "rate_pct": _parse_int(settings.tts_rate, 0),
        "pitch_hz": _parse_int(settings.tts_pitch, 0),
    }


def normalize(voice: str | None = None,
              rate_pct: int | None = None,
              pitch_hz: int | None = None) -> tuple[str, str, str]:
    """把滑块/入参归一化为音色 ID + edge 风格语速/音调字符串；None 字段回落到当前默认。

    非法音色或越界数值抛 ValueError，由路由转成 400。
    """
    cur = current_params()

    voice = (voice or cur["voice"]).strip()
    split_voice(voice)  # 校验豆包/edge 音色格式

    if rate_pct is None:
        rate_pct = cur["rate_pct"]
    rate_pct = int(rate_pct)
    lo, hi = _RATE_RANGE
    if not lo <= rate_pct <= hi:
        raise ValueError(f"语速需在 {lo}~{hi}% 之间")

    if pitch_hz is None:
        pitch_hz = cur["pitch_hz"]
    pitch_hz = int(pitch_hz)
    lo, hi = _PITCH_RANGE
    if not lo <= pitch_hz <= hi:
        raise ValueError(f"音调需在 {lo}~{hi}Hz 之间")

    return voice, _signed(rate_pct, "%"), _signed(pitch_hz, "Hz")


def resolve_prosody(emotion: str | None = None,
                    voice: str | None = None,
                    rate_pct: int | None = None,
                    pitch_hz: int | None = None) -> tuple[str, str, str]:
    """先得到基准参数（显式入参或用户默认），再按情绪叠加偏移并夹回范围。

    显式传入的越界数值仍由 normalize 抛 ValueError（接口返回 400）；
    情绪偏移只做安全 clamp，不会越界。
    """
    voice, rate, pitch = normalize(voice, rate_pct, pitch_hz)
    if not emotion:
        return voice, rate, pitch

    delta = EMOTION_PROSODY.get(str(emotion).strip().lower())
    if not delta or delta == (0, 0):
        return voice, rate, pitch

    d_rate, d_pitch = delta
    rate_value = max(
        _RATE_RANGE[0],
        min(_RATE_RANGE[1], _parse_int(rate, 0) + d_rate),
    )
    pitch_value = max(
        _PITCH_RANGE[0],
        min(_PITCH_RANGE[1], _parse_int(pitch, 0) + d_pitch),
    )
    return voice, _signed(rate_value, "%"), _signed(pitch_value, "Hz")


def _cache_path(clean: str, voice: str, rate: str, pitch: str, emotion_key: str = "") -> Path:
    key = hashlib.sha1(
        f"{voice}|{rate}|{pitch}|{emotion_key}|{clean}".encode("utf-8")
    ).hexdigest()[:16]
    return _TTS_DIR / f"{key}.mp3"


def is_available() -> bool:
    if not settings.tts_enabled:
        return False
    if time.time() < _disabled_until:
        return False
    return True


async def synthesize(text: str, *,
                     voice: str | None = None,
                     rate: str | None = None,
                     pitch: str | None = None,
                     manual: bool = False,
                     emotion: str | None = None,
                     allow_fallback: bool = True) -> str | None:
    """合成语音，返回可访问的相对 URL（/static/tts/xxx.mp3）；失败返回 None。

    - 音色带 doubao: 前缀走豆包语音 2.0，其余走 edge-tts；
    - 豆包失败且 allow_fallback=True 时自动改用 edge 兜底音色；
    - manual=True 表示来自音色工坊的手动试听：绕过熔断且不累积失败计数，
      避免用户调参时被后台网络抖动锁住几分钟。
    """
    global _fail_count, _disabled_until, _doubao_fail_count, _doubao_disabled_until

    if not settings.tts_enabled:
        return None
    if not manual and time.time() < _disabled_until:
        return None

    voice = voice or settings.tts_voice
    rate = rate or settings.tts_rate
    pitch = pitch or settings.tts_pitch
    provider, speaker = split_voice(voice)

    clean = clean_for_speech(text)
    if len(clean) < 2:
        return None

    emotion_key = str(emotion or "").strip().lower() if provider == "doubao" else ""
    _TTS_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(clean, voice, rate, pitch, emotion_key)

    if not path.exists() or path.stat().st_size < 128:
        tmp_path = path.with_suffix(".part.mp3")
        try:
            if provider == "doubao":
                if allow_fallback and time.time() < _doubao_disabled_until:
                    raise RuntimeError("豆包语音冷却中（连续失败后暂时跳过）")
                await asyncio.wait_for(
                    tts_doubao.synthesize_to_file(
                        clean,
                        speaker,
                        _parse_int(rate, 0),
                        _parse_int(pitch, 0),
                        tmp_path,
                        emotion=emotion or None,
                        api_key=settings.doubao_speech_api_key,
                        timeout=float(settings.tts_doubao_timeout_sec),
                    ),
                    timeout=float(settings.tts_doubao_timeout_sec) + 2.0,
                )
            else:
                import edge_tts  # 延迟导入，没装包时不影响后端启动

                communicate = edge_tts.Communicate(
                    clean,
                    voice,
                    rate=rate,
                    pitch=pitch,
                )
                await asyncio.wait_for(
                    communicate.save(str(tmp_path)),
                    timeout=float(settings.tts_timeout_sec),
                )
            if not tmp_path.exists() or tmp_path.stat().st_size < 128:
                raise RuntimeError("tts output empty")
            tmp_path.replace(path)
            if provider == "doubao":
                _doubao_fail_count = 0
            else:
                _fail_count = 0
        except Exception as e:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

            if provider == "doubao":
                # 只有真实播放路径（allow_fallback=True）才累计豆包熔断；
                # 工坊里手动试听失败就直接报错，不偷偷换成 edge 声音。
                if allow_fallback:
                    _doubao_fail_count += 1
                    if _doubao_fail_count >= _FAIL_LIMIT:
                        _doubao_disabled_until = time.time() + _BREAK_SECONDS
                        print(f"[tts] 豆包语音连续失败 {_doubao_fail_count} 次，"
                              f"冷却 {_BREAK_SECONDS}s 改走 edge: {e}")
                    else:
                        print(f"[tts] 豆包语音合成失败（第 {_doubao_fail_count} 次）: {e}")
                    return await synthesize(
                        text,
                        voice=settings.tts_fallback_voice,
                        rate=rate,
                        pitch=pitch,
                        manual=manual,
                        emotion=None,
                        allow_fallback=True,
                    )
                print(f"[tts] 豆包语音试听失败: {e}")
                return None

            if not manual:
                _fail_count += 1
                if _fail_count >= _FAIL_LIMIT:
                    _disabled_until = time.time() + _BREAK_SECONDS
                    print(f"[tts] 连续失败 {_fail_count} 次，熔断 {_BREAK_SECONDS}s: {e}")
                else:
                    print(f"[tts] 合成失败（第 {_fail_count} 次）: {e}")
            else:
                print(f"[tts] 手动试听失败: {e}")
            return None

    return f"/static/tts/{path.name}"


def save_defaults(voice: str,
                  rate_pct: int | None = None,
                  pitch_hz: int | None = None) -> dict:
    """校验并把默认音色写回 core/.env.local，同时热更新当前进程配置。"""
    voice, rate, pitch = normalize(voice, rate_pct, pitch_hz)

    updates = {
        "TTS_VOICE": voice,
        "TTS_RATE": rate,
        "TTS_PITCH": pitch,
    }

    lines: list[str] = []
    if _ENV_FILE.exists():
        lines = _ENV_FILE.read_text(encoding="utf-8").splitlines()

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        match = _ENV_KEY_RE.match(line)
        key = match.group(1) if match else None
        if key in updates:
            new_lines.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            new_lines.append(line)

    missing = [k for k in updates if k not in seen]
    if missing:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        for key in missing:
            new_lines.append(f"{key}={updates[key]}")

    _ENV_FILE.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    # pydantic-settings 实例允许运行时赋值；聊天/点击语音下一次合成即生效。
    settings.tts_voice = voice
    settings.tts_rate = rate
    settings.tts_pitch = pitch
    return current_params()


def absolute_url(relative_url: str) -> str:
    if not relative_url:
        return ""
    if relative_url.startswith("http"):
        return relative_url
    return f"http://127.0.0.1:{settings.pet_core_port}{relative_url}"


SPEECH_EMOTIONS = {"happy", "sad", "excited", "tired", "calm", "shy", "neutral"}
_SPEECH_TURN_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def new_turn_id() -> str:
    """生成一轮回复的语音队列 ID（不含用户隐私，仅用于本地播放对齐）。"""
    return uuid.uuid4().hex


def normalize_turn_id(turn_id: str | None) -> str | None:
    if not turn_id:
        return None
    value = str(turn_id).strip()
    return value if _SPEECH_TURN_RE.fullmatch(value) else None


def split_reply_for_speech(reply: str) -> list[str]:
    """按聊天协议的 ||| 拆句；序号必须与 Flutter _streamSentences 保持一致。"""
    return [part.strip() for part in str(reply or "").split("|||") if part.strip()]


def normalize_speech_emotion(emotion: str | None) -> str | None:
    """只把稳定的情绪标签传给角色窗；未知值交由渲染端回退到持续心境。"""
    if not emotion:
        return None
    value = str(emotion).strip().lower()
    return value if value in SPEECH_EMOTIONS else None


def _speech_meta(
    emotion: str | None = None,
    source: str = "chat",
    turn_id: str | None = None,
    seq: int | None = None,
    text: str | None = None,
) -> dict:
    payload = {"source": str(source or "chat")[:32]}
    normalized_emotion = normalize_speech_emotion(emotion)
    if normalized_emotion:
        payload["emotion"] = normalized_emotion
    normalized_turn = normalize_turn_id(turn_id)
    if normalized_turn:
        payload["turnId"] = normalized_turn
    if isinstance(seq, int) and 0 <= seq <= 99:
        payload["seq"] = seq
    if text:
        payload["text"] = str(text)[:300]
    return payload


async def _post_character(path: str, payload: dict) -> None:
    try:
        async with httpx.AsyncClient(timeout=1.2) as client:
            await client.post(
                f"{settings.pet_char_base_url}{path}",
                json=payload,
            )
    except Exception:
        # 3D 窗未启动 / 正在重启都属于正常情况。
        pass


async def notify_character_speak(
    relative_url: str,
    emotion: str | None = None,
    source: str = "chat",
    turn_id: str | None = None,
    seq: int | None = None,
    text: str | None = None,
) -> None:
    """通知 3D 角色窗播放一段音频并驱动口型；角色窗没开就静默跳过。"""
    url = absolute_url(relative_url)
    if not url:
        return
    payload = {"url": url}
    payload.update(_speech_meta(emotion, source, turn_id, seq, text))
    await _post_character("/speak-audio", payload)


async def notify_speech_event(
    event: str,
    *,
    turn_id: str | None = None,
    seq: int | None = None,
    emotion: str | None = None,
    source: str = "chat",
) -> None:
    """通知无音频句子的队列状态（如合成跳过），供前端文字节奏对齐。"""
    if event not in {"skipped", "turn_cancelled"}:
        return
    payload = {"event": event}
    payload.update(_speech_meta(emotion, source, turn_id, seq))
    await _post_character("/speech-event", payload)


async def speak_reply(
    reply: str,
    emotion: str | None = None,
    turn_id: str | None = None,
    source: str = "chat",
) -> list[str]:
    """按 ||| 逐句合成并顺序推送给角色窗；供后台任务调用，永不抛异常。

    emotion 为 happy/sad/excited/tired/calm 等标签，用于 L0 韵律偏移。
    返回成功推送的绝对音频 URL 列表。
    """
    urls: list[str] = []
    normalized_turn = normalize_turn_id(turn_id) or new_turn_id()
    try:
        voice, rate, pitch = resolve_prosody(emotion)
        sentences = split_reply_for_speech(reply)
        for seq, sentence in enumerate(sentences):
            relative = await synthesize(
                sentence,
                voice=voice,
                rate=rate,
                pitch=pitch,
                emotion=emotion,
            )
            if relative:
                absolute = absolute_url(relative)
                urls.append(absolute)
                await notify_character_speak(
                    relative,
                    emotion=emotion,
                    source=source,
                    turn_id=normalized_turn,
                    seq=seq,
                    text=sentence,
                )
            else:
                # 纯表情/清理后为空/合成失败：通知队列该序号结束，
                # 避免 Flutter 一直等待真实音频进度。
                await notify_speech_event(
                    "skipped",
                    turn_id=normalized_turn,
                    seq=seq,
                    emotion=emotion,
                    source=source,
                )
        return urls
    except Exception as e:  # 后台任务不能炸
        print(f"[tts] speak_reply 失败: {e}")
        return urls
