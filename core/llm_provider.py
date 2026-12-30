"""统一大模型调用层。

把散落在 main.py / novel_injector.py 里的 DeepSeek HTTP 请求逻辑抽到这里，
对外暴露：
  - chat(messages, tools=None, tool_funcs=None) -> str      非流式（支持 tool_calls）
  - embed(text) -> list[float]                              向量化（bge）
  - embed_batch(texts) -> list[list[float]]

流式 chat_stream 已随 /chat/stream 一起删除（前端不使用流式）。
"""

from __future__ import annotations

import asyncio
import json
import random
import time

import httpx
from fastapi import HTTPException

from config import settings
import embedder
import metrics


# 429 限流重试上限 + 退避基数（秒）。只在 provider 这一层重试，底层 httpx 不重试。
_RETRY_LIMIT = 3
_RETRY_BASE_DELAY = 1.0
# 退避抖动上限（秒）：多个请求同时被限流时错开重试时刻，避免同一秒扎堆再撞限流。
_RETRY_JITTER = 0.5


def _chat_url() -> str:
    """完整接口地址：跟随 settings.deepseek_base_url，换网关/代理不用改代码。"""
    return f"{settings.deepseek_base_url.rstrip('/')}/chat/completions"


async def _post_with_retry(
    client: httpx.AsyncClient,
    payload: dict,
    deadline: float,
) -> httpx.Response:
    """最外层 provider 重试：429 限流延迟重试，5xx 服务端错误直接熔断。

    - 429（限流）：不触发熔断，按指数退避 + 抖动重试（约 1s/2s/4s），最多 _RETRY_LIMIT 次。
    - 5xx（服务端错误）：立即熔断抛 502，绝不重试（避免放大账单与延迟）。
    - 4xx（客户端错误）：直接抛原状态码。
    - deadline（time.monotonic() 绝对时刻）：整轮 chat 的总截止时间。每次请求的
      timeout 取“剩余预算”，429 要等的间隔超过剩余预算时不再干等，直接抛 TimeoutError，
      保证「外层给多少时间，这轮最多花多少时间」。
    底层 httpx transport 已设 retries=0，重试只发生在这里，不叠乘。
    """
    for attempt in range(_RETRY_LIMIT + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            metrics.inc("llm_errors")
            raise TimeoutError("DeepSeek 调用超过本轮总时限")
        try:
            resp = await client.post(
                _chat_url(),
                headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                json=payload,
                timeout=remaining,
            )
        except httpx.TimeoutException:
            metrics.inc("llm_errors")
            raise TimeoutError("DeepSeek 请求超时（已到本轮总时限）")
        if resp.status_code == 200:
            return resp
        if resp.status_code == 429:
            if attempt < _RETRY_LIMIT:
                wait = _RETRY_BASE_DELAY * (2 ** attempt) + random.uniform(0, _RETRY_JITTER)
                if deadline - time.monotonic() < wait + 1.0:
                    # 剩余预算连“等完退避 + 打一次请求”都不够，重试没有意义
                    metrics.inc("llm_errors")
                    raise TimeoutError("DeepSeek 429 限流，剩余时间不足以重试")
                metrics.inc("llm_429_retries")
                print(f"[llm] 429 限流，{wait:.1f}s 后重试 "
                      f"({attempt + 1}/{_RETRY_LIMIT})")
                await asyncio.sleep(wait)
                continue
            metrics.inc("llm_errors")
            raise HTTPException(502, detail="DeepSeek 429 限流，重试已耗尽")
        if 500 <= resp.status_code < 600:
            metrics.inc("llm_5xx_errors")
            metrics.inc("llm_errors")
            raise HTTPException(
                502, detail=f"DeepSeek 服务端错误 {resp.status_code}: {resp.text}"
            )
        metrics.inc("llm_errors")
        raise HTTPException(
            resp.status_code,
            detail=f"DeepSeek {resp.status_code}: {resp.text}",
        )
    metrics.inc("llm_errors")
    raise HTTPException(502, detail="DeepSeek 重试已耗尽")


async def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    tool_funcs: dict | None = None,
    timeout: float = 60.0,
    response_format: dict | None = None,
    temperature: float | None = None,
) -> str:
    """非流式调用 DeepSeek，支持 tool_calls 循环执行。

    与旧 main.call_deepseek 行为完全一致：模型返回 tool_calls 时，
    追加 assistant 消息并逐个执行工具，直到拿到纯文本 content。

    response_format：透传给 DeepSeek 的 JSON Mode（如
    {"type": "json_object"}），保证输出是合法 JSON，不再靠正则兜底。

    temperature：默认不传（沿用服务端默认），后台抽取类任务可显式传 0.2
    这类低发散值；不传时请求体与改动前完全一致。

    超时：timeout 是整轮 chat 的总时间预算（含 429 重试等待与工具多轮调用），
    到点抛 TimeoutError（即 asyncio.TimeoutError），调用方按原逻辑降级。
    """
    payload: dict = {"model": settings.deepseek_model, "messages": messages}
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format
    if temperature is not None:
        payload["temperature"] = temperature

    deadline = time.monotonic() + timeout
    # transport retries=0：底层 httpx 不自动重试，杜绝重试叠乘放大账单/延迟。
    # trust_env=False：绕过本机 NO_PROXY 里的 "::1"/"[::1]"（httpx 解析会崩）。
    transport = httpx.AsyncHTTPTransport(retries=0)
    async with httpx.AsyncClient(transport=transport, trust_env=False) as client:
        while True:
            resp = await _post_with_retry(client, payload, deadline)
            data = resp.json()
            # 上下文缓存命中监控（阶段 2）：DeepSeek 自动缓存前缀，
            # 命中后 prefill 大幅下降。日志供观察缓存是否生效。
            usage = data.get("usage") or {}
            hit = usage.get("prompt_cache_hit_tokens")
            miss = usage.get("prompt_cache_miss_tokens")
            # 计数器：让"缓存到底省了多少"从日志变成可查询的数字（/state）
            metrics.inc("llm_requests")
            metrics.inc("llm_cache_hit_tokens", int(hit or 0))
            metrics.inc("llm_cache_miss_tokens", int(miss or 0))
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


def embed(text: str) -> list[float]:
    """单条文本向量化（bge，L2 归一化）。"""
    return embedder.encode(text)


def embed_batch(texts: list[str]) -> list[list[float]]:
    """批量向量化。"""
    return embedder.encode_batch(texts)
