"""统一大模型调用层。

把散落在 main.py / novel_injector.py 里的 DeepSeek HTTP 请求逻辑抽到这里，
对外暴露：
  - chat(messages, tools=None, tool_funcs=None) -> str      非流式（支持 tool_calls）
  - chat_stream(messages, out_full=None) -> AsyncGenerator  流式（纯文本）
  - embed(text) -> list[float]                              向量化（bge）
  - embed_batch(texts) -> list[list[float]]
"""

from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator

import httpx
from fastapi import HTTPException

try:
    from .config import settings
    from . import embedder
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import embedder


DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"

# 429 限流重试上限 + 退避基数（秒）。只在 provider 这一层重试，底层 httpx 不重试。
_RETRY_LIMIT = 3
_RETRY_BASE_DELAY = 1.0


async def _post_with_retry(
    client: httpx.AsyncClient,
    payload: dict,
) -> httpx.Response:
    """最外层 provider 重试：429 限流延迟重试，5xx 服务端错误直接熔断。

    - 429（限流）：不触发熔断，按指数退避排队重试（1s/2s/4s），最多 _RETRY_LIMIT 次。
    - 5xx（服务端错误）：立即熔断抛 502，绝不重试（避免放大账单与延迟）。
    - 4xx（客户端错误）：直接抛原状态码。
    底层 httpx transport 已设 retries=0，重试只发生在这里，不叠乘。
    """
    for attempt in range(_RETRY_LIMIT + 1):
        resp = await client.post(
            DEEPSEEK_URL,
            headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
            json=payload,
        )
        if resp.status_code == 200:
            return resp
        if resp.status_code == 429:
            if attempt < _RETRY_LIMIT:
                wait = _RETRY_BASE_DELAY * (2 ** attempt)
                print(f"[llm] 429 限流，{wait:.0f}s 后重试 "
                      f"({attempt + 1}/{_RETRY_LIMIT})")
                await asyncio.sleep(wait)
                continue
            raise HTTPException(502, detail="DeepSeek 429 限流，重试已耗尽")
        if 500 <= resp.status_code < 600:
            raise HTTPException(
                502, detail=f"DeepSeek 服务端错误 {resp.status_code}: {resp.text}"
            )
        raise HTTPException(
            resp.status_code,
            detail=f"DeepSeek {resp.status_code}: {resp.text}",
        )
    raise HTTPException(502, detail="DeepSeek 重试已耗尽")


async def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    tool_funcs: dict | None = None,
    timeout: float = 60.0,
    response_format: dict | None = None,
) -> str:
    """非流式调用 DeepSeek，支持 tool_calls 循环执行。

    与旧 main.call_deepseek 行为完全一致：模型返回 tool_calls 时，
    追加 assistant 消息并逐个执行工具，直到拿到纯文本 content。

    response_format：透传给 DeepSeek 的 JSON Mode（如
    {"type": "json_object"}），保证输出是合法 JSON，不再靠正则兜底。

    超时：httpx 的 timeout 即单次请求总时间预算（连接+读+写），
    底层 transport retries=0，重试只在 _post_with_retry 这一层发生一次。
    """
    payload: dict = {"model": "deepseek-chat", "messages": messages}
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format

    # transport retries=0：底层 httpx 不自动重试，杜绝重试叠乘放大账单/延迟。
    # trust_env=False：绕过本机 NO_PROXY 里的 "::1"/"[::1]"（httpx 解析会崩）。
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(
        timeout=timeout, transport=transport, trust_env=False
    ) as client:
        while True:
            resp = await _post_with_retry(client, payload)
            data = resp.json()
            # 上下文缓存命中监控（阶段 2）：DeepSeek 自动缓存前缀，
            # 命中后 prefill 大幅下降。日志供观察缓存是否生效。
            usage = data.get("usage") or {}
            hit = usage.get("prompt_cache_hit_tokens")
            miss = usage.get("prompt_cache_miss_tokens")
            if hit is not None or miss is not None:
                print(f"[cache] 命中={hit or 0} tokens, "
                      f"未命中={miss or 0} tokens")
            message = data["choices"][0]["message"]
            tool_calls = message.get("tool_calls")
            if not tool_calls:
                return message.get("content") or ""

            # 追加 assistant 消息（带 tool_calls），逐个执行工具
            messages.append(message)
            for call in tool_calls:
                func = call.get("function") or {}
                name = func.get("name", "")
                try:
                    args = json.loads(func.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                fn = (tool_funcs or {}).get(name)
                try:
                    result = fn(**args) if fn else f"未知工具：{name}"
                except Exception as e:  # 工具失败也不能中断整轮对话
                    result = f"工具执行失败：{e}"
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": result,
                })


async def chat_stream(
    messages: list[dict],
    out_full: list[str] | None = None,
    timeout: float = 120.0,
) -> AsyncGenerator[str, None]:
    """DeepSeek 流式调用（异步生成器）。

    每次 yield 一段增量文本；暂不支持 tool_calls（流式模式下 delta 分散
    在多帧，解析成本高），走纯文本回复。
    out_full：可选，传入外部 list，把所有 chunk 累积进去，供调用方拼完整回复。
    """
    headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}
    payload = {"model": "deepseek-chat", "messages": messages, "stream": True}
    # trust_env=False：同 chat，绕过坏 NO_PROXY 环境变量。
    # transport retries=0：流式不做重试（流已建立，重试会重复计费），429/5xx 直接抛。
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(
        timeout=timeout, transport=transport, trust_env=False
    ) as client:
        async with client.stream(
            "POST", DEEPSEEK_URL, headers=headers, json=payload
        ) as resp:
            if resp.status_code != 200:
                err = await resp.aread()
                raise HTTPException(
                    502,
                    detail=(
                        f"DeepSeek stream {resp.status_code}: "
                        f"{err.decode(errors='ignore')}"
                    ),
                )
            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                chunk = delta.get("content") or ""
                if chunk:
                    if out_full is not None:
                        out_full.append(chunk)
                    yield chunk


def embed(text: str) -> list[float]:
    """单条文本向量化（bge，L2 归一化）。"""
    return embedder.encode(text)


# ---------------- Ollama 本地模型探测 ----------------

# Ollama 原生 API（注意：/api/tags 不带 /v1 前缀）
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"


async def get_ollama_available_models(timeout: float = 3.0) -> list[str]:
    """GET /api/tags 获取本机已下载的 Ollama 模型名列表。

    已全局切换至 DeepSeek：Ollama 探测被禁用，直接返回空列表，
    不再访问 http://127.0.0.1:11434，避免启动时扫描本地服务。
    """
    # 全局切换：跳过 Ollama 探测（原实现会 GET /api/tags）
    return []


def embed_batch(texts: list[str]) -> list[list[float]]:
    """批量向量化。"""
    return embedder.encode_batch(texts)
