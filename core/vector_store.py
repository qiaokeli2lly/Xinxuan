import array
import json
import os
import sys
import types

# simplevecdb 2.1.0 的 __init__ 无条件 import langchain/llama_index 集成，
# Windows + Python 3.14 装不上带完整依赖的新版，这里用桩模块跳过可选集成。
def _stub_optional_integrations() -> None:
    stubs = {
        "simplevecdb.integrations.langchain": "SimpleVecDBVectorStore",
        "simplevecdb.integrations.llamaindex": "SimpleVecDBLlamaStore",
    }
    for name, attr in stubs.items():
        if name not in sys.modules:
            mod = types.ModuleType(name)
            setattr(mod, attr, object)
            sys.modules[name] = mod


_stub_optional_integrations()
from simplevecdb import VectorDB  # noqa: E402

try:
    from . import db, embedder
    from .config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import db
    import embedder

_INDEX_PATH = os.path.join(settings.pet_data_dir, "vectors.db")
_COLLECTION = "memories"
_ITEMS_TABLE = f"items_{_COLLECTION}"

_vdb: VectorDB | None = None
_col = None


def _collection():
    global _vdb, _col
    if _col is None:
        os.makedirs(settings.pet_data_dir, exist_ok=True)
        _vdb = VectorDB(_INDEX_PATH)
        _col = _vdb.collection(_COLLECTION)
    return _col


def _indexed_memory_ids() -> set[str]:
    """从 simplevecdb 内部 items 表枚举现有 memory_id。"""
    ids: set[str] = set()
    for (meta_json,) in _collection().conn.execute(
        f"SELECT metadata FROM {_ITEMS_TABLE}"
    ):
        if not meta_json:
            continue
        mid = (json.loads(meta_json) or {}).get("memory_id")
        if mid:
            ids.add(mid)
    return ids


def index_memory(memory_id: str, content: str, session_id: str | None) -> None:
    """幂等：已存在则先删后插；向量同时双写进 SQL memories.embedding 兜底。"""
    emb = embedder.get_embedder().encode(content)
    col = _collection()
    col.remove_texts(filter={"memory_id": memory_id})
    col.add_texts(
        texts=[content],
        embeddings=[emb],
        metadatas=[{"memory_id": memory_id, "session_id": session_id}],
    )
    db.set_memory_embedding(memory_id, array.array("f", emb).tobytes())


def remove_from_index(memory_id: str) -> None:
    _collection().remove_texts(filter={"memory_id": memory_id})


def _sql_fallback(k: int, session_id: str | None) -> list[dict]:
    if session_id is None:
        rows = db.list_memories(limit=k)
    else:
        rows = db.list_memories(session_id=session_id, limit=k)
    return [{"memory_id": r["memory_id"], "score": 0.0} for r in rows]


def search(query: str, k: int = 5, session_id: str | None = None) -> list[dict]:
    """向量检索；simplevecdb 返回的是余弦距离，统一转成相似度（越大越像）。"""
    try:
        qemb = embedder.get_embedder().encode(query)
        hits = _collection().similarity_search(qemb, k=max(k * 4, 50))
        out: list[dict] = []
        for doc, dist in hits:
            meta = doc.metadata or {}
            if session_id is not None and meta.get("session_id") not in (
                None,
                session_id,
            ):
                continue
            mid = meta.get("memory_id")
            if mid:
                out.append({"memory_id": mid, "score": 1.0 - float(dist)})
        out.sort(key=lambda h: h["score"], reverse=True)
        return out[:k]
    except Exception:
        print("[vector_store] fallback to SQL", file=sys.stderr)
        return _sql_fallback(k, session_id)


def ensure_synced() -> None:
    """增量同步 memories 表与向量索引，幂等；失败不抛给上层。"""
    try:
        rows = db.list_memories(include_invalid=True, limit=100000)
        valid = {m["memory_id"]: m for m in rows if m["is_valid"] == 1}
        indexed = _indexed_memory_ids()
        for mid, m in valid.items():
            if mid not in indexed:
                index_memory(mid, m["content"], m["session_id"])
        for mid in indexed - set(valid):
            remove_from_index(mid)
    except Exception:
        print("[vector_store] ensure_synced failed, skipped", file=sys.stderr)


def rebuild() -> None:
    """清空索引，全量重建（调试用）。"""
    for mid in list(_indexed_memory_ids()):
        remove_from_index(mid)
    rows = db.list_memories(limit=100000)
    for m in rows:
        if m["is_valid"] == 1:
            index_memory(m["memory_id"], m["content"], m["session_id"])