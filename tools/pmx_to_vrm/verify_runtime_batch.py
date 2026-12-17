#!/usr/bin/env python3
"""通过玄宝角色窗本地 HTTP 接口批量验收已安装 VRM。"""

from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw


def request(base: str, path: str, method: str = "GET", body: dict[str, Any] | None = None) -> Any:
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def make_contact_sheet(image_paths: list[Path], output: Path, columns: int = 4) -> None:
    thumb_w, thumb_h = 240, 360
    label_h = 28
    rows = (len(image_paths) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * thumb_w, rows * (thumb_h + label_h)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(image_paths):
        try:
            image = Image.open(path).convert("RGB")
            image.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            x = (index % columns) * thumb_w
            y = (index // columns) * (thumb_h + label_h)
            sheet.paste(image, (x + (thumb_w - image.width) // 2, y + label_h))
            draw.text((x + 8, y + 6), path.stem, fill=(20, 20, 20))
        except Exception as exc:  # noqa: BLE001
            draw.text((10, 10), f"{path.stem} ERR {exc}", fill=(200, 0, 0))
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8011")
    parser.add_argument("--selection", action="append", required=True)
    parser.add_argument("--screenshot-dir", required=True)
    parser.add_argument("--wait-sec", type=float, default=11.0)
    parser.add_argument("--restore-file")
    parser.add_argument("--contact-sheet")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    items: list[dict[str, Any]] = []
    for selection_text in args.selection:
        items.extend(json.loads(Path(selection_text).read_text(encoding="utf-8")))

    shot_dir = Path(args.screenshot_dir)
    shot_dir.mkdir(parents=True, exist_ok=True)
    results = []
    images: list[Path] = []

    for item in items:
        file_name = item["outputFile"]
        record: dict[str, Any] = {"id": item["id"], "file": file_name}
        try:
            select = request(
                args.base,
                "/vrm/select",
                "POST",
                {"source": "user", "file": file_name},
            )
            record["selectOk"] = bool(select.get("ok"))
            time.sleep(args.wait_sec)
            try:
                request(args.base, "/window/show", "POST", {})
                request(args.base, "/emotion", "POST", {"emotion": "calm", "padP": 0, "padA": 0})
            except Exception:
                pass
            time.sleep(0.8)

            debug = request(args.base, "/debug")
            cap = (debug.get("data") or {}).get("capabilities") or {}
            perf = (debug.get("data") or {}).get("performance") or {}
            record["humanoidBoneCount"] = cap.get("humanoidBoneCount")
            record["springBones"] = cap.get("springBones")
            expressions = cap.get("expressions") or []
            record["expressionCount"] = len(expressions)
            record["hasCoreExpressions"] = all(
                name in expressions for name in ("aa", "ih", "ou", "blink", "happy")
            )
            record["fps"] = perf.get("fps")

            shot = request(args.base, "/screenshot")
            source_shot = Path(shot["path"])
            target_shot = shot_dir / f"{item['id']}.png"
            shutil.copy2(source_shot, target_shot)
            images.append(target_shot)
            record["screenshot"] = str(target_shot)
            record["status"] = (
                "ok"
                if record["selectOk"]
                and (record.get("humanoidBoneCount") or 0) >= 40
                and record.get("hasCoreExpressions")
                else "weak"
            )
        except Exception as exc:  # noqa: BLE001
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
        results.append(record)
        print(f"[{record['status']}] {item['id']} {record.get('humanoidBoneCount')} {record.get('fps')}", flush=True)

    if args.restore_file:
        try:
            request(args.base, "/vrm/select", "POST", {"source": "user", "file": args.restore_file})
        except Exception:
            pass

    if args.contact_sheet and images:
        make_contact_sheet(images, Path(args.contact_sheet))

    summary = {
        "total": len(results),
        "ok": sum(r["status"] == "ok" for r in results),
        "weak": [r["id"] for r in results if r["status"] == "weak"],
        "errors": [r for r in results if r["status"] == "error"],
        "results": results,
    }
    Path(args.report).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: summary[k] for k in ("total", "ok", "weak")}, ensure_ascii=False))
    return 0 if not summary["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
