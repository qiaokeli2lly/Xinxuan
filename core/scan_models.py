"""增量扫描 shell/assets/live2d/ 下的 .model3.json，刷新 models_config.json。

与 shell/tools/scan_live2d.py 的区别：
  - 读现有配置，只保留「磁盘上真实存在」的模型；幽灵路径直接剔除
  - 保持原有的 active_model 不变（除非原路径已不存在）
  - 纯 stdlib，无第三方依赖，可被后端作为模块 import

用法：
    python core/scan_models.py          # 独立运行
或在 Python 中：
    from scan_models import run_scan; run_scan()
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SHELL_ROOT = Path(__file__).resolve().parent.parent / "shell"
ASSETS_DIR = SHELL_ROOT / "assets" / "live2d"
CONFIG_FILE = ASSETS_DIR / "models_config.json"


def _iter_models() -> list[tuple[str, str]]:
    """递归返回 (top_folder_name, relative_path) 列表。"""
    found: list[tuple[str, str]] = []
    for dirpath, _dirnames, filenames in os.walk(ASSETS_DIR):
        for fn in filenames:
            if not fn.endswith(".model3.json"):
                continue
            full = Path(dirpath) / fn
            try:
                rel = full.relative_to(ASSETS_DIR).as_posix()
            except ValueError:
                continue
            top_folder = rel.split("/", 1)[0]
            found.append((top_folder, rel))
    return sorted(set(found), key=lambda x: x[1])


def model_abs_path(path: str | None) -> Path | None:
    """把配置里的模型路径（相对 assets/live2d 或绝对路径）解析成绝对路径。"""
    if not path:
        return None
    try:
        p = Path(path)
        return p if p.is_absolute() else ASSETS_DIR / p
    except (OSError, ValueError):
        return None


def model_exists(path: str | None) -> bool:
    """模型文件是否真实存在于磁盘上（幽灵检测的唯一判据）。"""
    p = model_abs_path(path)
    if p is None:
        return False
    try:
        return p.is_file()
    except OSError:
        return False


def load_config() -> dict:
    """读取当前 models_config.json；缺失或损坏时返回空配置。"""
    if not CONFIG_FILE.exists():
        return {"active_model": "", "models": []}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            models = [m for m in data.get("models", [])
                      if isinstance(m, dict) and m.get("path")]
            return {"active_model": data.get("active_model", "") or "",
                    "models": models}
    except (json.JSONDecodeError, OSError):
        pass
    return {"active_model": "", "models": []}


def run_scan() -> dict:
    """执行扫描并清理幽灵模型，返回 {added, removed, total, active}。"""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    data = load_config()
    existing: dict = {m["path"]: m for m in data["models"]}
    active_model = data["active_model"]

    # 1) 数据一致性校验：配置里存在、但磁盘上找不到的路径直接剔除
    removed = 0
    for path in list(existing.keys()):
        if not model_exists(path):
            existing.pop(path, None)
            removed += 1

    # 2) 追加磁盘上新发现的模型
    discovered = _iter_models()
    added = 0
    for name, path in discovered:
        if path in existing:
            continue
        existing[path] = {"name": name, "path": path}
        added += 1

    # 3) 激活模型被删 / 为空时，自动回退到列表第一个
    if active_model not in existing and existing:
        active_model = next(iter(existing))
    if not active_model and existing:
        active_model = next(iter(existing))

    models_list = list(existing.values())
    models_list.sort(key=lambda m: m["name"])

    config = {
        "active_model": active_model,
        "models": models_list,
    }
    CONFIG_FILE.write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"发现 {added} 个新模型，剔除 {removed} 个幽灵模型，"
          f"当前共 {len(models_list)} 个")
    return {"added": added, "removed": removed,
            "total": len(models_list), "active": active_model}


def sync_live2d_models() -> dict:
    """同步入口：扫描 assets/live2d/ 并刷新 models_config.json。

    保留仍然有效的已有配置（含 active_model），剔除幽灵模型，追加新模型。
    """
    return run_scan()


if __name__ == "__main__":
    sync_live2d_models()
