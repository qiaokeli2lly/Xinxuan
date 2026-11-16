"""引用绑定：从模型回复中提取命中的记忆，返回干净回复 + 引用列表。"""
import re

_REF_PATTERN = re.compile(r"\[ref:([A-Za-z0-9_\-]+)\]")

_MIN_COMMON = 4  # 核心词最短公共长度（中文字符）


def _longest_common(content: str, reply: str, min_len: int = _MIN_COMMON) -> int:
    """content 与 reply 的最长公共子串长度，低于 min_len 视为不相关。"""
    best = 0
    n = len(content)
    for i in range(n):
        j = i + min_len
        while j <= n and content[i:j] in reply:
            best = max(best, j - i)
            j += 1
    return best


def extract_citations(reply: str, context_memories: list[dict]) -> dict:
    explicit_ids = _REF_PATTERN.findall(reply)
    clean_reply = _REF_PATTERN.sub("", reply).strip()

    citations: list[str] = []
    seen: set[str] = set()

    for mid in explicit_ids:
        if mid not in seen:
            seen.add(mid)
            citations.append(mid)

    for mem in context_memories or []:
        mid = mem.get("memory_id")
        if not mid or mid in seen:
            continue
        content = mem.get("content") or ""
        if not content:
            continue
        if content in clean_reply or _longest_common(content,
                                                     clean_reply) >= _MIN_COMMON:
            seen.add(mid)
            citations.append(mid)

    return {"clean_reply": clean_reply, "citations": citations}
