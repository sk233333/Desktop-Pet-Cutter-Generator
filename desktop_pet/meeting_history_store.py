#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议历史：本地 JSON，Qt-free、原子写、0600。

桌宠历史存于 ``~/.config/desktop_pet/meeting_history.json``，专家历史存于
同目录的 ``meeting_history_expert.json``。仅存白名单字段，不存密钥或附件。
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
MAX_ROUNDS = 50               # 与「讨论到底」硬上限一致，保证续跑不丢轮次
_WARN: set[str] = set()


def default_path() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "meeting_history.json"


def _path(root=None, *, meeting_type="pet") -> Path:
    p = (Path(root) / "meeting_history.json") if root else default_path()
    if meeting_type == "expert":
        return p.with_name("meeting_history_expert.json")
    if meeting_type == "entertainment":
        return p.with_name("meeting_history_entertainment.json")
    return p


def _warn(key: str, msg: str) -> None:
    """同一个文件只提醒一次，避免反复刷新时刷屏。"""
    if key in _WARN:
        return
    _WARN.add(key)
    print(f"[meeting_history] {msg}", file=sys.stderr)


def _clean(value, limit: int = MAX_TEXT) -> str:
    return str(value or "").strip()[:limit]


def _clean_participants(items, *, meeting_type="pet") -> list[dict]:
    out: list[dict] = []
    expert = meeting_type == "expert"
    for item in items if isinstance(items, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        fields = {}
        for key, limit in (("name", 80), ("sku", 120), ("stem", 120)):
            value = item.get(key)
            fields[key] = _clean(value, limit) if not expert or isinstance(value, str) else ""
        if expert:
            seat = item.get("seat")
            if type(seat) is int and 1 <= seat <= 4:
                fields["seat"] = seat
            for key in ("profile", "expert_role"):
                value = item.get(key)
                if isinstance(value, str) and (value := _clean(value, 120)):
                    fields[key] = value
        if not any(fields.values()):
            continue
        fields["name"] = (fields["name"] or fields["stem"] or fields["sku"]
                          or (fields.get("profile", "") or fields.get("expert_role", ""))[:80])
        out.append(fields)
    # 娱乐 5 个场景上限 12 席；办公会议桌 4 席
    return out[:12 if meeting_type == "entertainment" else 4]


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


def _clean_review(review, *, confirmed_ok=True) -> dict:
    """专家回执白名单：只留判定结果和异议，不存附件或密钥。"""
    if not isinstance(review, dict):
        return {}
    dissents = []
    for item in review.get("dissents") or []:
        if not isinstance(item, dict):
            continue
        entry = {"agent": _clean(item.get("agent"), 80),
                 "stance": _clean(item.get("stance"), 20),
                 "reason": _clean(item.get("reason"), 400)}
        if type(item.get("round")) is int:
            entry["round"] = max(0, min(99, item["round"]))
        conf = item.get("confidence")
        if type(conf) in (int, float) and 0 <= conf <= 1:
            entry["confidence"] = float(conf)
        if entry["agent"] or entry["reason"]:
            dissents.append(entry)
    agrees = review.get("agrees")
    return {
        "ready_for_human_review": review.get("ready_for_human_review") is True,
        "devil": _clean(review.get("devil"), 80),
        "challenged": review.get("challenged") is True,
        "agrees": max(0, min(4, agrees)) if type(agrees) is int else 0,
        "hollow": review.get("hollow") is True,
        "first_round_converged": review.get("first_round_converged") is True,
        "dissents": dissents[:20],
    }


def _clean_relations(items) -> list[dict]:
    """关系附录白名单：名字 + 对谁几心 + 来源；不存内部冷却。"""
    if not isinstance(items, list):
        return []
    out = []
    for item in items[:12]:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("name"), 80)
        targets = []
        for target in (item.get("targets") or [])[:16]:
            if not isinstance(target, dict):
                continue
            key = _clean(target.get("target"), 80)
            hearts = target.get("hearts")
            if not key or type(hearts) is not int or not 0 <= hearts <= 5:
                continue
            entry = {"target": key, "hearts": hearts,
                     "source": "user_explicit"
                     if target.get("source") == "user_explicit" else "code"}
            targets.append(entry)
        if name or targets:
            out.append({"name": name, "targets": targets})
    return out


def _clean_session(item, *, meeting_type="pet") -> dict | None:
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
    extra: dict = {}
    if meeting_type == "expert":
        review = _clean_review(item.get("review"))
        extra = {"anonymous": item.get("anonymous") is True, "review": review,
                 # 旧记录没有 confirmed 字段，一律视为未确认；未就绪也不能确认
                 "confirmed": item.get("confirmed") is True
                 and review.get("ready_for_human_review") is True and not stopped}
    elif meeting_type == "entertainment":
        extra = {"voice": item.get("voice") is True,
                 "scene": str(item.get("scene") or "")[:32],
                 "relations": _clean_relations(item.get("relations"))}
    return {
        **extra,
        "id": session_id,
        "at": at,
        "question": question,
        "host": _clean(item.get("host"), 80),
        "participants": _clean_participants(item.get("participants"),
                                            meeting_type=meeting_type),
        "mode": mode,
        "rounds": max(1, min(99, rounds_n)),
        "rounds_data": rounds,
        "host_summary": _clean(item.get("host_summary"), MAX_SUMMARY),
        "converged": bool(item.get("converged")),
        "stopped": stopped,
        "status": "stopped" if stopped else "done",
    }


def load_sessions(root=None, *, meeting_type="pet") -> list[dict]:
    """按最近优先返回；文件缺失 / 损坏 / 结构不对一律返回空列表。"""
    p = _path(root, meeting_type=meeting_type)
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
        clean = _clean_session(item, meeting_type=meeting_type)
        if clean is not None:
            out.append(clean)
    return out[:MAX_SESSIONS]


def _write(sessions: list[dict], p: Path, *, strict=False) -> bool:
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
        if strict:
            raise
        return False
    return True


def _new_id(now) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    return f"{stamp}-{int(time.time_ns() % 1_000_000):06d}"


def save_session(session, root=None, now=None, *, meeting_type="pet",
                 strict=False) -> dict | None:
    """新增或更新（按 id）一条会议记录；返回规范化后的会话。

    strict=True 时写盘失败抛 OSError，供「确认回执」判断是否真正落盘。
    """
    clean = _clean_session(session, meeting_type=meeting_type)
    if clean is None:
        return None
    now = time.time() if now is None else now
    if not clean["at"]:
        clean["at"] = time.strftime("%Y-%m-%dT%H:%M:%S",
                                    time.localtime(now))
    if not clean["id"]:
        clean["id"] = _new_id(now)
    p = _path(root, meeting_type=meeting_type)
    sessions = load_sessions(root, meeting_type=meeting_type)
    kept = [s for s in sessions if s.get("id") != clean["id"]]
    kept.insert(0, clean)
    _write(kept[:MAX_SESSIONS], p, strict=strict)
    return clean


def delete_session(session_id, root=None, *, meeting_type="pet") -> bool:
    """按 id 删除一条会议记录；不存在返回 False。"""
    sid = _clean(session_id, 64)
    if not sid:
        return False
    sessions = load_sessions(root, meeting_type=meeting_type)
    kept = [s for s in sessions if s.get("id") != sid]
    if len(kept) == len(sessions):
        return False
    return _write(kept, _path(root, meeting_type=meeting_type))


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


def session_markdown(session) -> str:
    """把一条历史记录导出为 Markdown（只含已落盘的白名单字段）。"""
    if not isinstance(session, dict):
        return ""
    title = _clean(session.get("question"), MAX_QUESTION) or "未命名讨论"
    lines = [f"# {title}", ""]
    at = _clean(session.get("at"), 40)
    if at:
        lines.append(f"- 时间：{at}")
    mode = "讨论到底" if session.get("mode") == "until_done" else "按轮次"
    lines.append(f"- 模式：{mode} · {int(session.get('rounds') or 1)} 轮")
    names = [str(p.get("name") or "") for p in
             (session.get("participants") or []) if isinstance(p, dict)]
    names = [name for name in names if name]
    if names:
        lines.append(f"- 参与者：{'、'.join(names)}")
    for rnd in session.get("rounds_data") or []:
        if not isinstance(rnd, dict):
            continue
        lines.extend(["", f"## 第 {int(rnd.get('round') or 0)} 轮", ""])
        for reply in rnd.get("replies") or []:
            if not isinstance(reply, dict):
                continue
            agent = str(reply.get("agent") or "桌宠")
            text = str(reply.get("text") or "").strip()
            lines.append(f"**{agent}**：{text or '（未发言）'}")
            lines.append("")
    summary = str(session.get("host_summary") or "").strip()
    if summary:
        lines.extend(["## 主持人总结", "", summary])
    relations = session.get("relations") or []
    if relations:
        lines.extend(["", "## 关系附录", ""])
        for seat in relations:
            if not isinstance(seat, dict):
                continue
            name = str(seat.get("name") or "桌宠")
            targets = [t for t in seat.get("targets") or []
                       if isinstance(t, dict)]
            if not targets:
                continue
            detail = "；".join(
                f"{t.get('target')} {int(t.get('hearts') or 0)} 心"
                + ("（手动）" if t.get("source") == "user_explicit" else "")
                for t in targets)
            lines.append(f"- **{name}**：{detail}")
    return "\n".join(lines).strip() + "\n"


def build_session(result, *, question: str, participants, host: str = "",
                  mode: str = "rounds", rounds: int = 1,
                  session_id: str = "", now=None, meeting_type="pet",
                  anonymous: bool = False, review=None,
                  confirmed: bool = False, voice: bool = False,
                  scene: str = "", relations=None) -> dict:
    """把一次讨论结果整理成可落盘的会话（沿用 session_id 表示“继续”）。"""
    now = time.time() if now is None else now
    data = result if isinstance(result, dict) else {}
    extra: dict = {}
    if meeting_type == "expert":
        extra = {"anonymous": anonymous is True, "review": review,
                 "confirmed": confirmed is True}
    elif meeting_type == "entertainment":
        extra = {"voice": voice is True, "scene": str(scene or "")[:32],
                 "relations": _clean_relations(relations)}
    return {
        **extra,
        "id": _clean(session_id, 64),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "question": _clean(question, MAX_QUESTION),
        "host": _clean(data.get("host_name") or host, 80),
        "participants": _clean_participants(participants, meeting_type=meeting_type),
        "mode": "until_done" if str(mode) == "until_done" else "rounds",
        "rounds": max(1, min(99, int(rounds or 1))),
        "rounds_data": _clean_rounds(data.get("rounds")),
        "host_summary": _clean(data.get("host_summary"), MAX_SUMMARY),
        "converged": bool(data.get("converged")),
        "stopped": bool(data.get("stopped")),
        "status": "stopped" if data.get("stopped") else "done",
    }
