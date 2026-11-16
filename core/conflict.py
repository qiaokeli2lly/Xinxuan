import numpy as np

try:
    from . import db, embedder, vector_store
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import embedder
    import vector_store

_VALID_TYPES = ("temporal", "user_correction", "contextual")


def _candidates(session_id: str | None) -> list[dict]:
    """session_id 为 None 取全部；指定时取该会话 + 全局（session_id 为 NULL）。"""
    if session_id is None:
        return db.list_memories(limit=100000)
    sess = db.list_memories(session_id=session_id, limit=200)
    seen = {m["memory_id"] for m in sess}
    globs = [m for m in db.list_memories(limit=100000)
             if m["session_id"] is None and m["memory_id"] not in seen]
    return sess + globs


def detect_potential_conflicts(content: str, session_id: str | None = None,
                               threshold: float = 0.85) -> list[dict]:
    """纯检测，不写库。返回按相似度降序的冲突候选。"""
    new_emb = np.array(embedder.encode(content), dtype=np.float32)
    norm_new = np.linalg.norm(new_emb)
    out = []
    for m in _candidates(session_id):
        if not m.get("embedding"):
            continue
        old = np.frombuffer(m["embedding"], dtype=np.float32)
        denom = norm_new * np.linalg.norm(old)
        if denom == 0:
            continue
        sim = float(np.dot(new_emb, old) / denom)
        if sim >= threshold:
            out.append({"memory_id": m["memory_id"], "content": m["content"],
                        "similarity": sim})
    out.sort(key=lambda x: x["similarity"], reverse=True)
    return out


def _mark_invalid(memory_id: str) -> None:
    conn = db.get_conn()
    try:
        with conn:
            conn.execute(
                "UPDATE memories SET is_valid = 0, version = version + 1"
                " WHERE memory_id = ?",
                (memory_id,),
            )
    finally:
        conn.close()


def _append_tag(memory_id: str, tag_to_add: str) -> None:
    conn = db.get_conn()
    try:
        with conn:
            row = conn.execute(
                "SELECT tag FROM memories WHERE memory_id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                return
            tags = [t for t in row["tag"].split(",") if t]
            if tag_to_add not in tags:
                tags.append(tag_to_add)
            conn.execute(
                "UPDATE memories SET tag = ? WHERE memory_id = ?",
                (",".join(tags), memory_id),
            )
    finally:
        conn.close()


def _write_new(content: str, session_id: str | None, source: str,
               tag: str = "") -> str:
    # 记忆带上写入时的 PAD 心境快照
    state = db.get_agent_state()
    mid = db.add_memory(content=content, session_id=session_id,
                        source=source, tag=tag,
                        pad_p=float(state.get("pad_p") or 0.0),
                        pad_a=float(state.get("pad_a") or 0.0))
    vector_store.index_memory(mid, content, session_id)
    return mid


def write_memory_with_conflict_check(
        content: str, session_id: str | None = None,
        source: str = "user_explicit", conflict_type: str | None = None,
        conflict_reason: str = "") -> dict:
    conflicts = detect_potential_conflicts(content, session_id=session_id)

    if conflict_type is None:
        if not conflicts:
            mid = _write_new(content, session_id, source)
            return {"written": True, "memory_id": mid, "conflicts": []}
        return {
            "written": False,
            "conflicts": conflicts,
            "hint": "检测到相似记忆，需指定 conflict_type 之一："
                    "temporal / user_correction / contextual",
        }

    if conflict_type not in _VALID_TYPES:
        raise ValueError(f"conflict_type 必须是 {_VALID_TYPES} 之一")

    conflict_ids = [c["memory_id"] for c in conflicts]

    if conflict_type == "temporal":
        # 情况变化：旧条失效（不删、不写审计），写新条
        for mid in conflict_ids:
            _mark_invalid(mid)
        new_id = _write_new(content, session_id, source)
        return {"written": True, "memory_id": new_id,
                "resolved": conflict_ids, "type": "temporal"}

    if conflict_type == "user_correction":
        # 用户纠错：旧条失效并写审计，写新条
        for mid in conflict_ids:
            snap = db.get_memory(mid)
            _mark_invalid(mid)
            db.log_audit("user_correction", "memory", mid,
                         conflict_reason, before_snapshot=snap)
        new_id = _write_new(content, session_id, source)
        return {"written": True, "memory_id": new_id,
                "resolved": conflict_ids, "type": "user_correction"}

    # contextual：语境差异，两条都保留，用 tag 区分新旧
    for mid in conflict_ids:
        _append_tag(mid, "context:old")
    new_id = _write_new(content, session_id, source, tag="context:new")
    return {"written": True, "memory_id": new_id,
            "contextual": conflict_ids, "type": "contextual"}
