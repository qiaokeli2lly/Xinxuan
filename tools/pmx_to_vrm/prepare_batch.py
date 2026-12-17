#!/usr/bin/env python3
"""批量解压模之屋压缩包并生成 PMX 候选清单。

只处理 zip；rar/7z 会写入 unsupported_archives，由外部解压工具处理。
脚本不会删除原始压缩包，也不会把第三方模型复制进源码目录。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

SKIP_KEYWORDS = (
    "武器", "道具", "场景", "宿舍", "人台", "空白", "杯", "书.pmx",
    "剑.pmx", "cloth", "辅助骨",
)
README_KEYWORDS = ("readme", "说明", "使用规则", "使用须知", "须知", "规则", "利用規約")


def safe_stem(name: str) -> str:
    stem = re.sub(r"[\\/:*?\"<>|\s]+", "_", name).strip("_")
    return stem[:48] or "archive"


def decode_zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    for enc in ("gbk", "shift_jis", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def is_within(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def extract_zip(archive: Path, dest: Path) -> dict[str, Any]:
    dest.mkdir(parents=True, exist_ok=True)
    extracted = 0
    pmx: list[str] = []
    readmes: list[str] = []

    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            rel = decode_zip_name(info)
            if not rel or rel.endswith("/"):
                continue
            target = dest / rel
            if not is_within(dest, target):
                raise RuntimeError(f"压缩包包含越界路径: {rel}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                out.write(src.read())
            extracted += 1
            lower = rel.lower()
            if lower.endswith((".pmx", ".pmd")):
                pmx.append(rel)
            if lower.endswith((".txt", ".md")) and any(k in lower for k in README_KEYWORDS):
                readmes.append(rel)

    return {"files": extracted, "pmx": pmx, "readmes": readmes}


def extract_with_system_tar(archive: Path, dest: Path) -> dict[str, Any]:
    """使用 Windows 自带 bsdtar/libarchive 解压 rar/7z/tar 等格式。"""
    dest.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["tar", "-xf", str(archive), "-C", str(dest)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "tar extraction failed").strip())

    pmx = [
        str(p.relative_to(dest))
        for p in dest.rglob("*")
        if p.is_file() and p.suffix.lower() in (".pmx", ".pmd")
    ]
    readmes = [
        str(p.relative_to(dest))
        for p in dest.rglob("*")
        if p.is_file()
        and p.suffix.lower() in (".txt", ".md")
        and any(k in p.name.lower() for k in README_KEYWORDS)
    ]
    return {"files": sum(1 for p in dest.rglob("*") if p.is_file()), "pmx": pmx, "readmes": readmes}


def classify_pmx(path: Path, root: Path) -> dict[str, Any]:
    rel = str(path.relative_to(root))
    lower = rel.lower()
    skip_reasons = [k for k in SKIP_KEYWORDS if k.lower() in lower]
    size = path.stat().st_size
    # 主模型通常是最大 PMX；武器/道具/辅助骨文件名和体积都会暴露。
    score = size
    if skip_reasons:
        score *= 0.05
    if any(k in rel for k in ("主模型", "本体", "正常", "完整版")):
        score *= 1.2
    return {
        "path": str(path),
        "relativePath": rel,
        "bytes": size,
        "mb": round(size / 1048576, 2),
        "skipKeywords": skip_reasons,
        "score": round(score),
        "recommended": not skip_reasons,
    }


def scan_pmx(root: Path) -> list[dict[str, Any]]:
    if not root.exists():
        return []
    return [classify_pmx(p, root) for p in root.rglob("*") if p.suffix.lower() in (".pmx", ".pmd")]


def read_readme(path: Path, max_chars: int = 6000) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "shift_jis"):
        try:
            return raw.decode(enc)[:max_chars]
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")[:max_chars]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--include-existing-extracted", action="store_true")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    source_root = Path(args.source_root)
    work_root = Path(args.work_root)
    extract_root = work_root / "extracted"
    extract_root.mkdir(parents=True, exist_ok=True)

    archives: list[dict[str, Any]] = []
    unsupported: list[dict[str, Any]] = []

    for archive in sorted(source_root.glob("*")):
        if not archive.is_file():
            continue
        ext = archive.suffix.lower()
        if ext == ".zip":
            digest = hashlib.sha1(archive.name.encode("utf-8")).hexdigest()[:8]
            dest = extract_root / f"{safe_stem(archive.stem)}_{digest}"
            item: dict[str, Any] = {
                "archive": str(archive),
                "name": archive.name,
                "mb": round(archive.stat().st_size / 1048576, 2),
                "destination": str(dest),
            }
            try:
                if dest.exists() and any(dest.rglob("*.pmx")):
                    item["status"] = "already_extracted"
                    item["pmx"] = [
                        str(p.relative_to(dest)) for p in dest.rglob("*")
                        if p.suffix.lower() in (".pmx", ".pmd")
                    ]
                else:
                    result = extract_zip(archive, dest)
                    item.update(status="extracted", **result)
            except Exception as exc:  # noqa: BLE001
                item["status"] = "error"
                item["error"] = f"{type(exc).__name__}: {exc}"
            archives.append(item)
        elif ext in (".rar", ".7z"):
            digest = hashlib.sha1(archive.name.encode("utf-8")).hexdigest()[:8]
            dest = extract_root / f"{safe_stem(archive.stem)}_{digest}"
            item = {
                "archive": str(archive),
                "name": archive.name,
                "mb": round(archive.stat().st_size / 1048576, 2),
                "destination": str(dest),
            }
            try:
                if dest.exists() and any(dest.rglob("*.pmx")):
                    item["status"] = "already_extracted"
                    item["pmx"] = [
                        str(p.relative_to(dest)) for p in dest.rglob("*")
                        if p.suffix.lower() in (".pmx", ".pmd")
                    ]
                else:
                    item.update(status="extracted_with_tar", **extract_with_system_tar(archive, dest))
                archives.append(item)
            except Exception as exc:  # noqa: BLE001
                item["status"] = "error"
                item["error"] = f"{type(exc).__name__}: {exc}"
                archives.append(item)
                unsupported.append({
                    "archive": str(archive),
                    "name": archive.name,
                    "reason": str(exc),
                })

    scan_roots = [extract_root]
    existing_root = source_root / "_解压"
    if args.include_existing_extracted and existing_root.exists():
        scan_roots.append(existing_root)

    candidates: list[dict[str, Any]] = []
    for scan_root in scan_roots:
        for pmx in scan_pmx(scan_root):
            pmx["scanRoot"] = str(scan_root)
            candidates.append(pmx)

    # 每个来源目录中分数最高的非跳过 PMX 标记为建议主模型。
    by_parent_group: dict[str, list[dict[str, Any]]] = {}
    for item in candidates:
        key = str(Path(item["path"]).parent)
        by_parent_group.setdefault(key, []).append(item)
    for items in by_parent_group.values():
        valid = [x for x in items if x["recommended"]]
        if valid:
            best = max(valid, key=lambda x: x["score"])
            best["suggestedMain"] = True

    readmes: list[dict[str, Any]] = []
    for scan_root in scan_roots:
        for path in scan_root.rglob("*"):
            if path.is_file() and path.suffix.lower() in (".txt", ".md"):
                lower = path.name.lower()
                if any(k in lower for k in README_KEYWORDS):
                    readmes.append({
                        "path": str(path),
                        "relativePath": str(path.relative_to(scan_root)),
                        "text": read_readme(path),
                    })

    report = {
        "sourceRoot": str(source_root),
        "workRoot": str(work_root),
        "archives": archives,
        "unsupportedArchives": unsupported,
        "pmxCandidates": candidates,
        "readmes": readmes,
    }
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"archives={len(archives)} unsupported={len(unsupported)} pmx={len(candidates)}")
    for item in candidates:
        flag = "MAIN?" if item.get("suggestedMain") else ("SKIP" if item["skipKeywords"] else "pmx")
        print(f"[{flag}] {item['mb']:>7.2f}MB {item['relativePath'][:120]}")
    for item in unsupported:
        print(f"[UNSUPPORTED] {item['name']}")
    print(f"report={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
