"""记忆检索的统一返回契约（MemoryHit）。

两条检索路径（SQLite 简单向量 / Qdrant 小说库）返回的字典必须字段一致：
调用方（提示词注入、心境一致性排序、面板展示）只认这六个键，
后端差异全部关在 context.py 的两个 _search_* 里。

契约的意义：
  - SQLite 路径原本直接返回 memories 表整行（含 embedding BLOB 和十几个
    审计列），小说路径只返回 5 个键、且没有 source_quote —— 同名字段在两条
    路径上含义不同，调用方只能靠 .get() 兜底。
  - 统一后：小说库不存引句就显式给空串，而不是"看起来没有这个字段"。
"""

from typing import TypedDict

MEMORY_HIT_KEYS = (
    "memory_id",
    "content",
    "source",
    "source_quote",
    "pad_p",
    "is_valid",
)


class MemoryHit(TypedDict):
    memory_id: str
    content: str
    source: str
    source_quote: str
    pad_p: float
    is_valid: int


def make_hit(*, memory_id: str, content: str, source: str,
             source_quote: str | None = "", pad_p: float | None = 0.0,
             is_valid: int = 1) -> MemoryHit:
    """构造一条合规的记忆命中，None 一律归一成空串 / 0.0。"""
    return {
        "memory_id": memory_id,
        "content": content,
        "source": source,
        "source_quote": source_quote or "",
        "pad_p": float(pad_p or 0.0),
        "is_valid": int(is_valid),
    }
