import sys

import db
import summarizer

RESULTS: list[bool] = []
TARGET = "2026-10-15"  # 独立日期，避免与既有验证残留互相干扰


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def count(sql: str, params: tuple = ()) -> int:
    conn = db.get_conn()
    try:
        return conn.execute(sql, params).fetchone()["c"]
    finally:
        conn.close()


def main_() -> int:
    # 打桩 LLM：固定 3 行摘要，不消耗真实 API
    summarizer._llm_summarize = (
        lambda text: "用户喜欢喝美式咖啡\n用户周三晚上有球赛\n用户对花生过敏"
    )

    # 造数：新会话 + 3 条消息（user/assistant/user），create_time 归到 TARGET
    sid = db.create_session(title="verify8: 摘要消息")
    src_ids = [
        db.add_message(sid, "user", "我喜欢喝美式咖啡"),
        db.add_message(sid, "assistant", "记下了。"),
        db.add_message(sid, "user", "我周三晚上有球赛。"),
    ]
    conn = db.get_conn()
    try:
        with conn:
            for i, mid in enumerate(src_ids):
                conn.execute(
                    "UPDATE messages SET create_time = ? WHERE message_id = ?",
                    (f"{TARGET}T09:0{i}:00", mid),
                )
    finally:
        conn.close()

    # 3. summarize_date 成功一次后，messages 新增 1 条 system_summary
    msg_before = count("SELECT COUNT(*) AS c FROM messages")
    r = summarizer.summarize_date(TARGET)
    smids = [m["message_id"] for m in db.list_summary_messages(session_id=sid)]
    check("summarize_date 产出摘要记忆",
          r["summaries_created"] == 3 and len(smids) == 1, str(r))
    msg_after = count("SELECT COUNT(*) AS c FROM messages")
    check("messages 表新增 1 条 system_summary", msg_after - msg_before == 1,
          f"{msg_before} -> {msg_after}")
    smid = smids[0]

    # 1. get_message_by_id 能取回且 refs 已反序列化
    msg1 = db.get_message_by_id(smid)
    check("get_message_by_id 取回 system_summary",
          msg1 is not None and msg1["role"] == "system_summary"
          and isinstance(msg1["refs"], dict))

    # 2. list_summary_messages(session_id) 只返回该 session
    lst2 = db.list_summary_messages(session_id=sid)
    check("list_summary_messages 只含该 session",
          len(lst2) >= 1 and all(m["session_id"] == sid for m in lst2))

    # 4. 再跑一次同一天：幂等，messages 条数不变
    msg_before4 = count("SELECT COUNT(*) AS c FROM messages")
    r4 = summarizer.summarize_date(TARGET)
    msg_after4 = count("SELECT COUNT(*) AS c FROM messages")
    check("重复摘要幂等",
          r4["skipped_existing"] >= 1 and msg_before4 == msg_after4,
          f"skipped={r4['skipped_existing']}, messages {msg_before4} -> {msg_after4}")

    # 5. refs.memory_ids 数量 == 该 session 当日 source='summary' 记忆数
    refs = msg1["refs"]
    n_mem = count(
        "SELECT COUNT(*) AS c FROM memories WHERE source = 'summary'"
        " AND session_id = ? AND substr(create_time, 1, 10) = ?",
        (sid, TARGET))
    check("refs.memory_ids 与摘要记忆数量一致",
          len(refs.get("memory_ids", [])) == n_mem and n_mem == 3,
          f"refs={len(refs.get('memory_ids', []))}, db={n_mem}")

    # 6. refs.source_message_ids 数量 == 当日 user+assistant 消息总数
    n_src = count(
        "SELECT COUNT(*) AS c FROM messages WHERE session_id = ?"
        " AND role IN ('user','assistant')"
        " AND substr(create_time, 1, 10) = ?",
        (sid, TARGET))
    check("refs.source_message_ids 与原文消息数一致",
          len(refs.get("source_message_ids", [])) == n_src == 3,
          f"refs={len(refs.get('source_message_ids', []))}, db={n_src}")

    # 7-12 走 TestClient（先 import main，此时 LLM 已是桩，补跑也安全）
    import main
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        # 7. GET /summary/list?session_id 包含该条
        r7 = client.get("/summary/list", params={"session_id": sid})
        items7 = r7.json().get("items", [])
        check("GET /summary/list 包含该摘要",
              r7.status_code == 200 and any(i["message_id"] == smid
                                            for i in items7))

        # 8. GET /summary/{id} 展开引用
        r8 = client.get(f"/summary/{smid}")
        body8 = r8.json()
        got_src = [m["message_id"] for m in body8.get("source_messages", [])]
        check("GET /summary/{id} 展开 source_messages/summary_memories",
              r8.status_code == 200
              and sorted(got_src) == sorted(refs["source_message_ids"])
              and len(body8.get("summary_memories", [])) == 3,
              f"source_messages={len(got_src)}")

        # 9. POST invalidate 后每个 memory is_valid=0
        r9 = client.post(f"/summary/{smid}/invalidate")
        inv_ok = r9.status_code == 200
        for mid in refs["memory_ids"]:
            mem = db.get_memory(mid)
            inv_ok = inv_ok and mem is not None and mem["is_valid"] == 0
        check("POST invalidate 后摘要记忆全部 is_valid=0",
              inv_ok and r9.json().get("invalidated_count") == 3,
              str(r9.json()))

        # 11. 不存在的 id -> 404
        check("GET /summary/{不存在的id} 返回 404",
              client.get("/summary/msg_000000000000").status_code == 404)

        # 12. 非 system_summary 的 id -> 404
        check("GET /summary/{普通消息id} 返回 404",
              client.get(f"/summary/{src_ids[0]}").status_code == 404)

    # 10. build_messages 不含 system_summary
    msgs10 = main.build_messages(sid, "test")
    check("build_messages 过滤 system_summary",
          all(m["role"] != "system_summary" for m in msgs10),
          f"roles={[m['role'] for m in msgs10]}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
