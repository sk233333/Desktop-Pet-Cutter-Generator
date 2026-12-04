#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""故事层：带触发词与双门槛的按需注入，一次都不常驻。

落点 ``~/.config/desktop_pet/lore/<sku>__<stem>.json``；文件由用户自备，
本模块只读。条目走封闭白名单，未知字段 / 非法条目单独丢弃，不影响其它
条目。命中条件同时满足：

1. 当前输入里出现 ``trigger`` 之一（只扫当前输入，不做递归扫描）；
2. ``hearts >= min_hearts`` 且 ``familiarity >= min_familiarity``。

注入只拼 ``fact`` 与 ``sayable``；``unsayable`` 永远不进 prompt。
未命中时返回空串，调用侧不会产生 ``[lore]`` 段。本模块零 Qt、零网络。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SPEC = "desktop_pet_lore"
SPEC_VERSION = "1.0"
SOURCE_KINDS = ("user_explicit", "observed", "inferred")
ENTRY_KEYS = {"id", "trigger", "min_hearts", "min_familiarity",
              "fact", "sayable", "unsayable", "source"}
MAX_ENTRIES = 50
MAX_TRIGGERS = 8
MAX_TRIGGER_CHARS = 30
MAX_FACT = 240
MAX_SAYABLE = 120
MAX_UNSAYABLE = 160
MAX_ID = 64
MAX_ID_CHARS = 80
MAX_SELECT = 3
# fact 只作知识：固定守卫，避免模型把一条事实展开成没登记的第一人称身世
LORE_GUARD = ("这些只是你知道的事，不是你的身世；不要补充、展开或改写成"
              "没登记的第一人称过去，被追问细节就说不知道。")
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
WARN_DEDUP: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "lore"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def valid_stem(stem) -> bool:
    return stem in (None, "") or (isinstance(stem, str)
                                  and bool(SKU_RE.fullmatch(stem)))


def lore_path(sku, stem="", root=None) -> Path | None:
    """文件名永远只由校验过的标识符决定。"""
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    name = f"{sku}__{stem}.json" if stem else f"{sku}.json"
    return (Path(root) if root else default_root()) / name


def _warn(key: str, msg: str) -> None:
    if key in WARN_DEDUP:
        return
    WARN_DEDUP.add(key)
    print(f"[lore] {msg}", file=sys.stderr)


def _text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("text")
    return value.strip()[:limit]


def normalize_entry(raw) -> dict | None:
    """单条故事条目白名单；不合法返回 None（只丢这一条）。"""
    if not isinstance(raw, dict) or set(raw) - ENTRY_KEYS:
        return None
    eid = raw.get("id")
    if not isinstance(eid, str) or not eid.strip():
        return None
    eid = eid.strip()[:MAX_ID]
    triggers = raw.get("trigger")
    if not isinstance(triggers, list) or not 1 <= len(triggers) <= MAX_TRIGGERS:
        return None
    words: list[str] = []
    for item in triggers:
        if not isinstance(item, str):
            return None
        word = item.strip()
        if not word or len(word) > MAX_TRIGGER_CHARS:
            return None
        if word not in words:
            words.append(word)
    try:
        fact = _text(raw.get("fact"), MAX_FACT)
        sayable = _text(raw.get("sayable"), MAX_SAYABLE)
        unsayable = _text(raw.get("unsayable"), MAX_UNSAYABLE)
    except ValueError:
        return None
    if not fact:
        return None
    try:
        min_hearts = int(raw.get("min_hearts") or 0)
        min_familiarity = int(raw.get("min_familiarity") or 0)
    except (TypeError, ValueError):
        return None
    if not 0 <= min_hearts <= 5 or not 0 <= min_familiarity <= 99:
        return None
    source = raw.get("source") or "observed"
    if source not in SOURCE_KINDS:
        return None
    entry = {"id": eid, "trigger": words, "min_hearts": min_hearts,
             "min_familiarity": min_familiarity, "fact": fact,
             "sayable": sayable, "unsayable": unsayable, "source": source}
    return entry


def normalize_entries(raw) -> list[dict]:
    """接受条目数组或 ``{"entries": [...]}``；逐条校验，非法条目丢弃。"""
    if isinstance(raw, dict):
        raw = raw.get("entries")
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        entry = normalize_entry(item)
        if entry is None or entry["id"] in seen:
            continue
        seen.add(entry["id"])
        out.append(entry)
        if len(out) >= MAX_ENTRIES:
            break
    return out


def load_lore(sku, stem="", root=None) -> list[dict]:
    """读故事条目；文件缺失 / 损坏 / 顶层结构不对一律返回空列表。"""
    p = lore_path(sku, stem, root)
    if p is None:
        _warn(f"sku:{sku}", f"SKU / stem 不合法，跳过故事层：{sku!r}")
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        _warn(str(p), f"故事层读取失败，按空处理：{exc}")
        return []
    return normalize_entries(raw)


def select_lore(entries, text, hearts, familiarity,
                limit: int = MAX_SELECT) -> list[dict]:
    """按当前输入 + 双门槛筛命中条目；只扫传入的这一段输入。

    0 心时全部锁死（含已解锁条目也不注入）；``inferred`` 条目只作参考，
    不参与人格 / 关系判断，也不在这里注入。
    """
    try:
        hp = int(hearts)
    except (TypeError, ValueError):
        hp = 0
    try:
        fam = int(familiarity)
    except (TypeError, ValueError):
        fam = 0
    if hp <= 0:
        return []
    current = str(text or "")
    if not current.strip():
        return []
    try:
        cap = max(1, min(MAX_SELECT, int(limit)))
    except (TypeError, ValueError):
        cap = MAX_SELECT
    out: list[dict] = []
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("source") == "inferred":
            continue
        if hp < int(entry.get("min_hearts") or 0):
            continue
        if fam < int(entry.get("min_familiarity") or 0):
            continue
        if not any(word and word in current for word in entry.get("trigger") or []):
            continue
        out.append(entry)
        if len(out) >= cap:
            break
    return out


def lore_block(entries, text, hearts, familiarity,
               limit: int = MAX_SELECT) -> str:
    """命中的故事段：只输出 fact + sayable，``unsayable`` 永不出现。"""
    hits = select_lore(entries, text, hearts, familiarity, limit)
    if not hits:
        return ""
    lines = ["[lore]"]
    for entry in hits:
        lines.append(f"- {entry['fact']}")
        if entry.get("sayable"):
            lines.append(f"  只能这样答：{entry['sayable']}")
    lines.append(LORE_GUARD)
    return "\n".join(lines)


def lore_ids(entries) -> list[str]:
    return [str(e.get("id") or "") for e in entries or []
            if isinstance(e, dict) and e.get("id")]


def known_segments(entries, known_ids) -> list[dict]:
    """双向 0 揭短用：只取「已解锁」的条目，且去掉 unsayable。"""
    known = {str(x) for x in known_ids or []}
    out = []
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("id") not in known:
            continue
        if entry.get("source") == "inferred":
            continue
        out.append({"id": entry["id"], "sayable": entry.get("sayable") or ""})
    return out
