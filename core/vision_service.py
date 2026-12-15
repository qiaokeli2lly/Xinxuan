"""图片理解服务。

优先走阿里云百炼 qwen3-vl-plus（OpenAI 兼容接口，用户已有 DashScope 密钥）；
失败或没网时回退本机 Ollama 的 gemma3:4b（多模态，离线可用）。

对外只暴露 describe_image()：返回 (中文描述, 实际使用的模型名)。
"""

from __future__ import annotations

import os

import httpx

try:
    from .config import settings
except ImportError:  # 允许 core 目录下脚本运行
    from config import settings

DASHSCOPE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DEFAULT_MODEL = os.getenv("XINXUAN_VISION_MODEL", "qwen3-vl-plus")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("XINXUAN_VISION_FALLBACK", "gemma3:4b")

# base64 上限 8MB，约等于 6MB 原图，足够手机拍照
MAX_B64_LEN = 8 * 1024 * 1024

DEFAULT_PROMPT = (
    "请用中文客观描述这张图片：主体是什么、在做什么、场景或风格、"
    "画面中出现的文字（如有，原样抄出）、整体氛围。"
    "只输出描述本身，不要寒暄、不要评价、不要分点，180 字以内。"
)


class VisionError(Exception):
    """图片理解失败（格式、额度、网络、模型都不可用）。"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def _strip_data_url(image_b64: str) -> str:
    raw = (image_b64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    return raw


def _api_key() -> str | None:
    return (os.getenv("DASHSCOPE_API_KEY")
            or getattr(settings, "aliyun_api_key", None)
            or None)


async def _describe_dashscope(image_b64: str, prompt: str,
                              timeout: float) -> str:
    key = _api_key()
    if not key:
        raise VisionError("no_key", "没有 DASHSCOPE_API_KEY / ALIYUN_API_KEY")
    payload = {
        "model": DEFAULT_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                {"type": "text", "text": prompt},
            ],
        }],
        "max_tokens": 400,
    }
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                 trust_env=False) as client:
        resp = await client.post(
            DASHSCOPE_URL,
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
        )
        if resp.status_code != 200:
            raise VisionError(
                f"dashscope_{resp.status_code}",
                resp.text[:300],
            )
        data = resp.json()
    return (data["choices"][0]["message"].get("content") or "").strip()


async def _describe_ollama(image_b64: str, prompt: str,
                           timeout: float) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [image_b64],
        }],
    }
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                 trust_env=False) as client:
        resp = await client.post(f"{OLLAMA_HOST}/api/chat", json=payload)
        if resp.status_code != 200:
            raise VisionError(f"ollama_{resp.status_code}", resp.text[:300])
        data = resp.json()
    return ((data.get("message") or {}).get("content") or "").strip()


async def describe_image(image_b64: str, prompt: str | None = None,
                         timeout: float = 45.0) -> tuple[str, str]:
    """描述一张图片，返回 (描述, 模型名)。

    先 qwen3-vl-plus，失败自动回退本地 gemma3:4b；两边都失败抛 VisionError。
    """
    raw = _strip_data_url(image_b64)
    if not raw:
        raise VisionError("empty_image", "图片内容为空")
    if len(raw) > MAX_B64_LEN:
        raise VisionError("image_too_large", "图片太大（base64 超过 8MB）")

    text_prompt = prompt or DEFAULT_PROMPT
    errors: list[str] = []

    try:
        desc = await _describe_dashscope(raw, text_prompt, timeout)
        if desc:
            return desc, DEFAULT_MODEL
        errors.append("dashscope_empty")
    except Exception as e:  # 云端失败不阻断，继续试本地
        errors.append(f"dashscope:{e}")
        print(f"[vision] DashScope 失败，回退本地：{e}")

    try:
        desc = await _describe_ollama(raw, text_prompt, timeout)
        if desc:
            return desc, OLLAMA_MODEL
        errors.append("ollama_empty")
    except Exception as e:
        errors.append(f"ollama:{e}")
        print(f"[vision] Ollama 回退也失败：{e}")

    raise VisionError("vision_unavailable", "; ".join(errors)[:500])
