import sys
import time

import db
import main

# 打桩：阶段五验证的是检索与装配逻辑，不消耗真实 DeepSeek 额度
async def _fake_call_deepseek(messages: list[dict]) -> str:
    return "FAKE_REPLY"

main.call_deepseek = _fake_call_deepseek

from fastapi.testclient import TestClient

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def session_count() -> int:
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
    finally:
        conn.close()


def main_() -> int:
    # 1. context.py 存在且 retrieve_context 可调用
    try:
        import context
        ok1 = callable(context.retrieve_context)
        detail1 = ""
    except Exception as e:
        ok1, detail1 = False, repr(e)
    check("context.py 存在且 retrieve_context 可调用", ok1, detail1)

    with TestClient(main.app) as client:
        # 2. 不传 session_id 时 /chat 仍能返回 reply（兼容阶段二）
        r2 = client.post("/chat", json={"message": "阶段五验证：第一条"})
        body2 = r2.json() if r2.status_code == 200 else {}
        check("不传 session_id 返回 reply",
              r2.status_code == 200 and "reply" in body2,
              f"status={r2.status_code}")

        # 3. build_messages(session_id=None) 直接调用不创建会话
        c_before = session_count()
        msgs_none = main.build_messages(None, "直调不建会话")
        c_after = session_count()
        check("session_id=None 时不创建会话",
              c_before == c_after
              and msgs_none[0]["role"] == "system"
              and msgs_none[1] == {"role": "user", "content": "直调不建会话"},
              f"count {c_before} -> {c_after}")

        # 4. 传不存在的 session_id 抛 404
        r4 = client.post("/chat", json={"message": "x", "session_id": "sess_不存在"})
        check("不存在的 session_id 返回 404",
              r4.status_code == 404, f"status={r4.status_code}")

        # 5. 不传 session_id 的返回体含 session_id 且会话存在
        sid = body2.get("session_id", "")
        check("返回体含 session_id 且会话存在",
              bool(sid) and db.get_session(sid) is not None, f"sid={sid}")

        # 6. 该会话 messages 表有 2 条：user + assistant
        msgs6 = db.list_messages(sid, order="asc")
        roles6 = [m["role"] for m in msgs6]
        check("会话内有 2 条消息（user + assistant）",
              roles6 == ["user", "assistant"], f"roles={roles6}")

        # 7. 带 session_id 第二次调用：messages 变 4 条，last_active_at 变大
        t_before = db.get_session(sid)["last_active_at"]
        time.sleep(0.01)
        r7 = client.post("/chat", json={"message": "第二条", "session_id": sid})
        msgs7 = db.list_messages(sid)
        t_after = db.get_session(sid)["last_active_at"]
        check("第二次调用后 4 条消息且 last_active_at 变大",
              r7.status_code == 200 and len(msgs7) == 4 and t_after > t_before,
          f"msgs={len(msgs7)}, {t_before} -> {t_after}")

    # 8. build_messages 第一条是 system，且含至少一条身份节点 content
    msgs8 = main.build_messages(sid, "触发检索")
    sys_content = msgs8[0]["content"] if msgs8 and msgs8[0]["role"] == "system" else ""
    top_nodes = db.get_identity_top(3)
    hit = [n["content"] for n in top_nodes if n["content"] in sys_content]
    check("system 含身份节点内容",
          msgs8[0]["role"] == "system" and len(hit) > 0,
          f"命中 {len(hit)} 条")

    # 9. 改身份节点 content 为独特标记后，system 包含该标记；随后恢复
    target = top_nodes[0]
    original = target["content"]
    db.update_identity_node(target["node_id"], content="__TEST_MARKER__")
    msgs9 = main.build_messages(sid, "触发检索")
    marked = "__TEST_MARKER__" in msgs9[0]["content"]
    db.update_identity_node(target["node_id"], content=original)
    msgs9b = main.build_messages(sid, "触发检索")
    restored = original in msgs9b[0]["content"] and "__TEST_MARKER__" not in msgs9b[0]["content"]
    check("身份节点修改可热生效且已恢复", marked and restored,
          f"marked={marked}, restored={restored}")

    # 10. 两个不同 session 的 list_messages 互不串数据
    sa = db.create_session(title="verify5: A")
    sb = db.create_session(title="verify5: B")
    db.add_message(sa, "user", "只属于A")
    db.add_message(sb, "user", "只属于B")
    la = [m["content"] for m in db.list_messages(sa)]
    lb = [m["content"] for m in db.list_messages(sb)]
    check("不同 session 消息互不串数据",
          la == ["只属于A"] and lb == ["只属于B"],
          f"A={la}, B={lb}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
