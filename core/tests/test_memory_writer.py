"""记忆写入闭环回归测试（不依赖真实大模型）。

覆盖：
- quote 必须能在用户原话中找到，助手说的内容不能当事实；
- 一轮对话抽取后写 memories / user_profile / memory_ledger；
- 同一事实第二轮不重复写；
- 画像短句语义去重。

运行：cd core && .venv\\Scripts\\python.exe tests\test_memory_writer.py
"""

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from services import memory_writer  # noqa: E402
from routers import memory_router  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


USER_TEXT = "我最近从北京搬到石家庄了，现在在做软件开发，周末喜欢猫。"
ASSISTANT_TEXT = "你养了一只叫团子的狗，真可爱。"  # 助手说的不能成为事实


async def fake_extract(user_text: str, assistant_text: str) -> list[dict]:
    return [
        {"type": "event", "content": "用户最近从北京搬到石家庄",
         "quote": "从北京搬到石家庄", "confidence": 0.9},
        {"type": "identity", "predicate": "job",
         "content": "用户从事软件开发工作",
         "quote": "现在在做软件开发", "confidence": 0.9},
        {"type": "preference", "content": "用户喜欢猫",
         "quote": "周末喜欢猫", "confidence": 0.9},
        # 同一轮重复候选，应在写 profile 时被去重
        {"type": "preference", "content": "用户喜欢猫",
         "quote": "周末喜欢猫", "confidence": 0.9},
    ]


async def fake_city_shijiazhuang(user_text: str, assistant_text: str) -> list[dict]:
    return [{"type": "identity", "predicate": "city",
             "content": "用户住在石家庄", "quote": "住在石家庄",
             "confidence": 0.9}]


async def fake_city_tianjin(user_text: str, assistant_text: str) -> list[dict]:
    return [{"type": "identity", "predicate": "city",
             "content": "用户住在天津", "quote": "搬到天津",
             "confidence": 0.9}]


async def main() -> None:
    tmp = os.path.join(tempfile.gettempdir(), "xinxuan_memory_writer_test.db")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + suffix)
        except OSError:
            pass
    db.DB_PATH = tmp
    db.init_db()
    db.create_save("玄宝", model_name="薇薇安")
    memory_writer.vector_store.index_memory = lambda *a, **k: None

    # quote 校验：助手说的“狗”不在用户原话里，必须拒绝
    bad = {"type": "relationship", "content": "用户养了一只叫团子的狗",
           "quote": "你养了一只叫团子的狗", "confidence": 0.9}
    check("拒绝助手原话作为事实", memory_writer._validate_fact(bad, USER_TEXT) is None)
    good = {"type": "identity", "content": "用户从事软件开发工作",
            "quote": "现在在做软件开发", "confidence": 0.9}
    check("接受用户原话中的事实", memory_writer._validate_fact(good, USER_TEXT) is not None)
    check("识别手机号等敏感信息",
          memory_writer._is_sensitive("我的手机号是13800138000") is True)

    memory_writer._extract_facts = fake_extract
    first = await memory_writer.write_turn(
        "sess_test", USER_TEXT, ASSISTANT_TEXT, "msg_test_1")
    check("第一轮写入成功", first.get("ok") is True and len(first.get("written", [])) == 3)

    second = await memory_writer.write_turn(
        "sess_test", USER_TEXT, ASSISTANT_TEXT, "msg_test_1")
    check("第二轮全部跳过", second.get("ok") is True and len(second.get("written", [])) == 0)
    check("第二轮 4 条候选全部跳过", len(second.get("skipped", [])) == 4)

    conn = db.get_conn()
    try:
        mem_count = conn.execute(
            "SELECT COUNT(*) FROM memories WHERE source='auto_extract'").fetchone()[0]
        profile_count = conn.execute(
            "SELECT COUNT(*) FROM user_profile WHERE source LIKE 'auto_extract%'").fetchone()[0]
        ledger_count = conn.execute("SELECT COUNT(*) FROM memory_ledger").fetchone()[0]
        emb_len = conn.execute(
            "SELECT LENGTH(embedding) FROM memories WHERE source='auto_extract'"
        ).fetchone()[0]
        mem_source = conn.execute(
            "SELECT source_message_id, source_quote, fact_type, confidence FROM memories"
            " WHERE source='auto_extract'").fetchone()
        profile_source = conn.execute(
            "SELECT source_message_id, source_quote FROM user_profile"
            " WHERE source LIKE 'auto_extract%' LIMIT 1").fetchone()
        ledger_source = conn.execute(
            "SELECT changes_json FROM memory_ledger ORDER BY create_time LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()

    check("只写一条事件记忆", mem_count == 1)
    check("只写两条画像事实", profile_count == 2)
    check("每轮抽取都留台账", ledger_count == 2)
    check("记忆带 SQL 向量兜底", emb_len and emb_len > 0)
    check("记忆能指回原消息", mem_source["source_message_id"] == "msg_test_1")
    check("记忆保存原文引句", mem_source["source_quote"])
    check("记忆保存事实类型与置信度",
          mem_source["fact_type"] == "event" and mem_source["confidence"] > 0)
    check("画像能指回原消息", profile_source["source_message_id"] == "msg_test_1")
    check("台账记录原消息", "msg_test_1" in ledger_source)

    # 单值槽位：城市从石家庄→天津，旧画像必须失效而不是并排保留
    memory_writer._extract_facts = fake_city_shijiazhuang
    city1 = await memory_writer.write_turn(
        "sess_test", "我现在住在石家庄，工作也在那边。", "石家庄挺好的。",
        "msg_city_1")
    check("写入第一座城市", city1.get("ok") is True and len(city1.get("written", [])) == 1)

    memory_writer._extract_facts = fake_city_tianjin
    city2 = await memory_writer.write_turn(
        "sess_test", "我搬到天津了，这里挺好的。", "天津离北京近。",
        "msg_city_2")
    check("写入第二座城市", city2.get("ok") is True and len(city2.get("written", [])) == 1)
    check("新城市让旧城市失效",
          len(city2["written"][0].get("superseded", [])) == 1)

    conn = db.get_conn()
    try:
        city_rows = [dict(r) for r in conn.execute(
            "SELECT fact_id, content, predicate, status, is_valid, superseded_by"
            " FROM user_profile WHERE predicate='city' ORDER BY valid_from, rowid"
        ).fetchall()]
        audit_count = conn.execute(
            "SELECT COUNT(*) FROM audit_log"
            " WHERE action='supersede_profile_fact'").fetchone()[0]
    finally:
        conn.close()

    check("城市槽位只保留一条有效事实",
          sum(1 for r in city_rows if r["status"] == "active") == 1)
    check("旧城市保留历史但标记 expired",
          any(r["content"] == "用户住在石家庄" and r["status"] == "expired"
              for r in city_rows))
    new_city_id = city2["written"][0].get("profile_fact_id")
    check("旧城市指向替代它的新事实",
          any(r["content"] == "用户住在石家庄"
              and r["superseded_by"] == new_city_id for r in city_rows))
    check("旧城市失效写审计", audit_count >= 1)

    facts_all = memory_router.memory_facts(include_expired=True)
    facts_active = memory_router.memory_facts(include_expired=False)
    check("事实面板能返回过期历史",
          facts_all["counts"]["expired"] >= 1
          and any(i["status"] == "expired" for i in facts_all["items"]))
    check("事实面板默认只返回 active",
          all(i["status"] == "active" for i in facts_active["items"]))
    check("事实面板带原文引句与来源",
          any(i["source_quote"] for i in facts_active["items"]))

    target = next(i for i in facts_active["items"] if i["kind"] == "profile")
    deleted = memory_router.memory_fact_delete(memory_router.FactDeleteRequest(
        kind="profile", fact_id=target["fact_id"], confirm=True,
        reason="test_delete"))
    check("删除单条事实返回 deleted", deleted.get("deleted") is True)
    facts_after = memory_router.memory_facts(include_expired=True)
    check("删除后事实不再出现",
          all(i["fact_id"] != target["fact_id"] for i in facts_after["items"]))

    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + suffix)
        except OSError:
            pass
    print("\nFAILURES:", failures)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    asyncio.run(main())
