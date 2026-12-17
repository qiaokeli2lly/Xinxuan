"""火山引擎豆包语音合成 2.0 客户端（新版控制台 API Key 单头鉴权）。

- 接口：POST https://openspeech.bytedance.com/api/v3/tts/unidirectional
- 鉴权：只需要 X-Api-Key（系统环境变量 Speech-API-KEY / .env.local DOUBAO_SPEECH_API_KEY）
- 模型：X-Api-Resource-Id: seed-tts-2.0（豆包语音合成模型 2.0 预置音色）
- 本模块只负责把文本合成到指定文件；缓存、熔断、回落由 tts_service 统一管理。
"""
from __future__ import annotations

import base64
import json
import math
import os
import uuid
from pathlib import Path

import httpx

ENDPOINT = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
RESOURCE_ID = "seed-tts-2.0"
DEFAULT_TIMEOUT_SEC = 15.0

# 用 240Hz 作为女声平均基频，把界面上的 Hz 滑块近似换算成豆包接口的半音参数。
_BASE_F0_HZ = 240.0

# 已逐个实测可用的豆包语音合成 2.0 预置女声。
VOICE_OPTIONS = [
    {"speaker": "zh_female_vv_uranus_bigtts", "name": "Vivi 2.0", "tag": "豆包 · 年轻活泼"},
    {"speaker": "zh_female_sajiaoxuemei_uranus_bigtts", "name": "撒娇学妹 2.0", "tag": "豆包 · 软萌撒娇"},
    {"speaker": "zh_female_tianmeixiaoyuan_uranus_bigtts", "name": "甜美小源 2.0", "tag": "豆包 · 甜美元气"},
    {"speaker": "zh_female_tianmeitaozi_uranus_bigtts", "name": "甜美桃子 2.0", "tag": "豆包 · 甜美少女"},
    {"speaker": "zh_female_xiaohe_uranus_bigtts", "name": "小何 2.0", "tag": "豆包 · 温柔轻熟"},
    {"speaker": "zh_female_sophie_uranus_bigtts", "name": "魅力苏菲 2.0", "tag": "豆包 · 成熟质感"},
]

# 豆包 2.0 支持用自然语言指令控制语气（context_texts，不计费）。
EMOTION_INSTRUCTIONS = {
    "happy": "用开心、轻快的语气说这句话。",
    "excited": "用兴奋、元气的语气说这句话。",
    "shy": "用害羞、软软的语气说这句话。",
    "calm": "用平静温柔的语气说这句话。",
    "tired": "用慵懒、有点疲惫的语气说这句话。",
    "sad": "用难过、低落的语气说这句话。",
}

_ENV_NAMES = ("Speech-API-KEY", "SPEECH_API_KEY", "DOUBAO_SPEECH_API_KEY")


def _read_windows_env(name: str) -> str:
    """在 Windows 上直接读注册表里的系统/用户环境变量。

    env 变量是后来才在系统设置里加的时，已经在运行的终端/进程环境块不会自动更新；
    读注册表可以避免“明明设了却读不到、必须重开终端”的问题。
    """
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    locations = (
        (winreg.HKEY_LOCAL_MACHINE,
         r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    )
    for root, subkey in locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                value, _ = winreg.QueryValueEx(key, name)
                if value and str(value).strip():
                    return str(value).strip()
        except OSError:
            continue
    return ""


def read_api_key(configured: str | None = None) -> str:
    """读取豆包语音 API Key（显式配置 > 进程环境变量 > Windows 注册表环境变量）。"""
    if configured and str(configured).strip():
        return str(configured).strip()
    for name in _ENV_NAMES:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    for name in _ENV_NAMES:
        value = _read_windows_env(name)
        if value:
            return value
    return ""


def is_available(configured: str | None = None) -> bool:
    return bool(read_api_key(configured))


def pitch_hz_to_semitone(pitch_hz: int) -> int:
    """把界面滑块的 Hz 偏移近似换算成半音（豆包 post_process.pitch，[-12, 12]）。"""
    try:
        hz = int(pitch_hz)
    except (TypeError, ValueError):
        hz = 0
    if hz == 0:
        return 0
    target = max(60.0, _BASE_F0_HZ + hz)
    semitone = int(round(12.0 * math.log2(target / _BASE_F0_HZ)))
    return max(-12, min(12, semitone))


def _parse_response(text: str) -> bytes:
    """解析 HTTP 单向流式接口返回的 NDJSON（每行一个 JSON，data 为 base64 音频块）。"""
    chunks: list[bytes] = []
    last_code = None
    last_msg = ""

    def handle(obj: dict) -> None:
        nonlocal last_code, last_msg
        code = obj.get("code")
        msg = str(obj.get("message") or "")
        if code is not None:
            last_code = code
            last_msg = msg
        data = obj.get("data")
        if data:
            chunks.append(base64.b64decode(data))
        # 0=音频块；20000000=正常结束（无音频体）；其余视为错误。
        if code not in (None, 0, 20000000):
            raise RuntimeError(f"豆包语音返回错误 code={code} message={msg}")

    parsed_any = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            parsed_any = True
            handle(obj)

    if not parsed_any and text.strip():
        # 兼容网关整段返回单个 JSON 的情况。
        obj = json.loads(text)
        if isinstance(obj, dict):
            handle(obj)

    if not chunks:
        raise RuntimeError(f"豆包语音无音频返回（code={last_code} message={last_msg!r}）")
    return b"".join(chunks)


async def synthesize_to_file(text: str,
                             speaker: str,
                             rate_pct: int,
                             pitch_hz: int,
                             out_path: Path | str,
                             *,
                             emotion: str | None = None,
                             api_key: str | None = None,
                             timeout: float = DEFAULT_TIMEOUT_SEC) -> int:
    """合成一段语音写入 out_path（mp3）；失败抛 RuntimeError。返回音频字节数。"""
    key = read_api_key(api_key)
    if not key:
        raise RuntimeError("未配置豆包语音 API Key（环境变量 Speech-API-KEY）")

    req_params: dict = {
        "text": text,
        "speaker": speaker,
        "audio_params": {
            "format": "mp3",
            "sample_rate": 24000,
            # 豆包 speech_rate: [-50, 100]，100=2.0x，-50=0.5x，与界面百分比语义一致。
            "speech_rate": max(-50, min(100, int(rate_pct))),
        },
    }

    semitone = pitch_hz_to_semitone(pitch_hz)
    if semitone:
        req_params["post_process"] = {"pitch": semitone}

    instruction = EMOTION_INSTRUCTIONS.get(str(emotion or "").strip().lower())
    if instruction:
        req_params["context_texts"] = [instruction]

    headers = {
        "X-Api-Key": key,
        "X-Api-Resource-Id": RESOURCE_ID,
        "X-Api-Request-Id": str(uuid.uuid4()),
    }
    payload = {"req_params": req_params}

    async with httpx.AsyncClient(timeout=float(timeout)) as client:
        resp = await client.post(ENDPOINT, headers=headers, json=payload)
    if resp.status_code != 200:
        detail = (resp.text or "").strip()[:300]
        raise RuntimeError(f"豆包语音 HTTP {resp.status_code}: {detail}")

    audio = _parse_response(resp.text)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)
    return len(audio)