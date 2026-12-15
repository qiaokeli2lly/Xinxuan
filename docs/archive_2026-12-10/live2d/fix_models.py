"""模型配置自动修复脚本：把未注册到 model3.json 的 .exp3.json 表情文件补上。

安全策略：
  - 修改前先备份原文件为 xxx.model3.json.bak，已存在备份则跳过（防重复注入）。
  - 只增不改原有字段，原 JSON 结构里的任何其他字段都原封不动。
  - Expressions 字段在 FileReferences 内部（Live2D Cubism 规范），若缺失则新建空列表。

用法：
    python core/fix_models.py
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

SHELL_ROOT = Path(__file__).resolve().parent.parent / "shell"
ASSETS_DIR = SHELL_ROOT / "assets" / "live2d"


def _iter_model_files() -> list[Path]:
    return sorted(ASSETS_DIR.rglob("*.model3.json"))


def _scan_exp3(model_dir: Path) -> list[Path]:
    """递归找出模型所在目录下所有 .exp3.json。"""
    return sorted(model_dir.rglob("*.exp3.json"))


def _expression_name(exp_path: Path) -> str:
    return exp_path.name.removesuffix(".exp3.json")


def _expression_file_rel(exp_path: Path, model_dir: Path) -> str:
    return exp_path.relative_to(model_dir).as_posix()


def fix_one(model_file: Path) -> dict:
    """修复一个 model3.json，返回 {'added': int, 'skipped': bool, 'error': str|None}。"""
    bak = model_file.with_suffix(model_file.suffix + ".bak")
    if bak.exists():
        return {"added": 0, "skipped": True, "error": None}

    model_dir = model_file.parent

    try:
        text = model_file.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, json.JSONDecodeError) as e:
        return {"added": 0, "skipped": False, "error": f"读取失败: {e}"}

    refs = data.setdefault("FileReferences", {})
    if not isinstance(refs, dict):
        return {"added": 0, "skipped": False, "error": "FileReferences 不是 dict"}

    expressions = refs.get("Expressions")
    if expressions is None:
        expressions = []
        refs["Expressions"] = expressions
    if not isinstance(expressions, list):
        return {"added": 0, "skipped": False, "error": "Expressions 不是 list"}

    # 用 (File, Name) 去重索引，避免列表里重复追加
    existing = set()
    for item in expressions:
        if not isinstance(item, dict):
            continue
        f = item.get("File", "")
        n = item.get("Name", "")
        if f or n:
            existing.add((f, n))

    exp3_files = _scan_exp3(model_dir)
    added = 0
    for exp in exp3_files:
        rel_file = _expression_file_rel(exp, model_dir)
        name = _expression_name(exp)
        if (rel_file, name) in existing:
            continue
        # 也允许仅有 file 或仅有 name 的情况命中（兼容已有不完整条目）
        if any(item.get("File") == rel_file for item in expressions
               if isinstance(item, dict)):
            continue
        expressions.append({"Name": name, "File": rel_file})
        existing.add((rel_file, name))
        added += 1

    if added == 0:
        return {"added": 0, "skipped": False, "error": None}

    # 先备份原文件，再写回
    try:
        shutil.copy2(model_file, bak)
    except OSError as e:
        return {"added": 0, "skipped": False, "error": f"备份失败: {e}"}

    try:
        model_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as e:
        return {"added": 0, "skipped": False, "error": f"写入失败: {e}"}

    return {"added": added, "skipped": False, "error": None}


def run_all() -> dict:
    models = _iter_model_files()
    total_added = 0
    modified: list[tuple[str, int]] = []
    skipped = 0
    errors: list[tuple[str, str]] = []

    for mf in models:
        rel = mf.relative_to(ASSETS_DIR).as_posix()
        res = fix_one(mf)
        if res["error"]:
            errors.append((rel, res["error"]))
            continue
        if res["skipped"]:
            skipped += 1
            continue
        if res["added"] > 0:
            total_added += res["added"]
            modified.append((rel, res["added"]))
            print(f"  + {rel}: +{res['added']} 个表情")

    print(f"\n完成：共扫描 {len(models)} 个模型，修复 {len(modified)} 个，"
          f"新增 {total_added} 个表情；跳过（已有 .bak）{skipped} 个。")
    if errors:
        print("错误：")
        for path, err in errors:
            print(f"  ! {path}: {err}")
    return {
        "total_models": len(models),
        "modified": len(modified),
        "added_expressions": total_added,
        "skipped_existing_bak": skipped,
        "errors": errors,
        "details": modified,
    }


if __name__ == "__main__":
    run_all()
