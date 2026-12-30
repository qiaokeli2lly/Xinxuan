"""心理引擎自测脚本：直接读写数据库，不经过 HTTP API。

用法（在 core 目录下）：
    .venv\\Scripts\\python.exe tests\test_psyche.py
"""

import asyncio

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import db
from services import psyche_engine, context


def _brief(memories: list[dict]) -> list[tuple]:
    return [(m["content"][:12], m.get("pad_p")) for m in memories]


async def main() -> None:
    db.init_db()

    print("== 当前人格基线 ==")
    print(db.get_personality())

    print("\n== 当前情绪状态 ==")
    print(db.get_agent_state())

    print("\n== 模拟用户说『谢谢你』 ==")
    before = db.get_agent_state()
    after = await psyche_engine.update_dynamic_state("谢谢你", "不客气")
    print(f"pad_p      : {before['pad_p']} -> {after['pad_p']}")
    print(f"pad_a      : {before['pad_a']} -> {after['pad_a']}")
    print(f"need_social: {before['need_social']} -> {after['need_social']}")

    print("\n== 状态提示词 ==")
    print(psyche_engine.get_state_summary_text())

    # 写入三条不同 PAD 快照的记忆
    session_id = db.create_session(title="psyche 自测")
    warm_id = db.add_memory("用户生日时一起吃蛋糕，特别开心",
                            session_id=session_id, pad_p=0.8, pad_a=0.5)
    neutral_id = db.add_memory("用户提过喜欢下雨天",
                               session_id=session_id, pad_p=0.0, pad_a=0.1)
    cold_id = db.add_memory("用户曾因工作压力大而低落",
                            session_id=session_id, pad_p=-0.7, pad_a=-0.3)
    candidates = [db.get_memory(warm_id), db.get_memory(neutral_id),
                  db.get_memory(cold_id)]
    print("\n== 候选记忆 ==")
    print(_brief(candidates))

    print("\n== 心情极差（pad_p = -0.8）：应过滤掉当时的开心记忆 ==")
    db.update_agent_state(pad_p=-0.8)
    print(_brief(context._apply_mood_congruence(candidates)))

    print("\n== 心情很好（pad_p = 0.8）：开心的记忆应排在前面 ==")
    db.update_agent_state(pad_p=0.8)
    print(_brief(context._apply_mood_congruence(candidates)))

    # 收尾：心情归零，避免影响真实对话
    db.update_agent_state(pad_p=0.0, pad_a=0.0)
    print("\n已把 PAD 归零。自测完成。")


if __name__ == "__main__":
    asyncio.run(main())
