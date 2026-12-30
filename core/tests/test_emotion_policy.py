"""情绪策略映射自测：验证 PAD/OCC → 策略令牌与载荷。"""

import sys
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from motion.emotion_policy import build_policy_payload

def test_deflate():
    pad = {"p": -0.2, "a": 0.9, "d": 0.5}
    res = build_policy_payload(pad, "anger", {"energy": 50, "social_need": 50}, {"extraversion": 0.5})
    assert res["policy"] == "deflate", f"Expect deflate, got {res['policy']}"

def test_hold():
    pad = {"p": -0.6, "a": -0.1, "d": 0.1}
    res = build_policy_payload(pad, "sadness", {"energy": 10, "social_need": 30}, {})
    assert res["policy"] == "hold", f"Expect hold, got {res['policy']}"
    assert res["verbosity"] == 1, f"Expect verbosity 1, got {res['verbosity']}"

def test_mirror():
    pad = {"p": 0.5, "a": 0.4, "d": 0.6}
    res = build_policy_payload(pad, "joy", {"energy": 80, "social_need": 60}, {})
    assert res["policy"] == "mirror", f"Expect mirror, got {res['policy']}"

def test_default_direct():
    pad = {"p": 0.05, "a": 0.05, "d": 0.5}
    res = build_policy_payload(pad, "neutral", {"energy": 50, "social_need": 50}, {})
    assert res["policy"] == "direct", f"Expect direct, got {res['policy']}"

if __name__ == "__main__":
    test_deflate()
    test_hold()
    test_mirror()
    test_default_direct()
    print("✅ 所有策略映射测试通过！")