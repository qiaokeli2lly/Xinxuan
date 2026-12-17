#!/usr/bin/env python3
"""按 selection.json 批量调用 PMX→VRM 转换器。

manifest 由 prepare_batch.py 生成。每个压缩包默认选择最大的非道具 PMX；
单个模型失败不会中断后续模型，最终输出 batch-report.json。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

SKIP_KEYWORDS = (
    "武器", "道具", "场景", "宿舍", "人台", "空白", "杯", "书.pmx",
    "剑.pmx", "辅助骨",
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def choose_pmx(archive: dict[str, Any], pmx_filter: str | None) -> Path | None:
    dest = Path(archive["destination"])
    rels = archive.get("pmx") or []
    candidates: list[tuple[int, Path]] = []
    for rel in rels:
        path = dest / rel
        if not path.exists() or path.suffix.lower() not in (".pmx", ".pmd"):
            continue
        normalized = rel.replace("\\", "/")
        if any(k.lower() in normalized.lower() for k in SKIP_KEYWORDS):
            continue
        if pmx_filter and pmx_filter not in normalized:
            continue
        candidates.append((path.stat().st_size, path))
    if not candidates:
        return None
    return max(candidates, key=lambda x: x[0])[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--selection", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--blender", required=True)
    parser.add_argument("--converter", required=True)
    parser.add_argument("--timeout-sec", type=int, default=600)
    args = parser.parse_args()

    manifest = load_json(Path(args.manifest))
    selections = load_json(Path(args.selection))
    archives = manifest.get("archives", [])
    output_root = Path(args.output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    for item in selections:
        started = time.time()
        record: dict[str, Any] = {**item, "status": "pending"}
        if item.get("excluded"):
            record.update(
                status="skipped_excluded",
                reason=item.get("excludeReason", "selection marked excluded"),
            )
            results.append(record)
            print(f"[skipped] {item['id']} excluded", flush=True)
            continue

        archive = next(
            (a for a in archives if item["archiveContains"] in a.get("name", "")),
            None,
        )
        if not archive:
            record.update(status="archive_not_found")
            results.append(record)
            continue
        if archive.get("status") == "error":
            record.update(status="extract_error", error=archive.get("error"))
            results.append(record)
            continue

        pmx = choose_pmx(archive, item.get("pmxContains"))
        if pmx is None:
            record.update(status="pmx_not_found", archive=archive.get("name"))
            results.append(record)
            continue

        model_dir = output_root / item["id"]
        model_dir.mkdir(parents=True, exist_ok=True)
        output_vrm = model_dir / f"{item['id']}.vrm"
        blend_path = model_dir / f"{item['id']}-vrm.blend"
        convert_report = model_dir / "convert.json"
        log_path = model_dir / "convert.log"

        author_note = (
            f"源文件：{archive.get('name', '')}；PMX 原作者、改模与借物信息以源 readme 为准。"
            "本 VRM 仅为当前用户本机个人格式转换。"
        )
        license_note = (
            "禁止公开二次配布、商用、拆件再利用或其他违反原模型 readme 的行为；"
            "本文件不进入 Git、源码包或公开压缩包。"
        )
        cmd = [
            args.blender,
            "--background",
            "--python",
            args.converter,
            "--",
            "--pmx",
            str(pmx),
            "--output",
            str(output_vrm),
            "--save-blend",
            str(blend_path),
            "--report",
            str(convert_report),
            "--name",
            item["displayName"],
            "--humanoid-pose",
            str(item.get("humanoidPose", "auto")),
            "--author-note",
            author_note,
            "--license-note",
            license_note,
        ]

        record.update(pmx=str(pmx), outputVrm=str(output_vrm), log=str(log_path))
        try:
            with open(log_path, "wb") as log:
                proc = subprocess.run(
                    cmd,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=args.timeout_sec,
                    check=False,
                )
            record["exitCode"] = proc.returncode
            if convert_report.exists():
                detail = load_json(convert_report)
                record["expressionMode"] = detail.get("expression_mode")
                record["humanoid"] = detail.get("humanoid")
                record["spring"] = detail.get("spring")
                record["outputBytes"] = detail.get("output_bytes")
                record["error"] = detail.get("error")
            if proc.returncode == 0 and output_vrm.exists():
                record["status"] = "converted"
                record["outputMB"] = round(output_vrm.stat().st_size / 1048576, 2)
            else:
                record["status"] = "convert_failed"
        except subprocess.TimeoutExpired:
            record["status"] = "timeout"
        except Exception as exc:  # noqa: BLE001
            record.update(status="runner_error", error=f"{type(exc).__name__}: {exc}")

        record["elapsedSec"] = round(time.time() - started, 1)
        results.append(record)
        print(
            f"[{record['status']}] {item['id']} "
            f"{record.get('outputMB', '')} {record.get('elapsedSec', '')}s",
            flush=True,
        )

    summary = {
        "total": len(results),
        "converted": sum(r["status"] == "converted" for r in results),
        "failed": [r["id"] for r in results if r["status"] != "converted"],
        "results": results,
    }
    report_path = output_root / "batch-report.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("total", "converted", "failed")}, ensure_ascii=False))
    print(f"report={report_path}")
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
