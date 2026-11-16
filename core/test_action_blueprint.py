"""1-B 动作图纸强校验契约测试（Pydantic v2 严格模式）。

四个用例：
1. 非法 motion_id        -> 拦截，不落库；
2. 额外字段              -> ValidationError（extra="forbid" 生效）；
3. 类型错误（"1.5"）     -> ValidationError（strict=True 生效）；
4. 合法输入              -> 落库成功。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_action_blueprint.py
"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

# 隔离数据目录：不会写入真实 data/pet.db
os.environ["PET_DATA_DIR"] = tempfile.mkdtemp(prefix="action_blueprint_")
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

from pydantic import ValidationError  # noqa: E402

import db  # noqa: E402
from services import action_service as svc  # noqa: E402


def _fake_chat(payload):
    """把大模型调用替换成固定返回，payload 可以是 dict 或原始字符串。"""

    async def _chat(messages, **kwargs):
        if isinstance(payload, str):
            return payload
        return json.dumps(payload, ensure_ascii=False)

    return _chat


def _motion_ids() -> set[str]:
    return {row["motion_id"] for row in db.list_custom_motions()}


def _valid_payload(motion_id: str, **overrides) -> dict:
    payload = {
        "motion_id": motion_id,
        "name": "测试动作",
        "duration": 1.2,
        "intensity": 0.6,
        "curves": {"ParamAngleY": {"values": [0.0, 5.0, 0.0]}},
    }
    payload.update(overrides)
    return payload


def case_illegal_motion_id() -> None:
    """非法 motion_id：schema 通过但白名单不通过，必须拦截且不落库。"""
    before = _motion_ids()
    fallback_before = svc.fallback_total
    svc.llm_chat = _fake_chat(_valid_payload("not_exist"))

    ok = asyncio.run(svc._ensure_action("custom_bp_illegal", "非法动作"))

    assert ok is False, "非法 motion_id 未被拦截"
    assert _motion_ids() == before, f"非法图纸落库了: {_motion_ids() - before}"
    assert "not_exist" not in _motion_ids()
    assert "custom_bp_illegal" not in _motion_ids()
    assert svc.fallback_total == fallback_before + 1, "降级计数器没有 +1"
    print(f"[case1] 非法 motion_id 已拦截，库内无新增，fallback_total={svc.fallback_total}")


def case_extra_field() -> None:
    """额外字段：extra="forbid" 必须抛 ValidationError。"""
    payload = _valid_payload("custom_bp_extra", evil="payload")
    try:
        svc.ActionBlueprint(**payload)
    except ValidationError as e:
        assert any(err["type"] == "extra_forbidden" for err in e.errors()), e.errors()
    else:
        raise AssertionError("额外字段未被拒绝（extra=forbid 未生效）")

    before = _motion_ids()
    svc.llm_chat = _fake_chat(payload)
    ok = asyncio.run(svc._ensure_action("custom_bp_extra", "额外字段动作"))
    assert ok is False
    assert _motion_ids() == before
    print("[case2] 额外字段触发 ValidationError(extra_forbidden)，未落库")


def case_type_error() -> None:
    """类型错误：strict=True 下 "1.5" 不能被悄悄转成 float。"""
    payload = _valid_payload("custom_bp_type", duration="1.5")
    try:
        svc.ActionBlueprint(**payload)
    except ValidationError as e:
        assert any(
            err["loc"] == ("duration",) and err["type"] == "float_type"
            for err in e.errors()), e.errors()
    else:
        raise AssertionError('字符串 "1.5" 被强转成 float（strict 未生效）')

    before = _motion_ids()
    svc.llm_chat = _fake_chat(payload)
    ok = asyncio.run(svc._ensure_action("custom_bp_type", "类型错误动作"))
    assert ok is False
    assert _motion_ids() == before
    print("[case3] 类型错误触发 ValidationError(float_type)，未落库")


def case_legal() -> None:
    """合法输入：通过 schema + 白名单，落库并注册进库。"""
    payload = _valid_payload(
        "custom_bp_legal",
        curves={
            "ParamAngleY": {"values": [0.0, 5.0, 0.0]},
            "ParamAngleZ": {"values": [0.0, 3.0, 0.0], "blend": "add"},
        },
    )
    svc.llm_chat = _fake_chat(payload)

    ok = asyncio.run(svc._ensure_action("custom_bp_legal", "合法动作"))

    assert ok is True, "合法图纸未落库"
    assert "custom_bp_legal" in _motion_ids(), "数据库里找不到刚落库的动作"
    assert "custom_bp_legal" in svc._library, "落库后未重载进动作库"
    print("[case4] 合法图纸落库成功，并已重载进动作库")


def main() -> int:
    db.init_db()
    print("初始自定义动作:", sorted(_motion_ids()) or "（空）")
    case_illegal_motion_id()
    case_extra_field()
    case_type_error()
    case_legal()
    print("最终自定义动作:", sorted(_motion_ids()))
    print("\nPASS: 动作图纸强校验 4 个用例全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
