#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 SKU 的长期记忆：用户层、显式触发、原子写、不喂词表。

落点 ``~/.config/desktop_pet/memory/<sku>.json``；不走
``upgrade_core.commit_changes()``，也不改 manifest / schema。
只有用户说出显式触发词（「记住…」）才写；读取失败按空记忆处理，
不把异常带进对话链路。治理窗口 ``memory_ui`` 只通过本模块查看 / 编辑 /
删除同一份 0600 文件，不新增状态源、不碰 manifest / arbiter。
本模块零 Qt、零第三方依赖。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

TRIGGERS = ("请记住", "帮我记住", "记住", "记一下")
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
MAX_ENTRIES = 50
MAX_TEXT = 200
WARN_DEDUP: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "memory"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def pet_key(sku, stem="") -> str:
    """把「SKU + stem」拼成可落盘的键；没有 stem 时退回 SKU。

    记忆 / 聊天记录都按这个键落盘，保证同 SKU 的多只桌宠各存各的。
    """
    sku, stem = str(sku or "").strip(), str(stem or "").strip()
    return f"{sku}--{stem}" if sku and stem else sku


def memory_path(sku, root=None) -> Path | None:
    """sku 不合法时返回 None（调用侧静默跳过，不写任何文件）。"""
    if not valid_sku(sku):
        return None
    return Path(root) / f"{sku}.json" if root else default_root() / f"{sku}.json"


def _warn(key: str, msg: str) -> None:
    """同一 sku 只提醒一次，避免每轮对话刷屏。"""
    if key in WARN_DEDUP:
        return
    WARN_DEDUP.add(key)
    print(f"[memory] {msg}", file=sys.stderr)


def load_memory(sku, root=None) -> list[dict]:
    """读结构化条目；文件缺失 / 损坏 / 结构不对一律返回空列表。"""
    p = memory_path(sku, root)
    if p is None:
        _warn(f"sku:{sku}", f"SKU 名不合法，跳过长期记忆：{sku!r}")
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        _warn(str(p), f"记忆读取失败，按空处理：{exc}")
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    out: list[dict] = []
    for item in entries:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            out.append({"text": item["text"], "at": str(item.get("at") or "")})
    return out


def _write_entries(sku, entries: list[dict], p: Path) -> bool:
    """原子写回；没有剩余条目时直接删文件。"""
    if not entries:
        try:
            p.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            _warn(f"clear:{p}", f"记忆删除失败：{exc}")
            return False
        return True
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"sku": sku, "entries": entries},
                                  ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"write:{p}", f"记忆写盘失败：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def extract_trigger(text) -> str | None:
    """只有「记住…」这类显式触发才返回待记内容，其余一律 None。"""
    s = (text or "").strip() if isinstance(text, str) else ""
    for trigger in TRIGGERS:
        if s.startswith(trigger):
            rest = s[len(trigger):].lstrip("：:，, 。").strip()
            return rest[:MAX_TEXT] or None
    return None


def append_memory(sku, text, root=None, now=None) -> dict | None:
    """追加一条记忆；重复内容不写。成功返回条目，失败 / 跳过返回 None。"""
    text = (text or "").strip()[:MAX_TEXT] if isinstance(text, str) else ""
    if not text:
        return None
    p = memory_path(sku, root)
    if p is None:
        _warn(f"sku:{sku}", f"SKU 名不合法，跳过长期记忆：{sku!r}")
        return None
    entries = load_memory(sku, root)
    if any(e.get("text") == text for e in entries):
        return None
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    entry = {"text": text, "at": at}
    entries.append(entry)
    if not _write_entries(sku, entries[-MAX_ENTRIES:], p):
        return None
    return entry


def update_entry(sku, index, text, root=None) -> bool:
    """改一条记忆的正文（时间戳不动）；越界 / 空文本 / 与其它条目重复返回 False。"""
    text = (text or "").strip()[:MAX_TEXT] if isinstance(text, str) else ""
    if not text:
        return False
    p = memory_path(sku, root)
    if p is None:
        return False
    entries = load_memory(sku, root)
    try:
        index = int(index)
    except (TypeError, ValueError):
        return False
    if not 0 <= index < len(entries):
        return False
    if entries[index].get("text") == text:
        return False
    if any(e.get("text") == text for i, e in enumerate(entries) if i != index):
        return False
    entries[index] = {"text": text, "at": entries[index].get("at") or ""}
    return _write_entries(sku, entries, p)


def delete_entries(sku, indices, root=None) -> bool:
    """按 ``load_memory()`` 的下标删除指定条目；删空时连带删文件。"""
    picked = {int(i) for i in (indices or ()) if int(i) >= 0}
    if not picked:
        return False
    p = memory_path(sku, root)
    if p is None:
        return False
    entries = load_memory(sku, root)
    kept = [e for i, e in enumerate(entries) if i not in picked]
    if len(kept) == len(entries):
        return False
    return _write_entries(sku, kept, p)


def clear_memory(sku, root=None) -> bool:
    """删除该 SKU 的记忆文件；不存在返回 False。"""
    p = memory_path(sku, root)
    if p is None:
        return False
    try:
        p.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        _warn(f"clear:{p}", f"记忆删除失败：{exc}")
        return False
    return True


def _is_episode_file(name: str) -> bool:
    """episodes 文件（``<scope>__owner|__meeting|__pet__x``）不是桌宠键。"""
    return (name.endswith(("__owner", "__meeting"))
            or "__pet__" in name)


def list_skus(root=None) -> list[str]:
    """有记忆文件的桌宠键（按文件名，排序后返回）。"""
    d = Path(root) if root else default_root()
    try:
        names = [p.stem for p in d.iterdir() if p.suffix == ".json"]
    except OSError:
        return []
    return sorted(n for n in names
                  if valid_sku(n) and not _is_episode_file(n))


def memory_lines(entries, limit: int = 8) -> list[str]:
    """给 system prompt 的结构化短句；不存也不回放聊天全文。"""
    out = []
    for e in (entries or [])[-max(0, int(limit)):]:
        text = e.get("text") if isinstance(e, dict) else None
        if isinstance(text, str) and text.strip():
            out.append(text.strip())
    return out
