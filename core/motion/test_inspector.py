"""模型参数体检：对当前带 .cdi3.json 的 4 个模型输出真实参数清单。

用法（项目根目录）：
    python core/motion/test_inspector.py
或指定模型：
    python core/motion/test_inspector.py path/to/a.model3.json ...
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from model_inspector import extract_model_parameters, find_display_info  # noqa: E402
from semantic_standards import (  # noqa: E402
    ACTION_TO_PARAMS,
    VALID_ACTIONS,
    VALID_SEMANTIC_PARAMS,
)

ASSETS_DIR = Path(__file__).resolve().parents[2] / "shell" / "assets" / "live2d"

MODELS = [
    ("薇薇安", ASSETS_DIR / "薇薇安" / "薇薇安.model3.json"),
    ("猫女", ASSETS_DIR / "猫女" / "haihukonchan.model3.json"),
    ("简", ASSETS_DIR / "简" / "简.model3.json"),
    ("艾莲", ASSETS_DIR / "艾莲" / "免费模型艾莲.model3.json"),
]

# Cubism 官方通用参数 ID：用来快速判断模型是标准骨架还是画师自定义命名
STANDARD_PARAMS = [
    "ParamAngleX", "ParamAngleY", "ParamAngleZ",
    "ParamEyeLOpen", "ParamEyeROpen",
    "ParamMouthForm", "ParamMouthOpenY", "ParamCheek",
    "ParamBodyAngleX", "ParamBodyAngleZ", "ParamBreath",
    "ParamArmLA", "ParamArmRA", "ParamArmLB", "ParamArmRB",
]


def _check_standards() -> None:
    """语义标准自检：动作引用的语义项必须都在白名单里。"""
    for action in VALID_ACTIONS:
        assert action in ACTION_TO_PARAMS, f"动作 {action} 缺少参数映射"
    for action, params in ACTION_TO_PARAMS.items():
        assert action in VALID_ACTIONS, f"映射里出现未登记动作 {action}"
        for name in params:
            assert name in VALID_SEMANTIC_PARAMS, f"{action} 引用了未知语义 {name}"


def _print_model(index: int, total: int, name: str, path: Path) -> dict:
    print(f"\n[{index}/{total}] {name}")
    print(f"  model3 : {path}")
    try:
        cdi = find_display_info(str(path))
        params = extract_model_parameters(str(path))
    except Exception as e:
        print(f"  ERROR  : {type(e).__name__}: {e}")
        return {"name": name, "error": str(e)}

    print(f"  cdi3   : {cdi}")
    print(f"  参数数量: {len(params)}")

    hit = [p for p in STANDARD_PARAMS if p in params]
    miss = [p for p in STANDARD_PARAMS if p not in params]
    print(f"  通用参数命中({len(hit)}/{len(STANDARD_PARAMS)}): "
          + (", ".join(hit) if hit else "无"))
    if miss:
        print("  通用参数缺失: " + ", ".join(miss))

    print("  全部参数（Id = 画师命名）:")
    for param_id in sorted(params):
        print(f"    - {param_id} = {params[param_id]}")

    return {"name": name, "count": len(params), "params": params, "cdi": cdi}


def main() -> int:
    _check_standards()

    if len(sys.argv) > 1:
        models = [(Path(p).stem.replace(".model3", ""), Path(p))
                  for p in sys.argv[1:]]
    else:
        models = MODELS

    print("=" * 72)
    print("模型参数体检报告（来源：.model3.json → DisplayInfo → .cdi3.json）")
    print("=" * 72)

    results = []
    for i, (name, path) in enumerate(models, start=1):
        results.append(_print_model(i, len(models), name, path))

    print("\n" + "=" * 72)
    print("汇总")
    print("=" * 72)
    for r in results:
        if "error" in r:
            print(f"  {r['name']}: FAIL - {r['error']}")
        else:
            print(f"  {r['name']}: {r['count']} 个参数")

    ok = sum(1 for r in results if "error" not in r)
    print(f"\n完成：{ok}/{len(results)} 个模型读取成功")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
