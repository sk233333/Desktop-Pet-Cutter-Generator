#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议历史：本地 JSON，Qt-free、原子写、0600。

落点 ``~/.config/desktop_pet/meeting_history.json``；只存问题、参与桌宠的
名字 / SKU / stem、各轮发言与主持人总结，不存 key / URL / system prompt。
读取失败按空记录处理，不把异常带进开会链路。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

MAX_SESSIONS = 50
MAX_QUESTION = 500
MAX_TEXT = 1200
MAX_SUMMARY = 1500
MAX_ROUNDS = 20               # 历史里最多保留最近 20 轮，防止文件无限长
_WARN: set[str] = set()


def default_path() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "meeting_history.json"


def _path(root=None) -> Path:
    return (Path(root) / "meeting_history.json") if root else default_path()


def _warn(key: str, msg: str) -> None:
    """同一个文件只提醒一次，避免反复刷新时刷屏。"""
    if key in _WARN:
        return
    _WARN.add(key)
    print(f"[meeting_history] {msg}", file=sys.stderr)


def _clean(value, limit: int = MAX_TEXT) -> str:
    return str(value or "").strip()[:limit]


def _clean_participants(items) -> list[dict]:
    out: list[dict] = []
    for item in items if isinstance(items, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("name"), 80)
        sku = _clean(item.get("sku"), 120)
        stem = _clean(item.get("stem"), 120)
        if not name and not (sku or stem):
            continue
        out.append({"name": name or stem or sku, "sku": sku, "stem": stem})
    return out[:4]


def _clean_rounds(items) -> list[dict]:
    rounds: list[dict] = []
    for item in items if isinstance(items, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        replies: list[dict] = []
        for reply in item.get("replies") or []:
            if not isinstance(reply, dict):
                continue
            text = _clean(reply.get("text"))
            agent = _clean(reply.get("agent"), 80)
            if not text and not agent:
                continue
            replies.append({
                "agent": agent or "桌宠",
                "text": text,
                "error": bool(reply.get("error")) or not text,
                "error_msg": _clean(reply.get("error_msg"), 300),
            })
        try:
            number = int(item.get("round") or 0)
        except (TypeError, ValueError):
            number = 0
        if replies:
            rounds.append({"round": max(0, number), "replies": replies})
    return rounds[-MAX_ROUNDS:]


def _clean_session(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    question = _clean(item.get("question"), MAX_QUESTION)
    rounds = _clean_rounds(item.get("rounds_data"))
    if not question and not rounds:
        return None
    session_id = _clean(item.get("id"), 64)
    at = _clean(item.get("at"), 40)
    mode = "until_done" if str(item.get("mode") or "") == "until_done" \
        else "rounds"
    try:
        rounds_n = int(item.get("rounds") or 1)
    except (TypeError, ValueError):
        rounds_n = 1
    stopped = bool(item.get("stopped"))
    return {
        "id": session_id,
        "at": at,
        "question": question,
        "host": _clean(item.get("host"), 80),
        "participants": _clean_participants(item.get("participants")),
        "mode": mode,
        "rounds": max(1, min(99, rounds_n)),
        "rounds_data": rounds,
        "host_summary": _clean(item.get("host_summary"), MAX_SUMMARY),
        "converged": bool(item.get("converged")),
        "stopped": stopped,
        "status": "stopped" if stopped else "done",
    }


def load_sessions(root=None) -> list[dict]:
    """按最近优先返回；文件缺失 / 损坏 / 结构不对一律返回空列表。"""
    p = _path(root)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        _warn(str(p), f"会议历史读取失败，按空处理：{exc}")
        return []
    items = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out: list[dict] = []
    for item in items:
        clean = _clean_session(item)
        if clean is not None:
            out.append(clean)
    return out[:MAX_SESSIONS]


def _write(sessions: list[dict], p: Path) -> bool:
    if not sessions:
        try:
            p.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            _warn(f"clear:{p}", f"会议历史删除失败：{exc}")
            return False
        return True
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"version": 1, "sessions": sessions},
                                  ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"write:{p}", f"会议历史写盘失败：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def _new_id(now) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    return f"{stamp}-{int(time.time_ns() % 1_000_000):06d}"


def save_session(session, root=None, now=None) -> dict | None:
    """新增或更新（按 id）一条会议记录；返回规范化后的会话。"""
    clean = _clean_session(session)
    if clean is None:
        return None
    now = time.time() if now is None else now
    if not clean["at"]:
        clean["at"] = time.strftime("%Y-%m-%dT%H:%M:%S",
                                    time.localtime(now))
    if not clean["id"]:
        clean["id"] = _new_id(now)
    p = _path(root)
    sessions = load_sessions(root)
    kept = [s for s in sessions if s.get("id") != clean["id"]]
    kept.insert(0, clean)
    _write(kept[:MAX_SESSIONS], p)
    return clean


def delete_session(session_id, root=None) -> bool:
    """按 id 删除一条会议记录；不存在返回 False。"""
    sid = _clean(session_id, 64)
    if not sid:
        return False
    sessions = load_sessions(root)
    kept = [s for s in sessions if s.get("id") != sid]
    if len(kept) == len(sessions):
        return False
    return _write(kept, _path(root))


def clear_sessions(root=None) -> bool:
    """删除全部会议历史文件；不存在返回 False。"""
    try:
        _path(root).unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        _warn("clear:all", f"会议历史删除失败：{exc}")
        return False
    return True


def build_session(result, *, question: str, participants, host: str = "",
                  mode: str = "rounds", rounds: int = 1,
                  session_id: str = "", now=None) -> dict:
    """把一次讨论结果整理成可落盘的会话（沿用 session_id 表示“继续”）。"""
    now = time.time() if now is None else now
    data = result if isinstance(result, dict) else {}
    return {
        "id": _clean(session_id, 64),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "question": _clean(question, MAX_QUESTION),
        "host": _clean(data.get("host_name") or host, 80),
        "participants": _clean_participants(participants),
        "mode": "until_done" if str(mode) == "until_done" else "rounds",
        "rounds": max(1, min(99, int(rounds or 1))),
        "rounds_data": _clean_rounds(data.get("rounds")),
        "host_summary": _clean(data.get("host_summary"), MAX_SUMMARY),
        "converged": bool(data.get("converged")),
        "stopped": bool(data.get("stopped")),
        "status": "stopped" if data.get("stopped") else "done",
    }
