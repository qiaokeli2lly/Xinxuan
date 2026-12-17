#!/usr/bin/env python3
"""清理 PMX→VRM 转换产生的大文件和已安装模型。

默认是 dry-run，只打印将要删除的文件；加 --apply 才真正删除。
脚本只处理项目 tmp 下的转换产物和玄宝用户模型目录，不触碰 E 盘原始压缩包/解压源。

示例：
  python cleanup_generated.py --id ruanmei --installed-name 阮梅 --apply
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TMP_ROOT = PROJECT_ROOT / "tmp" / "pmx-batch"
CONVERT_ROOT = PROJECT_ROOT / "tmp" / "pmx-convert"

# 只删除可重新生成的大二进制；JSON/log/截图保留用于追溯。
GENERATED_SUFFIXES = {".vrm", ".blend", ".blend1", ".glb", ".bin"}


def models_root() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("找不到 APPDATA 环境变量")
    return Path(appdata) / "xinxuan-pet-char" / "models"


def candidate_generated_files(model_id: str) -> list[Path]:
    roots = [
        TMP_ROOT / "vrm" / model_id,
        TMP_ROOT / "optimized" / "vrm" / model_id,
        TMP_ROOT / "pose-fix" / model_id,
        CONVERT_ROOT / model_id,
    ]
    files: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() in GENERATED_SUFFIXES:
                files.append(path)
    return files


def candidate_installed_files(display_name: str) -> list[Path]:
    root = models_root()
    files = []
    for directory in (root, root / "_needs-fix"):
        for suffix in (".vrm", ".json"):
            path = directory / f"{display_name}{suffix}"
            if path.exists():
                files.append(path)
    return files


def file_record(path: Path) -> dict:
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return {"path": str(path), "bytes": size, "mb": round(size / 1048576, 2)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", action="append", default=[], help="转换目录 id，可重复传入")
    parser.add_argument(
        "--installed-name",
        action="append",
        default=[],
        help="已安装模型文件名（不含扩展名），可重复传入",
    )
    parser.add_argument("--apply", action="store_true", help="真正删除；默认只预演")
    args = parser.parse_args()

    if not args.id and not args.installed_name:
        parser.error("至少传入一个 --id 或 --installed-name")

    targets: list[Path] = []
    for model_id in args.id:
        targets.extend(candidate_generated_files(model_id))
    for name in args.installed_name:
        targets.extend(candidate_installed_files(name))

    # 去重并防止误删到项目/模型目录之外。
    allowed_roots = [
        TMP_ROOT.resolve(),
        CONVERT_ROOT.resolve(),
        models_root().resolve(),
    ]
    unique_targets = []
    seen = set()
    blocked = []
    for path in targets:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if not any(str(resolved).startswith(str(root)) for root in allowed_roots):
            blocked.append(str(resolved))
            continue
        unique_targets.append(path)

    total_bytes = sum(path.stat().st_size for path in unique_targets if path.exists())
    deleted = []
    errors = []

    for path in unique_targets:
        record = file_record(path)
        if not args.apply:
            record["status"] = "would_delete"
            deleted.append(record)
            continue
        try:
            path.unlink()
            record["status"] = "deleted"
            deleted.append(record)
        except OSError as exc:
            record["status"] = "error"
            record["error"] = str(exc)
            errors.append(record)

    report = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "applied": args.apply,
        "totalMB": round(total_bytes / 1048576, 2),
        "count": len(unique_targets),
        "blocked": blocked,
        "files": deleted,
        "errors": errors,
        "preserved": [
            "E 盘原始压缩包与解压目录",
            "转换 JSON/log/验收截图",
            "未传入清理名单的其他模型",
        ],
    }

    report_dir = TMP_ROOT / "cleanup-reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = report_dir / f"cleanup-{stamp}-{'applied' if args.apply else 'dry-run'}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "applied": args.apply,
        "count": report["count"],
        "totalMB": report["totalMB"],
        "errors": len(errors),
        "report": str(report_path),
    }, ensure_ascii=False, indent=2))
    return 1 if errors or blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
