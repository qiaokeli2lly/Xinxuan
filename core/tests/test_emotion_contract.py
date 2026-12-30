"""情绪契约测试：纯本地离线，不打真实大模型、不写真实数据库。

覆盖：
1. 强负面高唤醒（P=-0.6, A=0.3）→ policy = validate_redirect
2. 正面高唤醒（P=0.35, A=0.4）→ policy = mirror
   弱正面（P=0.2）仍是 neutral_chat；深度低落低唤醒 → hold
3. System Prompt 用【响应策略】结构化令牌，不再含冗长情绪形容词
4. P < -0.2 时检索 query 向"难过记忆"偏移

说明：policy 系统已从旧的 get_emotion_policy / [EMOTION_TOKEN] 契约
演进为 emotion_policy.select_policy_token / build_policy_payload /
【响应策略】结构化令牌，本测试对齐当前实现。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_emotion_contract.py
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import traceback
from unittest.mock import patch

CORE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

# 必须在 config 读取环境变量之前指定隔离数据目录
_TMP_DATA_DIR = tempfile.mkdtemp(prefix="emotion_contract_")
os.environ["PET_DATA_DIR"] = _TMP_DATA_DIR
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

from services import context  # noqa: E402
import db  # noqa: E402
from services import psyche_engine  # noqa: E402
from motion import emotion_policy  # noqa: E402
from services import chat_service  # noqa: E402

# 旧提示词里的冗长情绪形容词，改造后不应再出现在 System Prompt 中
_VERBOSE_EMOTION_WORDS = (
    "心情很差", "心情不错", "心情平静", "有点低落",
    "非常疲惫", "有些犯困", "非常兴奋", "比较有精神",
    "很想找人聊天", "完全不想社交", "精力充沛", "快撑不住了",
    "请严格根据这个数值表现出的情绪强度来回复",
)

# 当前真实的 policy token 集合（emotion_policy.select_policy_token 的返回值）
POLICY_TOKENS = {"deflate", "hold", "validate_redirect", "mirror",
                 "direct", "neutral_chat"}


def _policy(pad_p: float, pad_a: float, pad_d: float = 0.0,
            occ: str = "neutral") -> str:
    """用当前真实函数 select_policy_token 计算 policy token（PAD 格式 p/a/d）。"""
    return emotion_policy.select_policy_token(
        {"p": pad_p, "a": pad_a, "d": pad_d}, occ)


async def test_1_strong_negative_yields_validate_redirect() -> None:
    # 强负面 + 高唤醒 → validate_redirect（先共情引导，再转移）
    assert _policy(-0.6, 0.3) == "validate_redirect", _policy(-0.6, 0.3)

    # build_policy_payload 返回结构带 policy 字段
    payload = emotion_policy.build_policy_payload(
        {"p": -0.6, "a": 0.3, "d": 0.0}, "distress",
        {"social_need": 50.0, "energy": 60.0},
        {"openness": 0.5, "conscientiousness": 0.5, "extraversion": 0.5,
         "agreeableness": 0.5, "neuroticism": 0.5})
    assert payload["policy"] == "validate_redirect", payload
    assert "warmth" in payload and "verbosity" in payload, payload

    # update_dynamic_state 返回的数据结构也要带 policy 字段
    updated = await psyche_engine.update_dynamic_state("我今天真的很难过", "")
    assert "policy" in updated, updated
    assert updated["policy"] in POLICY_TOKENS, updated


async def test_2_positive_high_arousal_yields_mirror() -> None:
    # 正面高唤醒 → mirror（镜像开心）
    assert _policy(0.35, 0.4) == "mirror", _policy(0.35, 0.4)

    # 弱正面（P=0.2）不满足 P>0.3，保持 neutral_chat
    assert _policy(0.2, 0.4) == "neutral_chat", _policy(0.2, 0.4)

    # 低唤醒负面（P=-0.4, A=-0.1）不满足 hold（P 未低于 -0.5），保持 neutral_chat
    assert _policy(-0.4, -0.1) == "neutral_chat", _policy(-0.4, -0.1)

    # 深度低落 + 低唤醒 → hold（冷边界）
    assert _policy(-0.6, -0.4) == "hold", _policy(-0.6, -0.4)


async def test_3_system_prompt_uses_structured_emotion_token() -> None:
    await psyche_engine.update_dynamic_state("我今天真的很难过", "")
    messages = chat_service.build_messages(None, "我今天很难过")
    system = messages[0]["content"]

    # 结构化令牌：当前是【响应策略】{json}，紧跟一个换行再接"策略含义"
    marker = "【响应策略】"
    assert marker in system, "System Prompt 缺少结构化情绪令牌"
    start = system.index(marker) + len(marker)
    end = system.index("\n", start) if "\n" in system[start:] else len(system)
    token = json.loads(system[start:end].strip())

    assert "policy" in token, token
    assert token["policy"] in POLICY_TOKENS, token

    for word in _VERBOSE_EMOTION_WORDS:
        assert word not in system, f"System Prompt 仍包含冗长情绪描述: {word}"


async def test_4_negative_pad_biases_retrieval_query() -> None:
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


async def main() -> int:
    db.init_db()
    tests = [
        ("test_1_strong_negative_yields_validate_redirect",
         test_1_strong_negative_yields_validate_redirect),
        ("test_2_positive_high_arousal_yields_mirror",
         test_2_positive_high_arousal_yields_mirror),
        ("test_3_system_prompt_uses_structured_emotion_token",
         test_3_system_prompt_uses_structured_emotion_token),
        ("test_4_negative_pad_biases_retrieval_query",
         test_4_negative_pad_biases_retrieval_query),
    ]

    failed = 0
    try:
        for name, fn in tests:
            try:
                await fn()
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
    sys.exit(asyncio.run(main()))
