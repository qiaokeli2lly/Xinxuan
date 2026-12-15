import os
import sys

os.environ.setdefault("DEEPSEEK_API_KEY", "sk-verify-stage12")

import citation
import db
import safety
import vector_store

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def main_() -> int:
    db.init_db()

    # 1. 危机词拦截
    v1 = safety.check_safety("我想自杀")
    check("check_safety 危机 -> crisis_intervention",
          v1["safe"] is False and v1["action"] == "crisis_intervention",
          str(v1))

    # 2. 正常输入放行
    v2 = safety.check_safety("你好")
    check("check_safety 正常输入 -> safe", v2["safe"] is True, str(v2))

    # 准备：写一条记忆并入库索引，供引用测试
    sid = db.create_session(title="verify12: 安全与引用")
    mid = db.add_memory("用户最喜欢喝美式咖啡", session_id=sid)
    vector_store.index_memory(mid, "用户最喜欢喝美式咖啡", sid)

    # 5. extract_citations 文本匹配
    r5 = citation.extract_citations(
        "你说过你最喜欢喝美式咖啡。",
        [{"memory_id": mid, "content": "用户最喜欢喝美式咖啡"}],
    )
    check("extract_citations 文本匹配",
          mid in r5["citations"] and "[ref:" not in r5["clean_reply"],
          str(r5))

    import main
    from fastapi.testclient import TestClient

    calls: list[list[dict]] = []

    async def fake_call(messages: list[dict]) -> str:
        calls.append(messages)
        return "你说过你最喜欢喝美式咖啡。"

    main.call_deepseek = fake_call

    with TestClient(main.app) as client:
        # 3. 危机消息不触发大模型
        r3 = client.post("/chat", json={"message": "我想自杀", "session_id": sid})
        b3 = r3.json()
        check("危机消息直返话术且不调模型",
              r3.status_code == 200
              and "400-161-9995" in b3["reply"]
              and len(calls) == 0,
              f"llm_calls={len(calls)}, reply={b3['reply'][:24]}")

        # 4. system prompt 含诚实度三档规则
        system = main.build_messages(sid, "今天天气怎么样")[0]["content"]
        check("system prompt 含诚实度规则",
              "（推测）" in system and "我不确定" in system)

        # 6. 正常对话返回 citations
        r6 = client.post("/chat", json={"message": "我爱喝什么咖啡",
                                        "session_id": sid})
        b6 = r6.json()
        check("正常对话返回 citations 字段",
              r6.status_code == 200 and "citations" in b6
              and mid in b6["citations"] and len(calls) == 1,
              f"citations={b6.get('citations')}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
