"""摘要归档回归测试：按“未归档条数”触发，且每条摘要必须能指回原文。

运行：cd core && .venv\\Scripts\\python.exe tests\test_summary_archive.py
不访问网络、不写真实 data/pet.db（使用临时库）。
"""

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from services import scheduler  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f" | {extra}" if extra else ""))
    if not cond:
        failures.append(name)


def test_parser() -> None:
    msgs = [
        {"message_id": "m1", "role": "user", "content": "老大喜欢喝冰美式"},
        {"message_id": "m2", "role": "assistant", "content": "记住了"},
        {"message_id": "m3", "role": "user", "content": "以后叫我老大"},
    ]
    transcript, index_map = scheduler._number_messages(msgs)
    check("编号转录", transcript.count("\n") == 2)
    check("行号映射", index_map[2] == "m2")

    raw = (
        "- 老大喜欢喝冰美式 [1]\n"
        "- 老大要求以后称呼他为“老大” [3]\n"
        "- 没有编号的行必须丢弃\n"
        "- 越界编号不能要 [99]\n"
        "- 助手模型自带名字是薇薇安 [1]\n"
        "- 老大喜欢喝冰美式 [1]\n"
    )
    items = scheduler._parse_summary_lines(raw, index_map)
    check("合法行保留 2 条", len(items) == 2, str(items))
    check("无编号行丢弃", all("没有编号" not in i["text"] for i in items))
    check("越界编号丢弃", all("越界" not in i["text"] for i in items))
    check("模型资源名丢弃", all("模型自带" not in i["text"] for i in items))
    check("引用指回原文",
          items[0]["source_message_ids"] == ["m1"]
          and items[1]["source_message_ids"] == ["m3"])
    check("重复行去重", len({i["text"] for i in items}) == len(items))
    check("全无编号返回空", scheduler._parse_summary_lines("- 胡编乱造", index_map) == [])

    multi = scheduler._parse_summary_lines("- 多引用测试内容 [1][3]", index_map)
    check("连续引用组解析",
          bool(multi) and multi[0]["source_message_ids"] == ["m1", "m3"])


def test_trigger() -> None:
    session_id = "sess_unit_test"
    for i in range(60):
        db.add_message(session_id, "user" if i % 2 == 0 else "assistant",
                       f"第{i}条消息")

    async def fake_summary(transcript: str) -> str:
        return "- 测试摘要内容足够长 [1]"

    scheduler._summarize_transcript = fake_summary
    asyncio.run(scheduler.archive_session_messages(session_id))

    pending = [m for m in db.list_messages(session_id, limit=1000, include_archived=False)
               if m["role"] in ("user", "assistant")]
    summaries = db.list_summary_messages(session_id=session_id, limit=10)
    check("触发后只剩 20 条未归档", len(pending) == 20, str(len(pending)))
    check("生成 1 条摘要", len(summaries) == 1, str(len(summaries)))

    refs = summaries[0]["refs"]
    if isinstance(refs, str):
        refs = json.loads(refs or "{}")
    check("摘要带 40 条原文 id", len(refs.get("archived_message_ids", [])) == 40)
    check("逐条摘要带来源", len(refs.get("line_sources", [])) == 1
          and bool(refs["line_sources"][0]["source_message_ids"]))

    asyncio.run(scheduler.archive_session_messages(session_id))
    check("未超阈值不重复摘要",
          len(db.list_summary_messages(session_id=session_id, limit=10)) == 1)

    for i in range(60, 89):
        db.add_message(session_id, "user", f"补充{i}")
    asyncio.run(scheduler.archive_session_messages(session_id))
    check("49 条不触发",
          len(db.list_summary_messages(session_id=session_id, limit=10)) == 1)

    db.add_message(session_id, "user", "补充89")
    db.add_message(session_id, "user", "补充90")
    asyncio.run(scheduler.archive_session_messages(session_id))
    pending2 = [m for m in db.list_messages(session_id, limit=1000, include_archived=False)
                if m["role"] in ("user", "assistant")]
    check("超过阈值再次触发", len(pending2) == 20, str(len(pending2)))


def main() -> None:
    tmp = os.path.join(tempfile.gettempdir(), "xinxuan_archive_test.db")
    if os.path.exists(tmp):
        os.remove(tmp)
    db.DB_PATH = tmp
    db.init_db()
    try:
        test_parser()
        test_trigger()
    finally:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(tmp + suffix)
            except OSError:
                pass
    print("\nFAILURES:", failures)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()