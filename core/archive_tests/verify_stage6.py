import math
import sys
import time

import db
import embedder
import vector_store

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def valid_memory_count() -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM memories WHERE is_valid = 1"
        ).fetchone()["c"]
    finally:
        conn.close()


def main_() -> int:
    # 1. encode 维度与归一化
    vec = embedder.encode("测试")
    dim = embedder.get_dim()
    norm = math.sqrt(sum(x * x for x in vec))
    check("encode 维度正确且 L2 归一化",
          len(vec) == dim and abs(norm - 1.0) < 1e-3,
          f"dim={dim}, |v|={norm:.6f}")

    # 2. ensure_synced 后索引与 memories 表一致
    vector_store.ensure_synced()
    n_valid = valid_memory_count()
    n_indexed = len(vector_store._indexed_memory_ids())
    check("ensure_synced 后索引数 == is_valid=1 行数",
          n_valid == n_indexed, f"valid={n_valid}, indexed={n_indexed}")

    # 3. 语义召回：不同词能召回
    sid3 = db.create_session(title="verify6: 语义召回")
    mid3 = db.add_memory("我吃不了辣", session_id=sid3)
    vector_store.ensure_synced()
    hits3 = vector_store.search("晚上吃火锅行吗", k=1, session_id=sid3)
    check("语义召回 top1 命中",
          bool(hits3) and hits3[0]["memory_id"] == mid3,
          f"top1={hits3[0] if hits3 else None}")

    # 4. session 过滤：只看本 session + 全局
    sa = db.create_session(title="verify6: A")
    sb = db.create_session(title="verify6: B")
    ma = db.add_memory("记忆属于会话A：猫叫年糕", session_id=sa)
    mb = db.add_memory("记忆属于会话B：狗叫火锅", session_id=sb)
    mg = db.add_memory("全局记忆：住在南方", session_id=None)
    vector_store.ensure_synced()
    hits4 = vector_store.search("宠物名字", k=10, session_id=sa)
    ids4 = {h["memory_id"] for h in hits4}
    check("search 按 session 过滤",
          mb not in ids4 and (ma in ids4 or mg in ids4),
          f"ids={sorted(ids4)}, mb={mb}")

    # 5. invalidate 后 ensure_synced 再 search 不再出现
    db.invalidate_memory(mb)
    vector_store.ensure_synced()
    hits5 = vector_store.search("狗叫火锅", k=10, session_id=sb)
    check("invalidate 后不再被召回",
          all(h["memory_id"] != mb for h in hits5))

    # 6. ensure_synced 幂等
    vector_store.ensure_synced()
    c1 = len(vector_store._indexed_memory_ids())
    vector_store.ensure_synced()
    c2 = len(vector_store._indexed_memory_ids())
    check("ensure_synced 幂等", c1 == c2, f"{c1} -> {c2}")

    # 7. 模拟旧数据（直接 SQL 插入，无向量），ensure_synced 补齐
    import uuid
    mid7 = f"mem_{uuid.uuid4().hex[:12]}"
    now = db._now()
    conn = db.get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO memories (memory_id, content, create_time,"
                " last_access_time, session_id) VALUES (?, ?, ?, ?, NULL)",
                (mid7, "旧数据：用户对花粉过敏", now, now),
            )
    finally:
        conn.close()
    vector_store.ensure_synced()
    hits7 = vector_store.search("过敏怎么办", k=10)
    check("旧数据被增量补齐并可召回",
          any(h["memory_id"] == mid7 for h in hits7))

    # 8. simplevecdb 故障时降级 SQL
    class _Broken:
        def similarity_search(self, *a, **kw):
            raise RuntimeError("模拟索引损坏")

    real_col = vector_store._col
    vector_store._col = _Broken()
    try:
        hits8 = vector_store.search("任意查询", k=3, session_id=sid3)
        ok8 = isinstance(hits8, list) and len(hits8) > 0
    except Exception:
        ok8 = False
    finally:
        vector_store._col = real_col
    check("simplevecdb 故障时降级 SQL", ok8, f"fallback returned {len(hits8)} 条")

    # 9. 端到端：/chat 两轮，第二轮 system 含“辣”相关记忆
    import main
    captured: list[list[dict]] = []

    async def _fake_call(messages):
        captured.append(messages)
        return "FAKE_REPLY"

    main.call_deepseek = _fake_call
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        r1 = client.post("/chat", json={"message": "我吃不了辣，记一下"})
        sid9 = r1.json().get("session_id", "")
        # 模拟后续阶段才会有的记忆抽取：把事实写入 memories
        db.add_memory("我吃不了辣", session_id=sid9)
        vector_store.ensure_synced()
        client.post("/chat",
                    json={"message": "晚上吃火锅行吗", "session_id": sid9})
    sys2 = captured[1][0]["content"] if len(captured) >= 2 else ""
    has_mem_section = "【相关记忆】" in sys2
    mem_tail = sys2.split("【相关记忆】")[-1] if has_mem_section else ""
    check("第二轮 system 的【相关记忆】含“辣”",
          has_mem_section and "辣" in mem_tail)

    # 10. retrieve_context 返回 4 个 key
    try:
        import context
        ctx = context.retrieve_context(sid9, "晚上吃火锅行吗")
        ok10 = set(ctx.keys()) == {
            "identity_nodes", "profile_facts", "recent_messages", "memories"}
    except Exception as e:
        ok10, ctx = False, repr(e)
    check("retrieve_context 返回 4 个 key", ok10,
          f"keys={sorted(ctx.keys()) if isinstance(ctx, dict) else ctx}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
