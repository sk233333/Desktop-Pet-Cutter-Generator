#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""已保存的模型连接配置：只存地址 / 模型 / 环境变量名，不存 key。

默认路径 ``~/.config/desktop_pet/model_profiles.json``，原子写、0600；
可用 ``DESKTOP_PET_MODEL_PROFILES`` 覆盖（测试用）。Qt-free。

每个配置可选一份本地密钥文件（``keys/<配置名>.key``，0600），配置里只记
``key_file`` 路径；任意多个模型都能各用各的 key，而配置本身仍无 key 明文。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

FIELDS = ("base_url", "model", "key_env", "provider", "profile", "key_file")
MAX_NAME = 40


def profiles_path() -> Path:
    env = os.environ.get("DESKTOP_PET_MODEL_PROFILES", "")
    if env:
        return Path(os.path.expanduser(env))
    return Path.home() / ".config" / "desktop_pet" / "model_profiles.json"


def _clean_name(name) -> str:
    text = str(name or "").strip()
    if not text:
        raise ValueError("配置名不能为空")
    return text[:MAX_NAME]


def _clean_entry(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    out = {}
    for key in FIELDS:
        val = data.get(key)
        if isinstance(val, str):
            val = val.strip()
            if val:
                out[key] = val
    return out


def load_profiles(path=None) -> dict[str, dict]:
    target = Path(path) if path else profiles_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        return {}
    out = {}
    for name, entry in rows.items():
        try:
            key = _clean_name(name)
        except ValueError:
            continue
        clean = _clean_entry(entry)
        if clean:
            out[key] = clean
    return out


def save_profiles(profiles, path=None) -> Path:
    target = Path(path) if path else profiles_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = {}
    for name, entry in (profiles or {}).items():
        key = _clean_name(name)
        clean = _clean_entry(entry)
        if clean:
            rows[key] = clean
    payload = json.dumps({"version": 1, "profiles": rows},
                         ensure_ascii=False, indent=2, sort_keys=True)
    tmp = target.with_name(f"{target.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload + "\n")
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def upsert_profile(name, entry, path=None) -> dict[str, dict]:
    profiles = load_profiles(path)
    profiles[_clean_name(name)] = _clean_entry(entry)
    save_profiles(profiles, path)
    return profiles


def delete_profile(name, path=None) -> dict[str, dict]:
    profiles = load_profiles(path)
    key = str(name or "").strip()
    profiles.pop(key, None)
    save_profiles(profiles, path)
    delete_key(key, path)
    return profiles


def keys_dir(path=None) -> Path:
    """密钥文件目录：与配置同级的 ``keys/``。"""
    base = Path(path).parent if path else profiles_path().parent
    return base / "keys"


def key_path(name, path=None) -> Path:
    """配置名 → 密钥文件路径；文件名去掉特殊字符并带短哈希防重名。"""
    text = str(name or "").strip()
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", text)[:32] or "profile"
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return keys_dir(path) / f"{safe}-{digest}.key"


def save_key(name, key, path=None) -> str:
    """写入该配置的 0600 密钥文件；key 为空则删除。返回路径（空串表示没有）。"""
    target = key_path(name, path)
    text = str(key or "").strip()
    if not text:
        delete_key(name, path)
        return ""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return str(target)


def load_key(name, path=None) -> str:
    target = key_path(name, path)
    try:
        return target.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def delete_key(name, path=None) -> None:
    try:
        key_path(name, path).unlink()
    except OSError:
        pass


def profile_names(path=None) -> list[str]:
    return sorted(load_profiles(path))
