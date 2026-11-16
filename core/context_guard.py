"""上下文守卫（Context Guard）：按 Token 预算裁剪对话历史。

解决的问题：
  - 聊天记录越攒越多 → 每次请求都把全部历史塞给大模型
  - 最终导致上下文溢出（400）和 Token 费用爆炸

裁剪策略：
  1. system 提示词（含情绪、状态、RAG 记忆）永远保留，且始终排在最前面
  2. 从最新的消息往前累加 Token，超出 max_tokens 就从最老的消息开始丢弃
  3. 最新一条消息本身就超预算时，退化为按 Token 截断其正文，保证请求仍可发出

Token 计算优先用 tiktoken（cl100k_base，DeepSeek/GPT 系近似）；
离线或编码下载失败时自动退化为保守的字符估算，绝不抛异常。
"""

from __future__ import annotations

import json
import os

DEFAULT_MAX_TOKENS = int(os.getenv("CONTEXT_MAX_TOKENS", "6000"))

try:  # tiktoken 是可选依赖：装了更准，没装也不影响主流程
    import tiktoken

    _ENCODING = tiktoken.get_encoding("cl100k_base")
except Exception:  # pragma: no cover - 取决于运行环境是否可下载编码表
    _ENCODING = None

# 每条消息除正文外的角色/分隔符开销（参考 OpenAI 的通用估算）
MESSAGE_OVERHEAD = 4


def _approx_tokens(text: str) -> int:
    """无 tiktoken 时的保守估算：中文≈1 字 1 token，英文≈4 字符 1 token。"""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return non_ascii + (ascii_chars + 3) // 4


def count_tokens(text: str | None) -> int:
    """统计字符串 Token 数；任何异常都退化为字符估算。"""
    if not text:
        return 0
    if _ENCODING is not None:
        try:
            return len(_ENCODING.encode(text, disallowed_special=()))
        except Exception:
            pass
    return _approx_tokens(text)


def _message_text(message: dict) -> str:
    """把一条 OpenAI 格式消息的可计费部分拼成文本。"""
    parts: list[str] = []
    role = message.get("role")
    if role:
        parts.append(str(role))
    content = message.get("content")
    if isinstance(content, str):
        parts.append(content)
    elif content is not None:
        parts.append(json.dumps(content, ensure_ascii=False))
    for key in ("name", "tool_call_id"):
        if message.get(key):
            parts.append(str(message[key]))
    if message.get("tool_calls"):
        parts.append(json.dumps(message["tool_calls"], ensure_ascii=False))
    return "\n".join(parts)


def count_message_tokens(message: dict) -> int:
    """单条消息的 Token 用量（含角色开销）。"""
    return count_tokens(_message_text(message)) + MESSAGE_OVERHEAD


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    """把文本截短到指定 Token 预算内。"""
    if max_tokens <= 0 or not text:
        return ""
    if _ENCODING is not None:
        try:
            return _ENCODING.decode(
                _ENCODING.encode(text, disallowed_special=())[:max_tokens])
        except Exception:
            pass
    # 字符回退：按估算比例截断
    total = _approx_tokens(text)
    if total <= max_tokens:
        return text
    keep = max(1, int(len(text) * max_tokens / max(1, total)))
    return text[:keep]


def trim_messages(messages: list[dict],
                  max_tokens: int = DEFAULT_MAX_TOKENS) -> list[dict]:
    """裁剪消息列表，保证总 Token 不超过 max_tokens。

    - system 消息全部保留并置于最前（顺序不变）
    - 非 system 消息从新到旧保留，放不下的老消息直接丢弃
    - 返回新列表，不修改入参
    """
    if not messages:
        return []

    system_messages = [m for m in messages if m.get("role") == "system"]
    history = [m for m in messages if m.get("role") != "system"]

    system_tokens = sum(count_message_tokens(m) for m in system_messages)
    budget = max_tokens - system_tokens

    # 系统提示本身就超预算：保留系统提示（规则要求），历史全部丢弃
    if budget <= 0:
        print(f"[context_guard] system prompt 已占 {system_tokens} tokens，"
              f"超出预算 {max_tokens}，历史消息全部丢弃")
        return system_messages

    kept: list[dict] = []
    used = 0
    for message in reversed(history):
        cost = count_message_tokens(message)
        if used + cost <= budget:
            kept.append(message)
            used += cost
            continue
        # 最新一条自己就超预算：截断正文后塞进去，避免空上下文
        if not kept:
            # 预留角色开销 + 少量编码边界余量，确保裁剪后不越界
            allowance = max(1, budget - MESSAGE_OVERHEAD - 16)
            truncated = dict(message)
            content = message.get("content")
            if isinstance(content, str):
                truncated["content"] = _truncate_to_tokens(content, allowance)
                kept.append(truncated)
        break

    kept.reverse()
    return system_messages + kept


def token_report(messages: list[dict]) -> dict:
    """调试辅助：返回裁剪前后的 Token 统计。"""
    total = sum(count_message_tokens(m) for m in messages)
    return {"messages": len(messages), "tokens": total,
            "max_tokens": DEFAULT_MAX_TOKENS}
