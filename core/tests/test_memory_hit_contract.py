"""记忆检索契约测试：两条检索路径返回的字段必须完全一致。

运行：cd core && .venv\\Scripts\\python.exe tests\\test_memory_hit_contract.py
不访问网络、不写真实 data/pet.db（使用临时库）。
"""

import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["PET_DATA_DIR"] = tempfile.mkdtemp(prefix="memory_hit_")
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

from services import context  # noqa: E402
from services.memory_hit import MEMORY_HIT_KEYS, make_hit  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f" | {extra}" if extra else ""))
    if not cond:
        failures.append(name)


# ---- 1. make_hit 归一化 ----
h = make_hit(memory_id="m1", content="c", source="s",
             source_quote=None, pad_p=None, is_valid=1)
check("make_hit 补齐六个键", set(h) == set(MEMORY_HIT_KEYS), str(sorted(h)))
check("make_hit None 归一", h["source_quote"] == "" and h["pad_p"] == 0.0)

# ---- 2. SQLite 路径：整行进来，只许六个键出去 ----
FAKE_ROW = {
    "memory_id": "m1", "content": "用户养了一只猫", "embedding": b"\x00\x01",
    "create_time": "2026-01-01", "last_access_time": "2026-01-01",
    "weight": 1.0, "tag": "", "session_id": "s1", "source": "auto_extract",
    "version": 1, "is_valid": 1, "pad_p": 0.4, "pad_a": 0.1,
    "fact_type": "episode", "predicate": "", "source_message_id": "msg1",
    "source_quote": "我家有只猫叫团子", "confidence": 0.9, "valid_from": None,
    "valid_to": None, "superseded_by": None, "status": "active",
    "extractor_version": "v1",
}

with patch.object(context.vector_store, "ensure_synced", lambda: None), \
     patch.object(context.vector_store, "search",
                  lambda query, k=10, session_id=None: [{"memory_id": "m1"}]), \
     patch.object(context.db, "get_memory", lambda mid: dict(FAKE_ROW)), \
     patch.object(context.db, "get_agent_state", lambda: {"pad_p": 0.0}):
    sqlite_hits = context._search_sqlite("猫", "s1")

check("SQLite 路径有结果", len(sqlite_hits) == 1)
check("SQLite 路径字段合规", set(sqlite_hits[0]) == set(MEMORY_HIT_KEYS),
      str(sorted(sqlite_hits[0])))
check("SQLite 路径带引句", sqlite_hits[0]["source_quote"] == "我家有只猫叫团子")
check("SQLite 路径不带 embedding", "embedding" not in sqlite_hits[0])

# ---- 3. 小说路径：没有引句就显式给空串 ----
FAKE_QDRANT = [
    {"memory_id": "n1", "text": "她第一次见到雪", "source_work": "雪国",
     "pad": [0.2, 0.0, 0.0]},
]

with patch.object(context, "get_active_novel",
                  lambda: {"source_work": "雪国", "character": "叶子"}), \
     patch.object(context.db, "get_agent_state",
                  lambda: {"pad_p": 0.0, "pad_a": 0.0, "pad_d": 0.0}), \
     patch.object(context.qdrant_manager, "search_memory",
                  lambda **kw: FAKE_QDRANT):
    novel_hits = context._search_novel_memories("雪", 5)

check("小说路径有结果", len(novel_hits) == 1)
check("小说路径字段合规", set(novel_hits[0]) == set(MEMORY_HIT_KEYS),
      str(sorted(novel_hits[0])))
check("小说路径引句显式为空", novel_hits[0]["source_quote"] == "")
check("小说路径来源带书名", novel_hits[0]["source"] == "novel:雪国")

# ---- 4. 两条路径字段集合一致 ----
check("两条路径字段一致", set(sqlite_hits[0]) == set(novel_hits[0]))

if failures:
    print(f"\n{len(failures)} 项 FAIL")
    sys.exit(1)
print("\n全部通过")
