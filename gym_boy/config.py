"""程序配置：主要是用户指定的数据目录。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CONFIG_FILENAME = "config.json"


def app_base() -> Path:
    """程序所在目录：打包后为可执行文件旁，开发时为项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def config_path() -> Path:
    """配置文件路径。打包后写到 %APPDATA%\\GymBoy（避免 Program Files 无写权限）；开发时写在项目根目录。"""
    if getattr(sys, "frozen", False):
        root = Path(os.environ.get("APPDATA") or Path.home()) / "GymBoy"
        root.mkdir(parents=True, exist_ok=True)
        return root / CONFIG_FILENAME
    return app_base() / CONFIG_FILENAME


def load() -> dict:
    path = config_path()
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_data_dir() -> Path | None:
    """已配置且存在的数据目录；未配置或不存在返回 None。"""
    raw = load().get("data_dir")
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_dir() else None


def set_data_dir(path: str | Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    data = load()
    data["data_dir"] = str(path.resolve())
    save(data)
    return path


def legacy_data_dir() -> Path | None:
    """旧版默认位置（项目/程序目录下的 data/），若已有数据库则返回，便于首次迁移。"""
    path = app_base() / "data"
    if (path / "gym_boy.db").exists() or (path / "demo.db").exists():
        return path
    return None
