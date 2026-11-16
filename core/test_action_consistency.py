"""动作一致性契约测试：VALID_ACTIONS / ACTION_KEYWORDS / library 三处必须同源。

覆盖：
1. 标准里每个动作都能在 library 里合成（VALID_ACTIONS ⊆ _library）；
2. library 里没有标准之外的可调用动作（_library ⊆ VALID_ACTIONS，自定义动作除外）；
3. ACTION_KEYWORDS / ACTION_NAMES / ACTION_TO_PARAMS 的值域与 VALID_ACTIONS 完全一致；
4. 阶段 0-B 判定删除的动作名 shake / blush / kick_leg 不再出现在任何一处；
5. 入口闸门 _guard_composable_name 放行合规动作、拦下未登记名字并返回错误码。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_action_consistency.py
"""

import os
import sys
import tempfile

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

# 隔离数据目录：确保库里只有内置动作，不受本机已保存的自定义动作影响
os.environ["PET_DATA_DIR"] = tempfile.mkdtemp(prefix="action_consistency_")
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

from motion.library import build_library  # noqa: E402
from motion.semantic_standards import (  # noqa: E402
    ACTION_TO_PARAMS, VALID_ACTIONS)
from services import action_service  # noqa: E402

# 阶段 0-B 决定删除的动作名：不允许在任何集合里复活
DELETED_ACTIONS = ("shake", "blush", "kick_leg")

_checks: list[tuple[str, bool, str]] = []


def check(name: str):
    def deco(fn):
        try:
            fn()
            _checks.append((name, True, ""))
        except AssertionError as e:
            _checks.append((name, False, str(e)))
        except Exception as e:  # 测试自身出错也算失败
            _checks.append((name, False, f"{type(e).__name__}: {e}"))
        return fn
    return deco


@check("VALID_ACTIONS ⊆ library")
def _():
    lib = build_library()
    missing = set(VALID_ACTIONS) - set(lib)
    assert not missing, f"标准里有、库里没有: {sorted(missing)}"


@check("library ⊆ VALID_ACTIONS（无标准外动作）")
def _():
    extra = set(action_service.available_action_ids()) - set(VALID_ACTIONS)
    assert not extra, f"库里有、标准里没有: {sorted(extra)}"


@check("ACTION_KEYWORDS 值域 == VALID_ACTIONS")
def _():
    assert set(action_service.ACTION_KEYWORDS) <= set(VALID_ACTIONS), (
        f"越界动作名: {set(action_service.ACTION_KEYWORDS) - set(VALID_ACTIONS)}")
    assert set(action_service.ACTION_KEYWORDS) == set(VALID_ACTIONS), (
        f"标准里缺触发词: {set(VALID_ACTIONS) - set(action_service.ACTION_KEYWORDS)}")
    for name, words in action_service.ACTION_KEYWORDS.items():
        assert isinstance(words, tuple) and words, f"{name} 触发词为空"
        assert all(isinstance(w, str) and w for w in words), f"{name} 触发词非法"


@check("ACTION_NAMES keys == VALID_ACTIONS")
def _():
    assert set(action_service.ACTION_NAMES) == set(VALID_ACTIONS), (
        f"展示名与标准不一致: {set(action_service.ACTION_NAMES) ^ set(VALID_ACTIONS)}")


@check("ACTION_TO_PARAMS keys == VALID_ACTIONS")
def _():
    assert set(ACTION_TO_PARAMS) == set(VALID_ACTIONS), (
        f"参数映射与标准不一致: {set(ACTION_TO_PARAMS) ^ set(VALID_ACTIONS)}")


@check("已删除动作名无残留")
def _():
    everywhere = (
        set(VALID_ACTIONS)
        | set(action_service.ACTION_KEYWORDS)
        | set(action_service.ACTION_NAMES)
        | set(ACTION_TO_PARAMS)
    )
    left = set(DELETED_ACTIONS) & everywhere
    assert not left, f"已删除动作名仍有残留: {sorted(left)}"


@check("入口闸门：标准动作全部放行")
def _():
    rejected = {
        name: action_service._guard_composable_name(name, "test")
        for name in VALID_ACTIONS
        if action_service._guard_composable_name(name, "test") is not None
    }
    assert not rejected, f"合规动作被误拦: {rejected}"


@check("入口闸门：未登记名字被拦下并返回显式错误")
def _():
    err = action_service._guard_composable_name("not_exist", "test")
    assert err == "action_invalid", f"期望 action_invalid，实际 {err!r}"


@check("关键词命中路径：眨眼 → blink")
def _():
    assert action_service.detect_action_intent("给我眨个眼") is None
    assert action_service.detect_action_intent("给我眨眼") == "blink"


def main() -> int:
    print("=" * 72)
    print(f"VALID_ACTIONS ({len(VALID_ACTIONS)}): {', '.join(VALID_ACTIONS)}")
    print("=" * 72)
    passed = 0
    for name, ok, detail in _checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))
        passed += 1 if ok else 0
    print("-" * 72)
    print(f"{passed}/{len(_checks)} 项通过")
    return 0 if passed == len(_checks) else 1


if __name__ == "__main__":
    sys.exit(main())
