#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双向关系矩阵：心数由代码维护，模型只读，绝不回写。

落点 ``~/.config/desktop_pet/relations/<sku>__<stem>.json``（0600）。
``hearts[target]`` 是「我眼里的 target」，A→B 与 B→A 两份文件各自独立。
所有写入函数只接收已在内存里的 data 并返回是否变化，落盘由调用侧统一
``save_relations``；因此测试可以完全离线跑。

冲突判定**不调用 LLM**：只读 ``multi_agent_runtime._stance`` 与可观察
措辞信号。``arbiter.py`` 与本模块无关，零改动。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

SPEC = "desktop_pet_relations"
SPEC_VERSION = "1.1"
OWNER = "owner"
MAX_HEARTS = 5
MIN_HEARTS = 0
INITIAL_HEARTS = 2
INITIAL_AFFINITY = 50
MAX_AFFINITY = 99
MIN_AFFINITY = 0
MAX_EVENT_DELTA = 50
MAX_TARGETS = 32
MAX_KNOWN = 64
MAX_IMPRESSION = 80
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
WARN_DEDUP: set[str] = set()

# 冲突的可观察信号；只是词面提示，最终仍以 _stance 为主
CONFLICT_MARKERS = ("你错了", "不对吧", "胡说", "闭嘴", "别插嘴", "打断你",
                    "你懂什么", "少来", "谁说的")


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "relations"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def valid_stem(stem) -> bool:
    return stem in (None, "") or (isinstance(stem, str)
                                  and bool(SKU_RE.fullmatch(stem)))


def scope_key(sku, stem="") -> str:
    """关系文件按形象（sku__stem）分键；没有 stem 时退回 SKU。"""
    sku, stem = str(sku or ""), str(stem or "")
    return f"{sku}__{stem}" if sku and stem else sku


def relation_path(sku, stem="", root=None) -> Path | None:
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    return (Path(root) if root else default_root()) / f"{scope_key(sku, stem)}.json"


def relation_enabled(cfg) -> bool:
    block = cfg.get("relation") if isinstance(cfg, dict) else None
    return isinstance(block, dict) and block.get("enabled") is True


def _warn(key: str, msg: str) -> None:
    if key in WARN_DEDUP:
        return
    WARN_DEDUP.add(key)
    print(f"[relation] {msg}", file=sys.stderr)


def target_key(sku, stem="") -> str:
    """关系表里的对方键：主人固定 ``owner``，桌宠用 ``sku::stem``。"""
    sku, stem = str(sku or "").strip(), str(stem or "").strip()
    if not sku:
        return ""
    if sku == OWNER:
        return OWNER
    return f"{sku}::{stem}" if stem else sku


def clamp_hearts(value, default=None):
    """心数闭集 0..5；越界 / 非整数返回 default（而不是夹边）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    if not MIN_HEARTS <= value <= MAX_HEARTS:
        return default
    return value


def _default(sku, stem="") -> dict:
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "sku": str(sku),
        "stem": str(stem or ""),
        "hearts": {},
        "affinity": {},
        "familiarity": {},
        "known_lore": [],
        "cooldown": {},
        "sources": {},
        "last_event_at": {},
        "impressions": {},
        "updated_at": "",
        "source": "code",
    }


def _normalize(raw, sku, stem="") -> dict:
    data = _default(sku, stem)
    if not isinstance(raw, dict):
        return data
    if raw.get("spec") not in (None, SPEC):
        return data
    if str(raw.get("sku") or sku) != str(sku):
        return data
    if str(raw.get("stem") or "") != str(stem or ""):
        return data
    hearts = raw.get("hearts")
    if isinstance(hearts, dict):
        for key, value in list(hearts.items())[:MAX_TARGETS]:
            key = str(key)[:80]
            number = clamp_hearts(value)
            if key and number is not None:
                data["hearts"][key] = number
    familiarity = raw.get("familiarity")
    if isinstance(familiarity, dict):
        for key, value in list(familiarity.items())[:MAX_TARGETS]:
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            data["familiarity"][str(key)[:80]] = max(0, min(9999, value))
    affinity = raw.get("affinity")
    if isinstance(affinity, dict):
        for key, value in list(affinity.items())[:MAX_TARGETS]:
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            data["affinity"][str(key)[:80]] = max(MIN_AFFINITY,
                                                  min(MAX_AFFINITY, value))
    # 旧 v1.0 文件没有 affinity：已存在的心数键按初始 50 补齐（不丢旧值）
    for key in data["hearts"]:
        data["affinity"].setdefault(key, INITIAL_AFFINITY)
    known = raw.get("known_lore")
    if isinstance(known, list):
        data["known_lore"] = [str(x)[:64] for x in known[:MAX_KNOWN]
                              if str(x)]
    cooldown = raw.get("cooldown")
    if isinstance(cooldown, dict):
        for key, value in list(cooldown.items())[:MAX_TARGETS]:
            if isinstance(value, dict):
                data["cooldown"][str(key)[:80]] = {
                    k: value[k] for k in ("conflict", "revive", "streak",
                                          "affinity_conflict",
                                          "affinity_support")
                    if isinstance(value.get(k), (str, int)) and not isinstance(
                        value.get(k), bool)}
    last_event = raw.get("last_event_at")
    if isinstance(last_event, dict):
        for key, value in list(last_event.items())[:MAX_TARGETS]:
            if isinstance(value, str) and value:
                data["last_event_at"][str(key)[:80]] = value[:40]
    impressions = raw.get("impressions")
    if isinstance(impressions, dict):
        for key, value in list(impressions.items())[:MAX_TARGETS]:
            text = re.sub(r"\s+", " ", str(value or "")).strip()
            if key and text:
                data["impressions"][str(key)[:80]] = text[:MAX_IMPRESSION]
    sources = raw.get("sources")
    if isinstance(sources, dict):
        for key, value in list(sources.items())[:MAX_TARGETS]:
            if value in ("code", "user_explicit"):
                data["sources"][str(key)[:80]] = value
    data["updated_at"] = str(raw.get("updated_at") or "")[:40]
    data["source"] = "code"
    return data


def load_relations(sku, stem="", root=None) -> dict:
    """读关系矩阵；缺失 / 损坏按初始值处理（不抛异常、不写盘）。"""
    p = relation_path(sku, stem, root)
    if p is None:
        _warn(f"sku:{sku}", f"SKU / stem 不合法，跳过关系：{sku!r}")
        return _default(sku, stem)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _default(sku, stem)
    except (OSError, ValueError) as exc:
        _warn(str(p), f"关系读取失败，按初始值处理：{exc}")
        return _default(sku, stem)
    return _normalize(raw, sku, stem)


def save_relations(data, root=None) -> bool:
    """原子写 0600；调用侧保证 data 已经过 ``_normalize``。"""
    if not isinstance(data, dict):
        return False
    sku = str(data.get("sku") or "")
    stem = str(data.get("stem") or "")
    p = relation_path(sku, stem, root)
    if p is None:
        return False
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["source"] = "code"
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"write:{p}", f"关系写盘失败：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def hearts_of(data, target=OWNER) -> int:
    value = (data.get("hearts") or {}).get(str(target))
    number = clamp_hearts(value)
    return INITIAL_HEARTS if number is None else number


def affinity_of(data, target=OWNER) -> int:
    """进度条 0..99；缺键 / 非整数按初始 50。"""
    value = (data.get("affinity") or {}).get(str(target))
    if isinstance(value, bool) or not isinstance(value, int):
        return INITIAL_AFFINITY
    return max(MIN_AFFINITY, min(MAX_AFFINITY, value))


def familiarity_of(data, target=OWNER) -> int:
    value = (data.get("familiarity") or {}).get(str(target))
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def source_of(data, target=OWNER) -> str:
    return str((data.get("sources") or {}).get(str(target)) or
               data.get("source") or "code")


def relation_line(data, target=OWNER, label="") -> str:
    """每次请求只注入一行纯值；没有关系数据时返回空串。

    ``label`` 是桌宠空间里的真实名字；缺省保留内部键（owner 兼容旧断言）。
    """
    if not isinstance(data, dict) or not data.get("hearts"):
        return ""
    shown = str(label or "").strip() or str(target)
    return f"[relation] hearts: {hearts_of(data, target)} target: {shown}"


def impression_of(data, target=OWNER) -> str:
    """我眼里 target 的既有印象（一段短句）；没有就返回空串。"""
    value = (data.get("impressions") or {}).get(str(target)) \
        if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


def set_impression(data, target, text) -> bool:
    """写入 / 覆盖对 target 的印象；返回是否真的变化。"""
    if not isinstance(data, dict):
        return False
    key = str(target or "").strip()[:80]
    value = re.sub(r"\s+", " ", str(text or "")).strip()[:MAX_IMPRESSION]
    if not key or not value:
        return False
    block = data.setdefault("impressions", {})
    if not isinstance(block, dict):
        block = data["impressions"] = {}
    if block.get(key) == value:
        return False
    block[key] = value
    return True


def peer_line(data, target=OWNER, name="") -> str:
    """下次见面要用的对方档案：心数 + 口吻 + 印象（不调模型）。"""
    if not isinstance(data, dict):
        return ""
    shown = str(name or "").strip() or str(target)
    lines = [f"[peer] 对{shown}：{hearts_of(data, target)} 心"]
    tone = tone_block(hearts_of(data, target))
    if tone:
        lines.append(tone)
    impression = impression_of(data, target)
    if impression:
        lines.append(f"[impression] 对{shown}的现有印象：{impression}")
    return "\n".join(lines)


def tone_block(hearts) -> str:
    """六档口吻：只调形式，不改事实层与回答形态。"""
    number = clamp_hearts(hearts)
    if number is None:
        return ""
    rules = {
        0: "极短句；能不答就不答；不用称呼；不主动；不解释；被追问可回「不想说」。",
        1: "短句；少语气词；不接话；不撒娇；冷淡但不攻击。",
        2: "正常句长；礼貌；就事论事；不主动展开自己。",
        3: "可接话；偶尔主动一句；仍不自曝。",
        4: "主动接话；会追问；可调侃；句尾放松。",
        5: "短句偏快；主动搭话；可以玩笑；emoji 按设定。",
    }
    return f"[tone] {rules[number]}"


def ensure_relations(sku, stem="", peers=(), root=None) -> dict:
    """新桌宠入池：对 owner 与所有已有形象双侧各置 2。

    ``peers`` 是 ``(sku, stem)`` 序列；只补缺失的键，不覆盖已有心数。
    """
    data = load_relations(sku, stem, root)
    changed = False
    if OWNER not in data["hearts"]:
        data["hearts"][OWNER] = INITIAL_HEARTS
        data["sources"][OWNER] = "code"
        changed = True
    if OWNER not in data["affinity"]:
        data["affinity"][OWNER] = INITIAL_AFFINITY
        changed = True
    if OWNER not in data["familiarity"]:
        data["familiarity"][OWNER] = 0
        changed = True
    for peer_sku, peer_stem in peers or ():
        key = target_key(peer_sku, peer_stem)
        if key and key not in data["hearts"]:
            data["hearts"][key] = INITIAL_HEARTS
            data["sources"][key] = "code"
            changed = True
        if key and key not in data["affinity"]:
            data["affinity"][key] = INITIAL_AFFINITY
            changed = True
    if changed:
        save_relations(data, root)
    for peer_sku, peer_stem in peers or ():
        key = target_key(sku, stem)
        other = load_relations(peer_sku, peer_stem, root)
        wrote = False
        if key and key not in other["hearts"]:
            other["hearts"][key] = INITIAL_HEARTS
            other["sources"][key] = "code"
            wrote = True
        if key and key not in other["affinity"]:
            other["affinity"][key] = INITIAL_AFFINITY
            wrote = True
        if wrote:
            save_relations(other, root)
    return data


def set_hearts(data, target, value, source="user_explicit",
               root=None) -> bool:
    """用户手动校正：写 ``source: user_explicit``；越界值不动。"""
    if not isinstance(data, dict) or not target:
        return False
    number = clamp_hearts(value)
    if number is None:
        return False
    data.setdefault("hearts", {})[str(target)] = number
    data.setdefault("sources", {})[str(target)] = (
        "user_explicit" if source == "user_explicit" else "code")
    return True


def _cooldown(data, target) -> dict:
    table = data.setdefault("cooldown", {})
    key = str(target)
    if not isinstance(table.get(key), dict):
        table[key] = {}
    return table[key]


def claim_signal(data, target, kind, session_id) -> bool:
    """每对每场每类信号最多 1 次；占用成功返回 True（防刷）。"""
    if not isinstance(data, dict) or not target:
        return False
    key = str(target)
    name = f"affinity_{kind}"
    cool = _cooldown(data, key)
    token = str(session_id or "")
    if token and str(cool.get(name) or "") == token:
        return False
    cool[name] = token or "1"
    return True


def apply_affinity_delta(data, target, delta, kind="", root=None) -> bool:
    """事件推进度条：±50 封顶；跨 100 升心 / 低于 0 降心；触底不溢出。

    默认只改 ``target`` 这一格（单向非对称）；``kind`` 只用于调用侧冷却。
    """
    if not isinstance(data, dict) or not target:
        return False
    try:
        step = int(delta)
    except (TypeError, ValueError):
        return False
    step = max(-MAX_EVENT_DELTA, min(MAX_EVENT_DELTA, step))
    if step == 0:
        return False
    key = str(target)
    hearts = hearts_of(data, key)
    value = affinity_of(data, key) + step
    if value >= 100:
        if hearts < MAX_HEARTS:
            hearts += 1
            value -= 100
        else:
            value = MAX_AFFINITY
    elif value < 0:
        if hearts > MIN_HEARTS:
            hearts -= 1
            value += 100
        else:
            value = MIN_AFFINITY
    value = max(MIN_AFFINITY, min(MAX_AFFINITY, value))
    data.setdefault("hearts", {})[key] = hearts
    data.setdefault("affinity", {})[key] = value
    data.setdefault("sources", {})[key] = "code"
    data.setdefault("last_event_at", {})[key] = time.strftime(
        "%Y-%m-%dT%H:%M:%S")
    return True


def apply_conflict(data, target, session_id, root=None) -> bool:
    """冲突：单场每对最多 −1、带冷却、不越级、不低于 0。"""
    if not isinstance(data, dict) or not target:
        return False
    key = str(target)
    current = hearts_of(data, key)
    if current <= 0:
        return False
    cool = _cooldown(data, key)
    if str(cool.get("conflict") or "") == str(session_id or ""):
        return False
    data.setdefault("hearts", {})[key] = current - 1
    data.setdefault("sources", {})[key] = "code"
    cool["conflict"] = str(session_id or "")
    cool["streak"] = 0
    return True


def apply_familiarity(data, target, amount=1, root=None) -> bool:
    if not isinstance(data, dict) or not target:
        return False
    key = str(target)
    table = data.setdefault("familiarity", {})
    current = table.get(key)
    if not isinstance(current, int) or isinstance(current, bool):
        current = 0
    try:
        step = max(0, int(amount))
    except (TypeError, ValueError):
        step = 1
    if step == 0:
        return False
    table[key] = min(9999, current + step)
    return True


def note_calm(data, target, session_id, need: int = 3, root=None) -> bool:
    """连续 N 轮无冲突 → 回升 +1（同场同冷却，防刷满）。"""
    if not isinstance(data, dict) or not target:
        return False
    cool = _cooldown(data, str(target))
    try:
        streak = int(cool.get("streak") or 0) + 1
    except (TypeError, ValueError):
        streak = 1
    if streak < max(1, int(need)):
        cool["streak"] = streak
        return False
    cool["streak"] = 0
    return apply_revive(data, target, session_id, root)


def apply_revive(data, target, session_id, root=None) -> bool:
    """好感回升 +1，上限 5，同场只回升一次。"""
    if not isinstance(data, dict) or not target:
        return False
    key = str(target)
    current = hearts_of(data, key)
    if current >= MAX_HEARTS:
        return False
    cool = _cooldown(data, key)
    if str(cool.get("revive") or "") == str(session_id or ""):
        return False
    data.setdefault("hearts", {})[key] = current + 1
    data.setdefault("sources", {})[key] = "code"
    cool["revive"] = str(session_id or "")
    return True


def unlock_lore(data, lore_id) -> bool:
    """只加「知道」，不自动进 prompt；重复解锁返回 False。"""
    if not isinstance(data, dict):
        return False
    value = str(lore_id or "")[:64]
    if not value:
        return False
    known = data.setdefault("known_lore", [])
    if value in known or len(known) >= MAX_KNOWN:
        return False
    known.append(value)
    return True


def both_zero(left, right, left_target, right_target) -> bool:
    """严格双向 0；任何一侧缺键或非 0 都不触发互揭短。"""
    lh = (left.get("hearts") or {}).get(str(left_target)) if isinstance(
        left, dict) else None
    rh = (right.get("hearts") or {}).get(str(right_target)) if isinstance(
        right, dict) else None
    return lh == 0 and rh == 0


def conflict_signal(text) -> bool:
    """只读既有 ``_stance`` + 可观察措辞；不调用模型打分。"""
    value = str(text or "")
    if not value.strip():
        return False
    try:
        from .multi_agent_runtime import _stance
    except ImportError:
        from multi_agent_runtime import _stance
    if _stance(value) == "disagree":
        return True
    return any(word in value for word in CONFLICT_MARKERS)


def list_scopes(root=None) -> list[str]:
    folder = Path(root) if root else default_root()
    try:
        return sorted(p.stem for p in folder.iterdir() if p.suffix == ".json")
    except OSError:
        return []
