"""本地 Ollama + 云端 DeepSeek 双轨 LLM 调用模块。

设计原则：
  - 前台聊天（main.py::call_deepseek）继续走云端 DeepSeek，不碰本地
  - 后台记忆提取（novel_injector.py::_call_llm_json）走本模块
      → ollama_enabled=True 时优先本地 Ollama，连不上自动降级云端
      → ollama_enabled=False 时强制走云端（调试用）

所有网络调用都包在 try/except 里，后台任务绝不因为 LLM 挂了而崩溃。
"""

from __future__ import annotations

import json
import re

import httpx

try:
    from .config import settings
except ImportError:
    from config import settings


# ---------------- 本地 Ollama ----------------

# 已探测到的可用模型名（进程内缓存，避免每次请求都问一遍 /api/tags）
_resolved_model: str | None = None


async def resolve_ollama_model() -> str:
    """确保要用的模型在本机真实存在，避免 Ollama 返回 404。

    探测失败时原样返回配置值（让调用方按失败降级处理）。
    """
    global _resolved_model
    if _resolved_model:
        return _resolved_model
    try:
        from .llm_provider import get_ollama_available_models
    except ImportError:
        from llm_provider import get_ollama_available_models

    available = await get_ollama_available_models()
    want = settings.ollama_model
    if not available:
        return want
    if want in available:
        _resolved_model = want
    else:
        # 优先挑非 embedding 模型（embedding 模型不能对话）
        pick = next(
            (m for m in available if "embed" not in m.lower()), available[0])
        print(f"[本地提取] ⚠ 配置的 Ollama 模型 {want} 不存在，"
              f"自动改用本机已有的 {pick}")
        _resolved_model = pick
    return _resolved_model


async def call_ollama(messages: list[dict],
                      *,
                      response_format: dict | None = None,
                      temperature: float = 0.2,
                      timeout: float = 180.0) -> str:
    """向本地 Ollama 发请求（OpenAI 兼容 /v1/chat/completions 接口）。

    不抛异常：连不上 / 模型不存在 / 返回非 200 → 返回空字符串 ""。
    调用方拿到空串后自行决定降级或跳过。
    """
    if not settings.ollama_enabled:
        return ""  # 配置上就禁用了，直接走降级

    model = await resolve_ollama_model()
    url = f"{settings.ollama_base_url.rstrip('/')}/chat/completions"
    payload: dict = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if response_format is not None:
        payload["response_format"] = response_format

    print(f"[本地提取] 正在使用 Ollama ({model}) 分析文本片段...")

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload)
    except httpx.ConnectError as e:
        print(f"[本地提取] ❌ Ollama 连接被拒绝（未启动？）: {e}")
        return ""
    except httpx.TimeoutException:
        print(f"[本地提取] ❌ Ollama 超时（本地模型推理慢，可加长 timeout）")
        return ""
    except httpx.RequestError as e:
        print(f"[本地提取] ❌ Ollama 请求异常: {e}")
        return ""

    if resp.status_code == 404:
        print(f"[本地提取] ❌ Ollama 404：模型 {model} 不存在，"
              f"请用 `ollama list` 核对模型名")
        return ""
    if resp.status_code != 200:
        print(f"[本地提取] ❌ Ollama HTTP {resp.status_code}: {resp.text[:200]}")
        return ""

    try:
        data = resp.json()
    except Exception as e:
        print(f"[本地提取] ❌ Ollama 响应不是合法 JSON: {e}")
        return ""

    try:
        content = data["choices"][0]["message"].get("content") or ""
    except (KeyError, IndexError, AttributeError) as e:
        print(f"[本地提取] ❌ Ollama 响应结构异常: {e}, 完整={data}")
        return ""

    return str(content).strip()


# ---------------- 云端 DeepSeek（仅供降级用） ----------------

async def call_deepseek_fallback(messages: list[dict],
                                 *,
                                 response_format: dict | None = None,
                                 temperature: float = 0.2,
                                 timeout: float = 120.0) -> str:
    """调云端 DeepSeek（后台降级路径用），不抛异常，失败返回 ""。"""
    if not settings.deepseek_api_key:
        print("[本地提取] ❌ DeepSeek API Key 未配置，云端也无法降级")
        return ""

    payload: dict = {
        "model": "deepseek-chat",
        "messages": messages,
        "temperature": temperature,
    }
    if response_format is not None:
        payload["response_format"] = response_format

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                json=payload,
            )
    except Exception as e:
        print(f"[本地提取] ❌ 云端 DeepSeek 也炸了: {e}")
        return ""

    if resp.status_code != 200:
        print(f"[本地提取] ❌ DeepSeek {resp.status_code}: {resp.text[:200]}")
        return ""

    try:
        content = resp.json()["choices"][0]["message"].get("content") or ""
    except Exception as e:
        print(f"[本地提取] ❌ DeepSeek 响应解析失败: {e}")
        return ""

    return str(content).strip()


# ---------------- 统一入口（Ollama 优先 → 降级 DeepSeek） ----------------

async def call_llm_background(system: str, user: str,
                              *,
                              expect_json: bool = True,
                              temperature: float = 0.2) -> str:
    """后台 LLM 调用统一入口：先本地 Ollama，连不上自动降级云端 DeepSeek。

    参数：
      system / user     — 两段提示词，自动拼成 messages
      expect_json       — True 时传 response_format={"type":"json_object"}，
                         但 Ollama 7b 模型对这个支持不好，我们会同时
                         在 system prompt 里明确要求"只输出 JSON"
      temperature       — 默认 0.2（提取任务要稳定，不要太发散）

    返回：LLM 原始输出字符串。两条路径都失败则返回 ""（让上层决定跳过/默认值）。
    """
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    # --- 第一波：Ollama ---
    response_format = {"type": "json_object"} if expect_json else None
    result = await call_ollama(
        messages,
        response_format=response_format,
        temperature=temperature,
    )
    if result:
        # Ollama 有时候会在 JSON 外面包 ```json ... ```，清一下
        result = _strip_code_fence(result)
        print(f"[本地提取] ✅ Ollama 成功，输出前 120 chars: {result[:120]}")
        return result

    # --- 第二波：降级 DeepSeek ---
    print("[警告] 本地 Ollama 未启动或无响应，自动降级使用云端 DeepSeek 进行提取...")
    result = await call_deepseek_fallback(
        messages,
        response_format=response_format,
        temperature=temperature,
    )
    if result:
        result = _strip_code_fence(result)
        print(f"[本地提取] ✅ DeepSeek 降级成功，输出前 120 chars: {result[:120]}")
        return result

    # 两条路都死了
    print("[本地提取] ❌ 所有 LLM 路径都失败，本次提取跳过，使用默认值")
    return ""


# ---------------- 工具函数 ----------------

def _strip_code_fence(text: str) -> str:
    """去掉 ```json ... ``` 包裹（Ollama 7b 很喜欢这么干）。"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def parse_json_safely(text: str) -> dict:
    """从 LLM 输出里稳健地抠 JSON（复用 novel_injector._parse_json 逻辑）。"""
    text = _strip_code_fence(text)
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {}
