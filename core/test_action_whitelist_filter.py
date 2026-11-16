"""白名单过滤契约测试：profiles 显式 null 的语义，参数不得进入 timeline。

覆盖：
1. 用 compose_action 产出一条含 ParamCheek 的真实 timeline（当前激活模型支持 cheek）；
2. 从 profiles.json 读出一个把 blush（→ ParamCheek）显式设为 null 的模型，切为"当前模型"；
3. 调用 action_service 的白名单过滤函数，打印过滤前后的轨道参数名集合；
4. 断言 ParamCheek 过滤前在、过滤后不在；
5. null 语义：能力清单里没有该参数，且过滤函数对缺失 key / 空白名单都不抛异常。

语义键说明：本项目的"脸红"语义名是 blush，对应真实参数 ParamCheek。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_action_whitelist_filter.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

# 隔离数据目录：不触碰真实 data/pet.db
os.environ["PET_DATA_DIR"] = tempfile.mkdtemp(prefix="whitelist_filter_")
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

from motion import fallback_rules as fr  # noqa: E402
from services import action_service as svc  # noqa: E402

LIVE2D_DIR = CORE_DIR.parent / "shell" / "assets" / "live2d"
CONFIG_PATH = LIVE2D_DIR / "models_config.json"


def main() -> int:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        config = json.load(f)
    name_to_path = {m["name"]: LIVE2D_DIR / m["path"] for m in config["models"]}

    profiles = fr.load_profiles()
    null_models = [
        name for name, entry in profiles.items()
        if isinstance(entry, dict) and entry.get("blush") is None
    ]
    print("blush 显式 null 的模型:", null_models)
    assert null_models, "profiles.json 里没有把 blush 设为 null 的模型"
    target = "简" if "简" in null_models else null_models[0]
    target_path = name_to_path[target]
    print(f"本次作为当前模型的: {target} -> {target_path}")

    # ---- 1. 产出含 ParamCheek 的 timeline（用当前激活模型，薇薇安支持 cheek）----
    before = svc.compose_action("shy")
    assert before is not None, "compose_action(shy) 返回 None"
    before_params = set(before["timeline"])
    assert "ParamCheek" in before_params, f"前置条件不成立: {sorted(before_params)}"

    # ---- 2. 把当前模型切到 blush=null 的模型，取它的白名单 ----
    original_active = fr.active_model_path
    original_svc_active = svc.active_model_path
    fr.active_model_path = lambda: target_path
    svc.active_model_path = lambda: target_path
    try:
        profile = svc.build_model_profile()
        whitelist = svc.current_param_whitelist()
    finally:
        fr.active_model_path = original_active
        svc.active_model_path = original_svc_active

    print(f"白名单参数数: {len(whitelist) if whitelist else 0}")
    print(f"白名单含 ParamCheek: {'ParamCheek' in (whitelist or set())}")

    # ---- 3. 过滤并打印前后集合 ----
    after = svc._filter_timeline_params(before, whitelist)
    after_params = set(after["timeline"])
    print("\n过滤前 timeline 参数集合:", sorted(before_params))
    print("过滤后 timeline 参数集合:", sorted(after_params))
    print("params 块过滤后:", sorted(after.get("params", {})))

    # ---- 4. 断言 ----
    assert "ParamCheek" in before_params
    assert "ParamCheek" not in after_params, f"ParamCheek 未被过滤: {sorted(after_params)}"
    assert after_params <= whitelist, f"仍有白名单外参数: {sorted(after_params - whitelist)}"

    # ---- 5. null 语义与健壮性 ----
    assert profile.get("blush") is None, f"能力清单里 blush 不是 null: {profile.get('blush')}"
    assert "ParamCheek" not in whitelist, "null 语义对应的参数仍进了白名单"
    # 空白名单 / 缺 params 块，都不允许抛 KeyError / TypeError
    svc._filter_timeline_params(
        {"timeline": {"ParamCheek": []}, "params": {"ParamCheek": {}}}, set())
    svc._filter_timeline_params({"timeline": {"ParamCheek": []}}, whitelist)
    print("\nnull 语义与缺失 key 处理: 无异常")

    print("\nPASS: 白名单过滤契约全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
