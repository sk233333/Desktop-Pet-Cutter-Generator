#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人设 / 记忆 skill：声明式 JSON，可安装、可替换，零可执行代码。

存放：``<config>/skills/<kind>/<name>.json``（0600）。``agent.json`` 的
``skills.persona`` / ``skills.memory`` 选择要用的 skill；缺省时默认选中
``persona_form`` / ``memory_default``，显式空串 = 关闭。

本模块只读 / 写本机 JSON：不 ``exec``、不 ``eval``、不加载任意 Python，
避免把配置目录变成代码执行面。零 Qt、零网络。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

SPEC = "desktop_pet_skill"
SPEC_VERSION = "1.0"
KINDS = ("persona", "memory")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
FIELD_KEYS = {"spec", "spec_version", "kind", "name", "title", "prompt",
              "params"}
PARAM_KEYS = {
    "persona": {"suppress_lore", "emphasize_form"},
    "memory": {"distill_every", "recall"},
}
MAX_PROMPT = 300
MAX_TITLE = 60
MIN_DISTILL = 1
MAX_DISTILL = 50

BUILTIN = {
    ("persona", "persona_form"): {
        "spec": SPEC, "spec_version": SPEC_VERSION, "kind": "persona",
        "name": "persona_form", "title": "性格形式优先",
        "prompt": "只表现性格与说话形式，不展开身世、来历或情节。",
        "params": {"suppress_lore": True, "emphasize_form": True},
    },
    ("persona", "persona_full"): {
        "spec": SPEC, "spec_version": SPEC_VERSION, "kind": "persona",
        "name": "persona_full", "title": "性格 + 故事",
        "prompt": "",
        "params": {"suppress_lore": False, "emphasize_form": False},
    },
    ("memory", "memory_default"): {
        "spec": SPEC, "spec_version": SPEC_VERSION, "kind": "memory",
        "name": "memory_default", "title": "默认冷层节奏",
        "prompt": "", "params": {},
    },
    ("memory", "memory_every_turn"): {
        "spec": SPEC, "spec_version": SPEC_VERSION, "kind": "memory",
        "name": "memory_every_turn", "title": "每轮蒸馏",
        "prompt": "", "params": {"distill_every": 1},
    },
}


def default_root() -> Path:
    try:
        from .user_data import config_root
    except ImportError:
        from user_data import config_root
    return config_root() / "skills"


def valid_name(name) -> bool:
    return isinstance(name, str) and bool(NAME_RE.fullmatch(name))


def normalize_skill(raw) -> dict | None:
    """封闭白名单校验；任一未知字段 / 非法类型整份作废。"""
    if not isinstance(raw, dict):
        return None
    if set(raw) - FIELD_KEYS:
        return None
    if raw.get("spec") != SPEC:
        return None
    version = raw.get("spec_version")
    if not isinstance(version, str) or version.split(".")[0] != "1":
        return None
    kind = raw.get("kind")
    if kind not in KINDS:
        return None
    name = raw.get("name")
    if not valid_name(name):
        return None
    title = raw.get("title")
    if title is not None and (not isinstance(title, str)
                              or len(title) > MAX_TITLE):
        return None
    prompt = raw.get("prompt")
    if prompt is not None and (not isinstance(prompt, str)
                               or len(prompt) > MAX_PROMPT):
        return None
    params = raw.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict) or set(params) - PARAM_KEYS[kind]:
        return None

    skill = {"spec": SPEC, "spec_version": SPEC_VERSION, "kind": kind,
             "name": name, "params": {}}
    if isinstance(title, str) and title.strip():
        skill["title"] = title.strip()
    if isinstance(prompt, str) and prompt.strip():
        skill["prompt"] = prompt.strip()
    if kind == "persona":
        for key in ("suppress_lore", "emphasize_form"):
            if key in params:
                if not isinstance(params[key], bool):
                    return None
                skill["params"][key] = params[key]
    else:
        if "distill_every" in params:
            value = params["distill_every"]
            if isinstance(value, bool) or not isinstance(value, int):
                return None
            if not MIN_DISTILL <= value <= MAX_DISTILL:
                return None
            skill["params"]["distill_every"] = value
        if "recall" in params:
            if not isinstance(params["recall"], bool):
                return None
            skill["params"]["recall"] = params["recall"]
    return skill


def skill_path(kind, name, root=None) -> Path | None:
    if kind not in KINDS or not valid_name(name):
        return None
    base = Path(root) if root else default_root()
    return base / kind / f"{name}.json"


def _read_skill(path: Path) -> dict | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return normalize_skill(raw)


def list_skills(kind=None, root=None) -> list[dict]:
    """内置 + 已安装；同名安装文件覆盖内置。"""
    found: dict[tuple[str, str], dict] = {}
    for (builtin_kind, name), skill in BUILTIN.items():
        if kind and builtin_kind != kind:
            continue
        found[(builtin_kind, name)] = dict(skill, builtin=True)
    base = Path(root) if root else default_root()
    for each in KINDS:
        if kind and each != kind:
            continue
        try:
            files = sorted((base / each).glob("*.json"))
        except OSError:
            continue
        for path in files:
            skill = _read_skill(path)
            if skill and skill["kind"] == each:
                found[(skill["kind"], skill["name"])] = dict(
                    skill, builtin=False)
    return [found[key] for key in sorted(found)]


def load_skill(kind, name, root=None) -> dict | None:
    if kind not in KINDS or not valid_name(name):
        return None
    path = skill_path(kind, name, root)
    if path is not None:
        skill = _read_skill(path)
        if skill and skill["kind"] == kind:
            return skill
    builtin = BUILTIN.get((kind, name))
    return dict(builtin) if builtin else None


def install_skill(source, root=None) -> tuple[bool, str]:
    """从 JSON 文件安装；返回 ``(ok, name_or_error)``。只接受声明式 schema。"""
    try:
        raw = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"读取失败：{exc}"
    skill = normalize_skill(raw)
    if skill is None:
        return False, "格式不合规"
    path = skill_path(skill["kind"], skill["name"], root)
    if path is None:
        return False, "名称不合规"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(skill, ensure_ascii=False, indent=2) + "\n")
            os.replace(tmp, path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError as exc:
        return False, f"写入失败：{exc}"
    return True, skill["name"]


def uninstall_skill(kind, name, root=None) -> bool:
    """只删已安装文件；内置 skill 不落盘，返回 False。"""
    path = skill_path(kind, name, root)
    if path is None or not path.exists():
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def selected_name(cfg, kind) -> str:
    block = cfg.get("skills") if isinstance(cfg, dict) else None
    name = block.get(kind) if isinstance(block, dict) else None
    return name.strip() if isinstance(name, str) else ""


def selected_skill(cfg, kind, root=None) -> dict | None:
    name = selected_name(cfg, kind)
    return load_skill(kind, name, root) if name else None


def persona_overlay(cfg, root=None) -> str:
    skill = selected_skill(cfg, "persona", root)
    return str(skill.get("prompt") or "") if skill else ""


def suppress_lore(cfg, root=None) -> bool:
    skill = selected_skill(cfg, "persona", root)
    if not skill:
        return False
    return (skill.get("params") or {}).get("suppress_lore") is True


def memory_distill_every(cfg, default: int, root=None) -> int:
    skill = selected_skill(cfg, "memory", root)
    value = (skill.get("params") or {}).get("distill_every") if skill else None
    try:
        every = int(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_DISTILL, min(MAX_DISTILL, every))


def memory_recall_enabled(cfg, root=None) -> bool:
    skill = selected_skill(cfg, "memory", root)
    if not skill:
        return True
    return (skill.get("params") or {}).get("recall") is not False