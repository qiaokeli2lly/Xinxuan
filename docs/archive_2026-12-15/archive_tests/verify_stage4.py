import os
import subprocess
import sys
import time

import db

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def main() -> int:
    db.init_db()

    # 1. 三张新表存在
    conn = db.get_conn()
    try:
        tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()
    check("三张新表存在",
          {"sessions", "memories", "messages"} <= tables,
          f"tables={sorted(tables)}")

    # 2. sessions 表可写可读回
    sid2 = db.create_session(title="verify: 读写测试")
    s = db.get_session(sid2)
    check("sessions 表可写可读回",
          s is not None and s["title"] == "verify: 读写测试")

    # 3. 阶段三的两张表仍在
    check("阶段三两张表仍在",
          {"agent_identity_nodes", "user_profile"} <= tables)

    # 4. 阶段三函数仍可调用
    try:
        top = db.get_identity_top(3)
        ok4 = len(top) == 3
        detail4 = f"returned={len(top)}"
    except Exception as e:
        ok4, detail4 = False, repr(e)
    check("get_identity_top(3) 正常", ok4, detail4)

    # 5. create_session + get_session 往返一致
    sid5 = db.create_session(title="verify: 往返一致")
    s5 = db.get_session(sid5)
    check("create_session + get_session 往返一致",
          s5 is not None and s5["session_id"] == sid5
          and s5["status"] == "active" and s5["created_at"] == s5["last_active_at"])

    # 6. add_message 的 role 非法时抛 ValueError
    try:
        db.add_message(sid5, "hacker", "x")
        ok6 = False
    except ValueError:
        ok6 = True
    except Exception:
        ok6 = False
    check("非法 role 抛 ValueError", ok6)

    # 7. add_message 后 list_messages 升序取回
    db.add_message(sid5, "user", "第一条")
    time.sleep(0.01)
    db.add_message(sid5, "assistant", "第二条")
    msgs = db.list_messages(sid5, order="asc")
    contents = [m["content"] for m in msgs]
    check("list_messages 按升序取回",
          contents == ["第一条", "第二条"], f"contents={contents}")

    # 8. add_memory：session_id=None 与指定 id 均可写入；list_memories 严格匹配
    sid8 = db.create_session(title="verify: 记忆作用域")
    m_sess = db.add_memory("会话记忆", session_id=sid8)
    m_global = db.add_memory("全局记忆", session_id=None)
    lm = db.list_memories(session_id=sid8)
    check("list_memories(session_id) 严格匹配",
          len(lm) == 1 and lm[0]["memory_id"] == m_sess
          and db.get_memory(m_global)["session_id"] is None,
          f"returned={[m['memory_id'] for m in lm]}")

    # 9. invalidate_memory 的可见性
    db.invalidate_memory(m_sess)
    ids_valid = [m["memory_id"] for m in db.list_memories(session_id=sid8)]
    ids_all = [m["memory_id"]
               for m in db.list_memories(session_id=sid8, include_invalid=True)]
    check("invalidate_memory 后 include_invalid 控制可见性",
          m_sess not in ids_valid and m_sess in ids_all)

    # 10. touch_session 后 last_active_at 变大
    before = db.get_session(sid5)["last_active_at"]
    time.sleep(0.01)
    db.touch_session(sid5)
    after = db.get_session(sid5)["last_active_at"]
    check("touch_session 后 last_active_at 变大", after > before,
          f"{before} -> {after}")

    # 11. list_messages_by_range 按时间范围过滤
    sid11 = db.create_session(title="verify: 时间范围")
    t0 = db._now()
    time.sleep(0.01)
    db.add_message(sid11, "user", "范围内的消息")
    time.sleep(0.01)
    t1 = db._now()
    in_range = db.list_messages_by_range(sid11, t0, t1)
    out_range = db.list_messages_by_range(sid11, "2000-01-01", "2000-12-31")
    check("list_messages_by_range 按时间范围过滤",
          len(in_range) == 1 and len(out_range) == 0,
          f"in={len(in_range)}, out={len(out_range)}")

    # 12. seed_stage4.py 重复跑不重复写入
    seed_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "seed_stage4.py")
    subprocess.run([sys.executable, seed_path], check=True,
                   capture_output=True, text=True)
    conn = db.get_conn()
    try:
        c1 = conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE title = '阶段四演示'"
        ).fetchone()["c"]
    finally:
        conn.close()
    r2 = subprocess.run([sys.executable, seed_path], check=True,
                        capture_output=True, text=True)
    conn = db.get_conn()
    try:
        c2 = conn.execute(
            "SELECT COUNT(*) AS c FROM sessions WHERE title = '阶段四演示'"
        ).fetchone()["c"]
    finally:
        conn.close()
    check("seed_stage4.py 重复跑不重复写入", c1 == c2 == 1,
          f"count={c2} | 第二次输出: {r2.stdout.strip()}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
