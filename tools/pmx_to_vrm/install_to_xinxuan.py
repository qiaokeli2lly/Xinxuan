#!/usr/bin/env python3
"""把验收通过的 VRM 安装到玄宝用户模型目录并生成同名 profile。

第三方模型只复制到 %APPDATA%\\xinxuan-pet-char\\models，不进入源码仓库。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path


ZERO_ARM_BASE_POSE = {
    "rightUpperArm": [],
    "leftUpperArm": [],
    "rightLowerArm": [],
    "leftLowerArm": [],
}


def models_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("找不到 APPDATA 环境变量")
    return Path(appdata) / "xinxuan-pet-char" / "models"


def resolve_base_pose(item: dict) -> dict | None:
    preset = item.get("basePosePreset")
    if preset == "zero_arm":
        return {key: [] for key in ZERO_ARM_BASE_POSE}
    custom = item.get("basePose")
    if isinstance(custom, dict):
        return custom
    return None


def install_one(
    vrm: Path,
    file_name: str,
    display_name: str,
    credit: str,
    target_height: float,
    target_dir: Path,
    base_pose: dict | None = None,
) -> dict[str, str]:
    if not vrm.exists():
        raise FileNotFoundError(vrm)
    if not file_name.lower().endswith(".vrm"):
        raise ValueError("file_name 必须以 .vrm 结尾")

    target_dir.mkdir(parents=True, exist_ok=True)
    target_vrm = target_dir / file_name
    shutil.copy2(vrm, target_vrm)

    stem = Path(file_name).stem
    profile = {
        "name": stem,
        "displayName": display_name,
        "targetHeight": target_height,
        "credit": credit,
        "expressionAliases": {
            "joy": ["happy"],
            "fun": ["happy"],
            "sorrow": ["sad"],
            "surprise": ["surprised"],
        },
    }
    if base_pose is not None:
        profile["basePose"] = base_pose
    target_json = target_dir / f"{stem}.json"
    target_json.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "vrm": str(target_vrm),
        "profile": str(target_json),
        "mb": round(target_vrm.stat().st_size / 1048576, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", required=True)
    parser.add_argument("--optimized-root", required=True)
    parser.add_argument("--models-dir")
    parser.add_argument("--vrm-only", action="store_true", help="只覆盖 VRM，不覆盖已有 profile")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    selections = json.loads(Path(args.selection).read_text(encoding="utf-8"))
    optimized_root = Path(args.optimized_root)
    target_dir = Path(args.models_dir) if args.models_dir else models_dir()
    results = []

    for item in selections:
        relative_vrm = item.get("vrmPath") or f"vrm/{item['id']}/{item['id']}.vrm"
        vrm = optimized_root / relative_vrm
        if not vrm.exists():
            results.append({"id": item["id"], "status": "missing", "path": str(vrm)})
            continue
        credit = (
            "第三方 PMX 本地转换模型；原作者、改模、借物与版权限制以源 readme 为准。"
            "禁止公开二次配布、商用、拆件再利用或其他违反原模型规则的用途；仅当前用户本机使用。"
        )
        if args.dry_run:
            results.append({"id": item["id"], "status": "dry_run", "vrm": str(vrm)})
            continue
        if args.vrm_only:
            target_dir.mkdir(parents=True, exist_ok=True)
            target_vrm = target_dir / item["outputFile"]
            shutil.copy2(vrm, target_vrm)
            installed = {"vrm": str(target_vrm), "mb": round(target_vrm.stat().st_size / 1048576, 2)}
        else:
            installed = install_one(
                vrm=vrm,
                file_name=item["outputFile"],
                display_name=item["displayName"],
                credit=credit,
                target_height=float(item.get("targetHeight", 1.55)),
                target_dir=target_dir,
                base_pose=resolve_base_pose(item),
            )
        results.append({"id": item["id"], "status": "installed", **installed})
        print(f"[installed] {item['outputFile']} {installed['mb']}MB")

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(x["status"] in ("installed", "dry_run") for x in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
