"""数据备份：每天自动备份数据库文件，以及完整备份（JSON）的读写。"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from . import __version__
from .db import BACKUP_FORMAT, Database

AUTO_PREFIX = "gym_boy_"
AUTO_KEEP = 10


def auto_backup(db: Database, backup_dir: str | Path, keep: int = AUTO_KEEP,
                today: date | None = None) -> Path | None:
    """每天第一次调用时把数据库复制为 backup_dir/gym_boy_YYYYMMDD.db，只保留最近 keep 份。

    当天已备份过则不再覆盖（保留当天开始使用前的数据），返回 None。
    """
    backup_dir = Path(backup_dir)
    target = backup_dir / f"{AUTO_PREFIX}{(today or date.today()):%Y%m%d}.db"
    if target.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    db.backup_to(target)
    for old in sorted(backup_dir.glob(f"{AUTO_PREFIX}*.db"))[:-keep]:
        old.unlink()
    return target


def snapshot(db: Database, backup_dir: str | Path, reason: str) -> Path:
    """立即备份一份带时间戳的数据库副本（不参与自动清理），例如恢复数据前留底。"""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{reason}_{datetime.now():%Y%m%d_%H%M%S}.db"
    db.backup_to(target)
    return target


def save_full(db: Database, path: str | Path) -> dict:
    """把全部数据写成完整备份文件，返回写入的数据。"""
    data = db.dump()
    data["app_version"] = __version__
    data["exported_at"] = datetime.now().isoformat(timespec="seconds")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def load_full(path: str | Path) -> dict:
    """读取完整备份文件（只检查格式，内容在 Database.restore 中校验）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("文件不是有效的 JSON") from None
    if not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT:
        raise ValueError("这不是 Gym Boy 的完整备份文件。\n"
                         "“导出”功能生成的 JSON 只用于查看和分析，恢复请使用“文件 → 完整备份…”生成的文件。")
    return data
