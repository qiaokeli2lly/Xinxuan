#!/usr/bin/env python3
"""批量优化目录中的 VRM/GLB 贴图，输出汇总报告。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from optimize_vrm_textures import optimize_vrm


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-root", action="append", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--max-size", type=int, default=2048)
    parser.add_argument("--jpeg-quality", type=int, default=92)
    args = parser.parse_args()

    output_root = Path(args.output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    items = []

    for root_text in args.input_root:
        root = Path(root_text)
        if not root.exists():
            continue
        for source in sorted(root.rglob("*.vrm")):
            # 避免重复处理已经输出的目录。
            try:
                source.resolve().relative_to(output_root.resolve())
                continue
            except ValueError:
                pass

            rel = source.relative_to(root)
            target = output_root / root.name / rel
            report_path = target.with_suffix(".optimize.json")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                report = optimize_vrm(source, target, args.max_size, args.jpeg_quality)
                report_path.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                items.append({
                    "id": target.stem,
                    "source": str(source),
                    "output": str(target),
                    "status": "optimized",
                    **{k: report[k] for k in ("oldBytes", "newBytes", "savedBytes", "savedRatio")},
                })
                print(
                    f"[ok] {target.stem}: "
                    f"{report['oldBytes'] / 1048576:.1f} -> "
                    f"{report['newBytes'] / 1048576:.1f} MB "
                    f"(-{report['savedRatio'] * 100:.1f}%)",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001
                items.append({
                    "id": source.stem,
                    "source": str(source),
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                })
                print(f"[failed] {source}: {exc}", flush=True)

    old_total = sum(x.get("oldBytes", 0) for x in items if x["status"] == "optimized")
    new_total = sum(x.get("newBytes", 0) for x in items if x["status"] == "optimized")
    summary = {
        "total": len(items),
        "optimized": sum(x["status"] == "optimized" for x in items),
        "failed": [x["id"] for x in items if x["status"] != "optimized"],
        "oldMB": round(old_total / 1048576, 1),
        "newMB": round(new_total / 1048576, 1),
        "savedMB": round((old_total - new_total) / 1048576, 1),
        "items": items,
    }
    Path(args.report).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: summary[k] for k in ("total", "optimized", "failed", "oldMB", "newMB", "savedMB")}, ensure_ascii=False))
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
