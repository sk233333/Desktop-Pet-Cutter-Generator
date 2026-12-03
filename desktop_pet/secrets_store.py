#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API key 解析：环境变量优先，钥匙串 / 0600 文件 / AI 接口本地 key 依次兜底。

默认路径与旧版一致：只读 ``chat.key_env`` 指向的环境变量，不 import
任何第三方库。只有 ``chat.keyring is True`` 时才尝试 ``keyring``（未安装
则静默跳过）；只有 ``chat.key_file`` 非空时才读文件，且 POSIX 下文件权限
必须不向 group / others 开放，否则拒绝读取。最后才尝试 ``ai_motion.json``
里的 ``api_key``，且要求 ``key_env`` 与之一致。三级后备都不会覆盖环境变量。
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
from pathlib import Path

SERVICE = "desktop_pet"


def _chat(cfg) -> dict:
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    return chat if isinstance(chat, dict) else {}


def key_env_name(cfg) -> str:
    name = str(_chat(cfg).get("key_env") or "DESKTOP_PET_API_KEY").strip()
    return name or "DESKTOP_PET_API_KEY"


def _keyring_key(chat: dict, name: str) -> str:
    if chat.get("keyring") is not True:
        return ""
    try:
        import keyring  # 可选依赖：未安装时静默回退
        return keyring.get_password(SERVICE, name) or ""
    except Exception:                     # noqa: BLE001 - 钥匙串不可用不算错误
        return ""


def _file_key(chat: dict) -> str:
    raw = str(chat.get("key_file") or "").strip()
    if not raw:
        return ""
    path = Path(os.path.expanduser(raw))
    try:
        if not path.is_file():
            return ""
        if os.name == "posix":
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & 0o077:              # 必须是 0600（或更严）
                return ""
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _ai_motion_key(cfg) -> str:
    """对话 key_env 与 ai_motion.json 一致时，复用模型接口保存的本地 key。

    只在环境变量 / 钥匙串 / 0600 文件都没有时兜底；key_env 不一致不跨用，
    避免把另一套服务的 key 发到当前地址。
    """
    name = key_env_name(cfg)
    try:
        from .user_data import resolve_config
    except ImportError:
        from user_data import resolve_config
    path = resolve_config("ai_motion.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    motion_env = str(data.get("key_env") or "DESKTOP_PET_AI_MOTION_KEY").strip()
    if name != motion_env:
        return ""
    key = data.get("api_key")
    return key.strip() if isinstance(key, str) else ""


def resolve_key(cfg) -> str:
    """环境变量 > 钥匙串 > 0600 文件 > AI 接口本地 key；都没有返回空串。"""
    chat = _chat(cfg)
    if chat.get("profile_key_only"):
        # 专家席优先使用配置专属文件；不继承全局 Key 或 AI 动作凭据。
        name = str(chat.get("key_env") or "").strip()
        return _file_key(chat) if chat.get("key_file") else os.environ.get(name, "")
    name = key_env_name(cfg)
    env = os.environ.get(name, "")
    if env:
        return env
    return _keyring_key(chat, name) or _file_key(chat) or _ai_motion_key(cfg)


def key_source(cfg) -> str:
    """只返回当前生效来源：env / keyring / file / ai_motion / none。"""
    chat = _chat(cfg)
    name = key_env_name(cfg)
    if os.environ.get(name, ""):
        return "env"
    if _keyring_key(chat, name):
        return "keyring"
    if _file_key(chat):
        return "file"
    if _ai_motion_key(cfg):
        return "ai_motion"
    return "none"


def key_source_report(cfg) -> dict:
    """给 UI 的来源检查：只回布尔与路径，不回 key 内容。"""
    chat = _chat(cfg)
    name = key_env_name(cfg)
    env_set = bool(os.environ.get(name, ""))
    keyring_enabled = chat.get("keyring") is True
    keyring_available = importlib.util.find_spec("keyring") is not None
    ring_key = _keyring_key(chat, name) if keyring_enabled else ""
    file_key = _file_key(chat)
    motion_key = _ai_motion_key(cfg)
    if env_set:
        source = "env"
    elif ring_key:
        source = "keyring"
    elif file_key:
        source = "file"
    elif motion_key:
        source = "ai_motion"
    else:
        source = "none"
    return {
        "env_name": name,
        "env_set": env_set,
        "keyring_enabled": keyring_enabled,
        "keyring_available": keyring_available,
        "key_file": str(chat.get("key_file") or "").strip(),
        "key_file_ok": bool(file_key),
        "ai_motion_key": bool(motion_key),
        "source": source,
    }
