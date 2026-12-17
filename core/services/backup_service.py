"""本地数据备份服务。

为什么需要它：
- 记忆 / 存档 / 向量库是桌宠最核心且不可重建的用户数据；
- SQLite 处于 WAL 模式，直接复制 .db 可能漏掉 -wal 中的最新写入；
- VACUUM INTO 能生成事务一致、体积紧凑的快照（SQLite 官方推荐的在线备份方式之一）。

备份内容（默认轻量）：
- pet.db、vectors.db 的一致性快照；
- *.usearch 向量索引文件；
- manifest.json（时间、原因、文件大小、quick_check 结果）。

可选 include_media=True 时额外复制 stickers/ 与 media/（用户表情与图片）。
不备份 models/（可重新下载的嵌入模型）、tts/（可重新合成的音频缓存）、backups/ 自身。

直接运行：
    python backup_service.py            # 立即备份一次
    python backup_service.py --media    # 连同图片素材一起备份
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

try:  # 包模式（python -m services.backup_service）
    from ..config import settings
except ImportError:  # 脚本模式（cd core && python backup_data.py）
    from config import settings


BACKUP_DIRNAME = "backups"
KEEP_DEFAULT = 7
# 素材目录（相对 data dir）。models/tts 是可再生产物，不纳入。
MEDIA_DIRS = ("stickers", "media")


def _data_dir() -> Path:
    return Path(settings.pet_data_dir)


def _quote_sql_path(path: Path) -> str:
    # SQL 字符串里单引号需要双写；Windows 反斜杠不是 SQL 转义符，无需处理。
    return "'" + str(path).replace("'", "''") + "'"


def _vacuum_into(src_db: Path, dest_db: Path) -> None:
    """对在线 SQLite 做一致性快照到 dest_db（目标文件必须不存在）。"""
    if not src_db.is_file():
        raise FileNotFoundError(f"源数据库不存在: {src_db}")
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    if dest_db.exists():
        # VACUUM INTO 要求目标不存在或为空文件；加时间戳后正常不会重名，这里兜底。
        dest_db.unlink()

    conn = sqlite3.connect(str(src_db), timeout=30)
    try:
        # autocommit：VACUUM 不能在事务中执行；先把 WAL 落主库。
        conn.isolation_level = None
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.execute(f"VACUUM INTO {_quote_sql_path(dest_db)};")
    finally:
        conn.close()

    # 对备份产物做一次快速一致性检查，避免留下损坏快照。
    check = sqlite3.connect(str(dest_db), timeout=30)
    try:
        row = check.execute("PRAGMA quick_check;").fetchone()
        result = (row[0] if row else "") or ""
        if result.lower() != "ok":
            raise RuntimeError(f"备份完整性检查失败: {result}")
    finally:
        check.close()


def _copy_usearch(data_dir: Path, dest_dir: Path) -> list[str]:
    copied: list[str] = []
    for pattern in ("*.usearch", "*.usearch.*"):
        for p in data_dir.glob(pattern):
            if p.is_file():
                shutil.copy2(p, dest_dir / p.name)
                copied.append(p.name)
    return copied


def _copy_media(data_dir: Path, dest_dir: Path) -> list[str]:
    copied: list[str] = []
    for name in MEDIA_DIRS:
        src = data_dir / name
        if src.is_dir():
            dst = dest_dir / name
            shutil.copytree(src, dst, dirs_exist_ok=True)
            copied.append(name + "/")
    return copied


def _prune_old(backup_root: Path, keep: int) -> list[str]:
    """按时间戳目录名排序，仅保留最近 keep 份；返回被清理的目录名。"""
    if keep <= 0:
        return []
    dirs = sorted(
        (p for p in backup_root.iterdir() if p.is_dir() and p.name[:8].isdigit()),
        key=lambda p: p.name,
        reverse=True,
    )
    removed: list[str] = []
    for old in dirs[keep:]:
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old.name)
    return removed


def create_backup(
    reason: str = "manual",
    include_media: bool = False,
    keep: int = KEEP_DEFAULT,
) -> dict:
    """创建一份时间戳备份，返回 manifest 字典。

    备份目录：``<data>/backups/YYYYMMDD_HHMMSS_<reason>/``。
    """
    data_dir = _data_dir()
    backup_root = data_dir / BACKUP_DIRNAME
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_reason = "".join(c for c in reason if c.isalnum() or c in ("-", "_")) or "manual"
    dest_dir = backup_root / f"{stamp}_{safe_reason}"
    dest_dir.mkdir(parents=True, exist_ok=True)

    files: dict[str, int] = {}

    pet_src = data_dir / "pet.db"
    if pet_src.is_file():
        _vacuum_into(pet_src, dest_dir / "pet.db")
        files["pet.db"] = (dest_dir / "pet.db").stat().st_size

    vec_src = data_dir / "vectors.db"
    if vec_src.is_file():
        _vacuum_into(vec_src, dest_dir / "vectors.db")
        files["vectors.db"] = (dest_dir / "vectors.db").stat().st_size

    for name in _copy_usearch(data_dir, dest_dir):
        fp = dest_dir / name
        if fp.is_file():
            files[name] = fp.stat().st_size

    media_copied = _copy_media(data_dir, dest_dir) if include_media else []

    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "reason": safe_reason,
        "include_media": include_media,
        "media_dirs": media_copied,
        "files": files,
        "total_bytes": sum(files.values()),
    }
    (dest_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    removed = _prune_old(backup_root, keep)
    manifest["pruned"] = removed
    manifest["path"] = str(dest_dir)
    return manifest


def maybe_daily_backup(keep: int = KEEP_DEFAULT) -> dict | None:
    """当天已有备份则跳过；否则创建 daily 备份。任何异常只返回 None，由调用方记录。"""
    try:
        backup_root = _data_dir() / BACKUP_DIRNAME
        today = datetime.now().strftime("%Y%m%d")
        if backup_root.is_dir() and any(
            p.is_dir() and p.name.startswith(today) for p in backup_root.iterdir()
        ):
            return None
        return create_backup(reason="daily", include_media=False, keep=keep)
    except Exception as exc:  # 备份失败不能影响启动
        print(f"[backup] 每日备份失败（不影响运行）: {exc}")
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="心玄本地数据备份")
    parser.add_argument("--media", action="store_true", help="同时备份表情/图片素材")
    parser.add_argument("--keep", type=int, default=KEEP_DEFAULT, help="保留份数（默认 7）")
    parser.add_argument("--reason", default="cli", help="备份原因标记")
    args = parser.parse_args()

    manifest = create_backup(
        reason=args.reason, include_media=args.media, keep=args.keep
    )
    print(f"[backup] 完成: {manifest['path']}")
    print(f"[backup] 文件 {len(manifest['files'])} 个，"
          f"共 {manifest['total_bytes'] / 1024 / 1024:.2f} MB")
    if manifest.get("pruned"):
        print(f"[backup] 已清理旧备份: {', '.join(manifest['pruned'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
