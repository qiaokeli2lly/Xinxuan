"""记忆向量检索：向量直接存 SQLite（memories.embedding），检索时精确计算余弦相似度。

为什么不用独立的向量索引（simplevecdb 等）：
- 单用户本地库只有几千条记忆，numpy 精确点积毫秒级，而且天然「先按会话过滤、再排序」，
  不会出现“别的会话的记忆挤占候选、本会话反而漏召回”的后过滤问题；
- 只有一份数据（SQLite），不存在“记忆表与向量索引双写不一致、每次全表扫描补同步”的问题；
- 记忆作废/删除只改 is_valid，检索 SQL 里 `is_valid = 1` 直接排除，不需要再维护第二套索引。

对外接口保持不变：index_memory / remove_from_index / ensure_synced / search / rebuild。
embedding 存的是 bge 归一化向量，点积即余弦相似度（越大越像）。
"""

from __future__ import annotations

import array
import sys
import threading

import numpy as np

import db, embedder, metrics

# 进程内同步状态：
#   _synced=True 表示已经检查过一遍“有效但缺向量”的记忆；写路径失败时调用 mark_dirty() 让它重查。
#   写路径（memory_writer / conflict）正常都会顺手写入向量，所以补算通常一次查询（0 行）就结束。
_synced = False
_sync_lock = threading.Lock()


def mark_dirty() -> None:
    """标记向量数据可能有缺口（写向量失败时调用），下次检索前会重查一次补算。"""
    global _synced
    _synced = False


def index_memory(memory_id: str, content: str, session_id: str | None = None) -> None:
    """计算并写入一条记忆的向量（写进 memories.embedding，检索直接读它）。

    session_id 参数仅为兼容旧调用保留：会话过滤在检索时按行上的 session_id 做。
    """
    emb = embedder.get_embedder().encode(content)
    db.set_memory_embedding(memory_id, array.array("f", emb).tobytes())


def remove_from_index(memory_id: str) -> None:
    """兼容旧调用：现在只有一份存储，记忆失效/删除后检索会自动排除，无需额外清理。"""


def _sql_fallback(k: int, session_id: str | None) -> list[dict]:
    """向量检索不可用时的退路：按时间取最近 k 条有效记忆（只查 ID，不读正文与向量）。"""
    ids = db.list_recent_memory_ids(session_id=session_id, limit=k)
    return [{"memory_id": mid, "score": 0.0} for mid in ids]


def search(query: str, k: int = 5, session_id: str | None = None) -> list[dict]:
    """精确余弦检索：SQL 先按会话过滤出有效记忆的向量，再在进程内点积排序取前 k。"""
    try:
        q = np.asarray(embedder.get_embedder().encode(query), dtype=np.float32)
        rows = db.list_memory_vectors(session_id)
        expected_bytes = q.nbytes
        ids: list[str] = []
        vecs: list[np.ndarray] = []
        for r in rows:
            blob = r.get("embedding")
            if not blob or len(blob) != expected_bytes:
                continue  # 没有向量，或维度不符（换过模型的历史遗留）直接跳过
            ids.append(r["memory_id"])
            vecs.append(np.frombuffer(blob, dtype=np.float32))
        if not ids:
            return []
        scores = np.stack(vecs) @ q
        top = np.argsort(-scores)[:k]
        return [{"memory_id": ids[i], "score": float(scores[i])} for i in top]
    except Exception as e:
        metrics.inc("vector_fallback_sql")
        print(f"[vector_store] 向量检索失败，退回按时间取最近记忆: {e}", file=sys.stderr)
        return _sql_fallback(k, session_id)


def ensure_synced() -> None:
    """补齐“有效但没有向量”的记忆（只在写路径失败后才会有；正常情况下零开销）。

    失败不抛给上层：计数 + 打日志，下次检索再试。
    """
    global _synced
    if _synced:
        return
    if not _sync_lock.acquire(blocking=False):
        return  # 另一个线程正在补算，本次跳过即可
    try:
        rows = db.list_memories_missing_embedding()
        for r in rows:
            emb = embedder.get_embedder().encode(r["content"])
            db.set_memory_embedding(r["memory_id"], array.array("f", emb).tobytes())
        if rows:
            print(f"[vector_store] 已补算 {len(rows)} 条缺失的记忆向量")
        _synced = True
    except Exception as e:
        metrics.inc("vector_sync_failures")
        print(f"[vector_store] 补齐记忆向量失败，下次检索再试: {e}", file=sys.stderr)
    finally:
        _sync_lock.release()


def rebuild() -> None:
    """全量重算有效记忆的向量（换 embedding 模型或调试时用）。"""
    rows = db.list_memories(limit=100000)
    for m in rows:
        if m["is_valid"] == 1:
            index_memory(m["memory_id"], m["content"], m.get("session_id"))
    mark_dirty()
