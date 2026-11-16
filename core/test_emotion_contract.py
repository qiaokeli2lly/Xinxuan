"""情绪契约测试：纯本地离线，不打真实大模型、不写真实数据库。

覆盖：
1. 强负面事件（P=-0.6, A=0.2）→ policy = validate_first
2. 明确正面且高唤醒（P=0.35, A=0.4）→ policy = playful_tease
   弱正面（P=0.2）仍是 neutral，边界按规则执行
3. System Prompt 只含 [EMOTION_TOKEN: {...}] 结构化令牌，不再含冗长情绪形容词
4. P < -0.2 时检索 query 向"难过记忆"偏移

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_emotion_contract.py
"""

import json
import os
import shutil
import sys
import tempfile
import traceback
from unittest.mock import patch

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

# 必须在 config 读取环境变量之前指定隔离数据目录
_TMP_DATA_DIR = tempfile.mkdtemp(prefix="emotion_contract_")
os.environ["PET_DATA_DIR"] = _TMP_DATA_DIR
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

import context  # noqa: E402
import db  # noqa: E402
import psyche_engine  # noqa: E402
from services import chat_service  # noqa: E402

# 旧提示词里的冗长情绪形容词，改造后不应再出现在 System Prompt 中
_VERBOSE_EMOTION_WORDS = (
    "心情很差", "心情不错", "心情平静", "有点低落",
    "非常疲惫", "有些犯困", "非常兴奋", "比较有精神",
    "很想找人聊天", "完全不想社交", "精力充沛", "快撑不住了",
    "请严格根据这个数值表现出的情绪强度来回复",
)


def test_1_strong_negative_yields_validate_first() -> None:
    state = {"pad_p": -0.6, "pad_a": 0.2, "pad_d": 0.0}
    policy = psyche_engine.get_emotion_policy(state)
    assert policy == "validate_first", f"期望 validate_first，实际 {policy!r}"

    enriched = psyche_engine.get_emotion_state(state)
    assert enriched["policy"] == "validate_first", enriched
    assert enriched["mood"] == "low", enriched
    assert 0.0 <= float(enriched["intensity"]) <= 1.0, enriched

    # 情绪计算返回的数据结构也要附带 policy 字段
    updated = psyche_engine.update_dynamic_state("我今天真的很难过", "")
    assert "policy" in updated, updated
    assert updated["policy"] in psyche_engine.POLICY_GUIDES, updated


def test_2_positive_high_arousal_yields_playful_tease() -> None:
    policy = psyche_engine.get_emotion_policy(
        {"pad_p": 0.35, "pad_a": 0.4, "pad_d": 0.0})
    assert policy == "playful_tease", f"期望 playful_tease，实际 {policy!r}"

    # 弱正面（P=0.2）不满足规则，保持 neutral
    weak = psyche_engine.get_emotion_policy(
        {"pad_p": 0.2, "pad_a": 0.4, "pad_d": 0.0})
    assert weak == "neutral", f"期望 neutral，实际 {weak!r}"

    # 低唤醒的负面仍走 validate_first，不会被 cold_boundary 抢走
    low_arousal_negative = psyche_engine.get_emotion_policy(
        {"pad_p": -0.4, "pad_a": -0.1, "pad_d": 0.0})
    assert low_arousal_negative == "validate_first", low_arousal_negative

    # 深度低落 + 低唤醒才是 cold_boundary
    cold = psyche_engine.get_emotion_policy(
        {"pad_p": -0.6, "pad_a": -0.4, "pad_d": 0.0})
    assert cold == "cold_boundary", cold


def test_3_system_prompt_uses_structured_emotion_token() -> None:
    db.update_agent_state(pad_p=-0.6, pad_a=0.2, pad_d=0.0)
    messages = chat_service.build_messages(None, "我今天很难过")
    system = messages[0]["content"]

    marker = "[EMOTION_TOKEN: "
    assert marker in system, "System Prompt 缺少结构化情绪令牌"
    start = system.index(marker) + len(marker)
    end = system.index("]", start)
    token = json.loads(system[start:end])

    assert token["policy"] == "validate_first", token
    assert token["mood"] == "low", token
    assert "intensity" in token, token

    assert "你必须严格按照 policy 字段指定的策略进行回复" in system
    assert "- validate_first: 先共情用户的感受，不要急于给建议。" in system

    for word in _VERBOSE_EMOTION_WORDS:
        assert word not in system, f"System Prompt 仍包含冗长情绪描述: {word}"


def test_4_negative_pad_biases_retrieval_query() -> None:
    db.update_agent_state(pad_p=-0.5, pad_a=0.0, pad_d=0.0)
    assert "难过" in context._emotion_query_hint(-0.5)
    assert context._emotion_query_hint(0.0) == ""

    captured = {}

    def fake_search(query, k=10, session_id=None):
        captured["query"] = query
        return []

    with patch.object(context.vector_store, "ensure_synced", lambda: None), \
            patch.object(context.vector_store, "search", fake_search):
        context._search_sqlite("今天发生了什么", "contract_session")

    query = captured.get("query", "")
    assert "今天发生了什么" in query, query
    assert "难过" in query, query


def main() -> int:
    db.init_db()
    tests = [
        ("test_1_strong_negative_yields_validate_first",
         test_1_strong_negative_yields_validate_first),
        ("test_2_positive_high_arousal_yields_playful_tease",
         test_2_positive_high_arousal_yields_playful_tease),
        ("test_3_system_prompt_uses_structured_emotion_token",
         test_3_system_prompt_uses_structured_emotion_token),
        ("test_4_negative_pad_biases_retrieval_query",
         test_4_negative_pad_biases_retrieval_query),
    ]

    failed = 0
    try:
        for name, fn in tests:
            try:
                fn()
                print(f"PASS  {name}")
            except Exception as e:
                failed += 1
                print(f"FAIL  {name}: {e}")
                traceback.print_exc()
    finally:
        shutil.rmtree(_TMP_DATA_DIR, ignore_errors=True)

    if failed:
        print(f"\n{failed}/{len(tests)} FAIL")
        return 1
    print(f"\n{len(tests)}/{len(tests)} PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
