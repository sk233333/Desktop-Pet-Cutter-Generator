#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用户数据目录：程序目录可整体替换，素材 / 配置放在用户目录。

- 素材：``~/.local/share/desktop_pet/assets``（可用 ``DESKTOP_PET_DATA_DIR`` 覆盖）
- 配置：``~/.config/desktop_pet``（可用 ``DESKTOP_PET_CONFIG_DIR`` 覆盖）

旧版把 ``assets/``、``agent.json`` 等放在程序目录里，升级覆盖会丢。
``ensure_migrated()`` 在启动时做一次性复制：只补用户目录里没有的文件，
旧文件原样保留，可随时回滚。
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

APP = "desktop_pet"
CURRENT_VERSION = 1
CONFIG_FILES = ("agent.json", "ai_motion.json", "ai_generate.json")


def _env_path(name: str):
    value = os.environ.get(name, "").strip()
    return Path(value).expanduser() if value else None


def data_root() -> Path:
    override = _env_path("DESKTOP_PET_DATA_DIR")
    if override:
        return override
    base = _env_path("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return base / APP


def config_root() -> Path:
    override = _env_path("DESKTOP_PET_CONFIG_DIR")
    if override:
        return override
    base = _env_path("XDG_CONFIG_HOME") or Path.home() / ".config"
    return base / APP


def assets_root() -> Path:
    return data_root() / "assets"


def pet_label(sku, stem="", root=None) -> str:
    """按素材 manifest 的 ``label`` 取桌宠真实显示名；读不到返回空串。"""
    folder = Path(root) if root else assets_root()
    try:
        data = json.loads(
            (folder / str(sku) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    want = str(stem or "")
    for item in data.get("items") or []:
        if isinstance(item, dict) and str(item.get("stem") or "") == want:
            return str(item.get("label") or "").strip()
    return ""


def program_root() -> Path:
    """程序目录（旧版数据所在地）：开发时是 desktop_pet/，打包后是 _internal/。"""
    return Path(__file__).resolve().parent


def resolve_config(name: str) -> Path:
    """新路径优先；新路径没有时回退旧程序目录，便于平滑升级。"""
    new = config_root() / name
    if new.exists():
        return new
    legacy = program_root() / name
    return legacy if legacy.exists() else new


def _copy_missing(src: Path, dst: Path) -> bool:
    if not src.exists() or dst.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst)
    return True


def ensure_migrated(legacy_root=None) -> dict:
    """把旧版程序目录里的素材 / 配置补到用户目录（不覆盖、不删除）。"""
    legacy = Path(legacy_root).resolve() if legacy_root else program_root()
    cfg = config_root()
    assets = assets_root()
    summary = {"assets": 0, "config": 0, "version": CURRENT_VERSION,
               "errors": []}

    old_assets = legacy / "assets"
    try:
        if old_assets.is_dir() and old_assets.resolve() != assets.resolve():
            for child in sorted(old_assets.iterdir()):
                if _copy_missing(child, assets / child.name):
                    summary["assets"] += 1
    except OSError as exc:
        summary["errors"].append(f"素材迁移失败：{exc}")

    for name in CONFIG_FILES:
        try:
            if _copy_missing(legacy / name, cfg / name):
                summary["config"] += 1
        except OSError as exc:
            summary["errors"].append(f"配置迁移失败（{name}）：{exc}")

    try:
        cfg.mkdir(parents=True, exist_ok=True)
        marker = cfg / "data_version"
        if not marker.exists():
            marker.write_text(f"{CURRENT_VERSION}\n", encoding="utf-8")
    except OSError as exc:
        summary["errors"].append(f"版本标记写入失败：{exc}")
    return summary
