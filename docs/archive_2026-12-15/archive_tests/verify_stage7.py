import asyncio
import sys
from datetime import date, timedelta

import db
import last_summary
import scheduler
import summarizer

RESULTS: list[bool] = []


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
    # 打桩 LLM：固定返回 3 行摘要，不消耗真实 API
    summarizer._llm_summarize = (
        lambda text: "用户对花粉过敏\n用户不吃辣\n用户习惯早睡"
    )

    yesterday = (date.today() - timedelta(days=1)).isoformat()

    # 造数：新会话 + 3 条消息，create_time 改到昨天
    sid = db.create_session(title="verify7: 摘要")
    mids = [
        db.add_message(sid, "user", "我对花粉过敏"),
        db.add_message(sid, "assistant", "记下了。"),
        db.add_message(sid, "user", "还有，我不吃辣。"),
    ]
    conn = db.get_conn()
    try:
        with conn:
            for i, mid in enumerate(mids):
                conn.execute(
                    "UPDATE messages SET create_time = ? WHERE message_id = ?",
                    (f"{yesterday}T10:0{i}:00", mid),
                )
    finally:
        conn.close()

    msg_before = count("SELECT COUNT(*) AS c FROM messages"
                       " WHERE role IN ('user','assistant')")
    idn_before = count("SELECT COUNT(*) AS c FROM agent_identity_nodes")
    prof_before = count("SELECT COUNT(*) AS c FROM user_profile")

    # 1. app_state 可读可写
    orig = last_summary.get_last_summary_date()
    last_summary.set_last_summary_date("2099-01-01")
    ok1 = last_summary.get_last_summary_date() == "2099-01-01"
    last_summary.set_last_summary_date(orig if orig else yesterday)
    check("app_state 表存在且 get/set 往返", ok1)

    # 2. summarize_date 产出摘要
    r2 = summarizer.summarize_date(yesterday)
    check("summarize_date 产出摘要", r2["summaries_created"] > 0, str(r2))

    # 3. 重复调用幂等
    sum_before = count("SELECT COUNT(*) AS c FROM memories WHERE source='summary'")
    r3 = summarizer.summarize_date(yesterday)
    sum_after = count("SELECT COUNT(*) AS c FROM memories WHERE source='summary'")
    check("重复摘要幂等", r3["skipped_existing"] > 0 and sum_before == sum_after,
          f"skipped={r3['skipped_existing']}, count {sum_before} -> {sum_after}")

    # 4/5. 摘要记忆的 session_id / source / tag
    conn = db.get_conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM memories WHERE source = 'summary'"
            " AND substr(create_time, 1, 10) = ? AND session_id = ?",
            (yesterday, sid),
        )]
    finally:
        conn.close()
    check("摘要记忆 session_id 一致",
          len(rows) > 0 and all(r["session_id"] == sid for r in rows))
    check("摘要记忆 source/tag 正确",
          len(rows) > 0 and all(
              r["source"] == "summary" and r["tag"] == "daily_summary"
              for r in rows))

    # 6. 空日期不报错
    r6 = summarizer.summarize_date("2000-01-01")
    check("空消息日期 summaries_created=0", r6["summaries_created"] == 0, str(r6))

    # 7. messages 原文（user/assistant）条数不变；
    #    system_summary 行是阶段八新增的摘要产物，不计入
    msg_after = count("SELECT COUNT(*) AS c FROM messages"
                      " WHERE role IN ('user','assistant')")
    check("messages 原文未删", msg_before == msg_after,
          f"{msg_before} -> {msg_after}")

    # 8. 身份节点与画像行数不变
    check("identity/profile 行数不变",
          count("SELECT COUNT(*) AS c FROM agent_identity_nodes") == idn_before
          and count("SELECT COUNT(*) AS c FROM user_profile") == prof_before)

    # 9. scheduler 启停
    async def _sched_test() -> bool:
        s = scheduler.init_scheduler()
        running = s.running
        scheduler.shutdown_scheduler()
        return running and scheduler._scheduler is None
    check("scheduler init 后 running，shutdown 后清空", asyncio.run(_sched_test()))

    # 10. _startup_catchup 最多补 7 天
    import main
    calls = {"n": 0}
    real_get = last_summary.get_last_summary_date
    real_set = last_summary.set_last_summary_date
    real_sum = summarizer.summarize_date
    last_summary.get_last_summary_date = lambda: None
    last_summary.set_last_summary_date = lambda d: None
    summarizer.summarize_date = lambda d: (calls.__setitem__("n", calls["n"] + 1),
                                           {"date": d})[1]
    try:
        asyncio.run(main._startup_catchup())
    finally:
        last_summary.get_last_summary_date = real_get
        last_summary.set_last_summary_date = real_set
        summarizer.summarize_date = real_sum
    check("_startup_catchup 首次最多补 7 天", 0 < calls["n"] <= 7,
          f"calls={calls['n']}")

    # 11. 摘要记忆可被向量检索召回
    import vector_store
    mid11 = db.add_memory("摘要验证：用户讨厌香菜", session_id=sid,
                          source="summary", tag="daily_summary")
    vector_store.ensure_synced()
    hits11 = vector_store.search("香菜", k=10, session_id=sid)
    check("摘要记忆被 ensure_synced 纳入索引并可召回",
          any(h["memory_id"] == mid11 for h in hits11))

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
