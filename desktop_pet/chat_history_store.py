#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按桌宠（SKU + stem）的本地聊天记录：Qt-free、原子写、只存问答正文。

落点 ``~/.config/desktop_pet/chat_history/<sku>--<stem>.json``，权限 0600；
没有 stem 时退回 ``<sku>.json``。不存 key / URL / system prompt / 图名。
读取失败按空记录处理，不把异常带进对话链路。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

try:
    from .memory_store import pet_key, valid_sku
except ImportError:
    from memory_store import pet_key, valid_sku

MAX_TURNS = 200
MAX_TEXT = 500
_WARN: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "chat_history"


def history_path(sku, root=None) -> Path | None:
    """sku 不合法时返回 None（调用侧静默跳过，不写任何文件）。"""
    if not valid_sku(sku):
        return None
    return (Path(root) / f"{sku}.json") if root else (
        default_root() / f"{sku}.json")


def _warn(key: str, msg: str) -> None:
    """同一文件只提醒一次，避免每轮对话刷屏。"""
    if key in _WARN:
        return
    _WARN.add(key)
    print(f"[chat_history] {msg}", file=sys.stderr)


def _clean(value) -> str:
    return str(value or "").strip()[:MAX_TEXT]


def load_turns(sku, root=None) -> list[dict]:
    """读历史，按时间正序；文件缺失 / 损坏 / 结构不对一律返回空列表。"""
    p = history_path(sku, root)
    if p is None:
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        _warn(str(p), f"聊天记录读取失败，按空处理：{exc}")
        return []
    turns = data.get("turns") if isinstance(data, dict) else None
    if not isinstance(turns, list):
        return []
    out: list[dict] = []
    for item in turns:
        if not isinstance(item, dict):
            continue
        user, assistant = _clean(item.get("user")), _clean(item.get("assistant"))
        if user or assistant:
            out.append({"at": str(item.get("at") or ""),
                        "user": user, "assistant": assistant})
    return out


def _write_turns(sku, turns: list[dict], p: Path) -> bool:
    """原子写回；没有剩余轮次时直接删文件。"""
    if not turns:
        try:
            p.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            _warn(f"clear:{p}", f"聊天记录删除失败：{exc}")
            return False
        return True
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"sku": sku, "turns": turns},
                                  ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"write:{p}", f"聊天记录写盘失败：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def append_turn(sku, user, assistant, root=None, now=None) -> bool:
    """追加一轮问答；超过上限时只保留最近 MAX_TURNS 轮。"""
    user, assistant = _clean(user), _clean(assistant)
    if not user and not assistant:
        return False
    p = history_path(sku, root)
    if p is None:
        return False
    turns = load_turns(sku, root)
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    turns.append({"at": at, "user": user, "assistant": assistant})
    turns = turns[-MAX_TURNS:]
    return _write_turns(sku, turns, p)


def delete_turns(sku, indices, root=None) -> bool:
    """按 ``load_turns()`` 的下标删除指定轮次；删空时连带删文件。"""
    picked = {int(i) for i in (indices or ()) if int(i) >= 0}
    if not picked:
        return False
    p = history_path(sku, root)
    if p is None:
        return False
    turns = load_turns(sku, root)
    kept = [t for i, t in enumerate(turns) if i not in picked]
    if len(kept) == len(turns):
        return False
    return _write_turns(sku, kept, p)


def list_skus(root=None) -> list[str]:
    """有聊天记录的 SKU（按文件名，排序后返回）。"""
    d = Path(root) if root else default_root()
    try:
        names = [p.stem for p in d.iterdir() if p.suffix == ".json"]
    except OSError:
        return []
    return sorted(n for n in names if valid_sku(n))


def clear_history(sku, root=None) -> bool:
    """删除该 SKU 的历史文件；不存在返回 False。"""
    p = history_path(sku, root)
    if p is None:
        return False
    try:
        p.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        _warn(f"clear:{p}", f"聊天记录删除失败：{exc}")
        return False
    return True
