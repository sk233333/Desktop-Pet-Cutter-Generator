#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""记忆写回管道：每轮原文 → 每 N 轮蒸馏 → episodes（白名单、0600）。

落点全部在 ``~/.config/desktop_pet/memory/``：

```
<scope>__owner.json             对主人的 episodes
<scope>__pet__<other>.json      对另一只桌宠的 episodes
<scope>__meeting.json           群聊 / 娱乐讨论的 episodes
.raw/YYYY-MM-DD.jsonl           每轮原文（追加，不调模型）
.pending/pending.jsonl          蒸馏失败暂存，下轮补写
```

``scope`` 是形象级 ``<sku>__<stem>``。三类记忆物理分文件，A 的 episodes
不会进 B 的请求。所有条目走白名单；不存 URL / key，``inferred`` 一律标
``unverified`` 且不参与召回。本模块零 Qt、零网络；蒸馏只用调用侧注入的
``provider(prompt) -> str``。
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path

SPEC = "desktop_pet_episodes"
SPEC_VERSION = "1.0"
SOURCES = ("user_explicit", "observed", "inferred")
ENTRY_KEYS = {"text", "at", "importance", "source", "active", "key",
              "supersedes", "unverified", "superseded_by"}
MAX_TEXT = 200
MAX_RAW = 300
MAX_EPISODES = 200
MAX_IMPORTANCE = 5
DEDUP_RATIO = 0.92
DEFAULT_DISTILL_EVERY = 5
MIN_DISTILL_EVERY = 1
MAX_DISTILL_EVERY = 50
MAX_DISTILL_ITEMS = 4
ACTS = ("conflict", "jeer", "support", "interrupt", "neutral")
MAX_TOPIC = 80
MAX_SLOTS = 5000
MAX_DETAIL = 80
MAX_SAY = 200
# episodes 的 load-modify-save 会被背景蒸馏与散会摘要同时写；同一进程内串行。
_WRITE_LOCK = threading.RLock()
RECALL_DETAILS = 3
RECALL_LIMIT = 3
MIN_EVENT_SIM = 0.05
MIN_RECALL_SIM = 0.05
CUE_MIN_SIM = 0.60
GHOST_MIN_SIM = 0.20
GHOST_QUOTA = max(1, MAX_EPISODES // 5)
TRUST_EXPRESSIONS = {
    "exact": "对方提过：{gist}",
    "fuzzy": "好像聊过：{gist}；具体细节记不太清了。",
    "ghost": "印象里确实有过这回事，但具体说不清了。",
    "none": "这事我没记着。",
}
TRUST_TIERS = ("exact", "fuzzy", "ghost", "none")
MEMORY_QUESTION_RE = re.compile(r"还记[得不]|记得|记不记得|忘[了记]|记不记着")
# 仅多字近义词；不做单字替换，避免“爱好”“口味”等被误合并。
_SYNONYM_GROUPS = (
    ("喜欢", "喜爱", "中意"),
    ("讨厌", "反感"),
    ("猫", "猫咪", "小猫"),
    ("狗", "狗狗", "小狗"),
    ("居住", "住在"),
    ("上班", "工作"),
    ("朋友", "好友"),
)
MEETING_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SCOPE_RE = re.compile(r"^[A-Za-z0-9_-]+(__[A-Za-z0-9_-]+)?$")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{12,}|"
                     r"ghp_[A-Za-z0-9]{20,})\b")
WARN_DEDUP: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "memory"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def valid_stem(stem) -> bool:
    return stem in (None, "") or (isinstance(stem, str)
                                  and bool(SKU_RE.fullmatch(stem)))


def scope_key(sku, stem="") -> str:
    sku, stem = str(sku or ""), str(stem or "")
    return f"{sku}__{stem}" if sku and stem else sku


def auto_write_enabled(cfg) -> bool:
    block = cfg.get("memory_autowrite") if isinstance(cfg, dict) else None
    return isinstance(block, dict) and block.get("enabled") is True


def distill_every(cfg) -> int:
    block = cfg.get("memory_autowrite") if isinstance(cfg, dict) else None
    raw = block.get("distill_every") if isinstance(block, dict) else None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = DEFAULT_DISTILL_EVERY
    value = max(MIN_DISTILL_EVERY, min(MAX_DISTILL_EVERY, value))
    try:
        from .skills import memory_distill_every
    except ImportError:
        try:
            from skills import memory_distill_every
        except ImportError:
            return value
    try:
        return memory_distill_every(cfg, value)
    except Exception:
        return value


def recall_skill_enabled(cfg) -> bool:
    """已选记忆 skill 的 ``recall=false`` 时，单聊不注入召回段。"""
    try:
        from .skills import memory_recall_enabled
    except ImportError:
        try:
            from skills import memory_recall_enabled
        except ImportError:
            return True
    try:
        return memory_recall_enabled(cfg)
    except Exception:
        return True


def _warn(key: str, msg: str) -> None:
    if key in WARN_DEDUP:
        return
    WARN_DEDUP.add(key)
    print(f"[memory_writer] {msg}", file=sys.stderr)


def episodes_path(sku, stem="", kind="owner", other="", root=None) -> Path | None:
    """三类隔离：owner / pet:<other> / meeting；文件名只由校验过的键决定。"""
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    scope = scope_key(sku, stem)
    if kind == "pet":
        if not isinstance(other, str) or not SCOPE_RE.fullmatch(other):
            return None
        name = f"{scope}__pet__{other}.json"
    elif kind == "meeting":
        name = f"{scope}__meeting.json"
    elif kind == "owner":
        name = f"{scope}__owner.json"
    else:
        return None
    return (Path(root) if root else default_root()) / name


def raw_path(now=None, root=None) -> Path:
    stamp = time.strftime("%Y-%m-%d", time.localtime(now))
    return (Path(root) if root else default_root()) / ".raw" / f"{stamp}.jsonl"


def pending_path(root=None) -> Path:
    return (Path(root) if root else default_root()) / ".pending" / "pending.jsonl"


def redact(text, limit: int = MAX_RAW) -> str:
    """去掉 URL 与常见 key 形状；这是落盘前最后一道，不替代白名单。"""
    value = str(text or "")
    value = _URL_RE.sub("", value)
    value = _KEY_RE.sub("", value)
    return value.strip()[:limit]


def _append_jsonl(path: Path, payload: dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError as exc:
        _warn(f"append:{path}", f"追加失败：{exc}")
        return False
    return True


def append_raw(sku, stem="", peer="owner", user="", reply="",
               now=None, root=None, affinity=0) -> bool:
    """每轮 0 调用追加对方最后一句 + 自己最终回复；空内容不写。"""
    scope = scope_key(sku, stem)
    if not valid_sku(sku):
        return False
    user, reply = redact(user), redact(reply)
    if not user and not reply:
        return False
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S",
                                  time.localtime(now)),
              "scope": scope, "peer": str(peer or "owner")[:80],
              "user": user, "reply": reply}
    if affinity:
        record["affinity"] = int(affinity)
    return _append_jsonl(raw_path(now, root), record)


def _read_jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def raw_records(scope, root=None) -> list[dict]:
    """按日期升序读该 scope 的全部原文记录。"""
    folder = (Path(root) if root else default_root()) / ".raw"
    try:
        files = sorted(p for p in folder.iterdir() if p.suffix == ".jsonl")
    except OSError:
        return []
    out: list[dict] = []
    for path in files:
        out.extend(item for item in _read_jsonl(path)
                   if str(item.get("scope") or "") == str(scope))
    return out


def recent_raw(scope, limit: int, root=None) -> list[dict]:
    try:
        cap = max(1, int(limit))
    except (TypeError, ValueError):
        cap = 1
    return raw_records(scope, root)[-cap:]


def count_raw(scope, root=None) -> int:
    return len(raw_records(scope, root))


def delete_raw_at(scope, ats, root=None) -> int:
    """按 ``at`` 时间戳删原文行；返回删除条数。"""
    targets = {str(a) for a in ats if a}
    if not targets:
        return 0
    folder = (Path(root) if root else default_root()) / ".raw"
    try:
        files = sorted(p for p in folder.iterdir() if p.suffix == ".jsonl")
    except OSError:
        return 0
    removed = 0
    for path in files:
        rows = _read_jsonl(path)
        keep = [r for r in rows
                if not (str(r.get("scope") or "") == str(scope)
                        and str(r.get("at") or "") in targets)]
        if len(keep) == len(rows):
            continue
        removed += len(rows) - len(keep)
        try:
            if keep:
                path.write_text(
                    "".join(json.dumps(r, ensure_ascii=False) + "\n"
                            for r in keep), encoding="utf-8")
            else:
                path.unlink()
        except OSError:
            pass
    return removed


def clear_raw(scope, root=None) -> int:
    """清空该 scope 的原文记录；返回删除条数。"""
    folder = (Path(root) if root else default_root()) / ".raw"
    try:
        files = sorted(p for p in folder.iterdir() if p.suffix == ".jsonl")
    except OSError:
        return 0
    removed = 0
    for path in files:
        rows = _read_jsonl(path)
        keep = [r for r in rows if str(r.get("scope") or "") != str(scope)]
        if len(keep) == len(rows):
            continue
        removed += len(rows) - len(keep)
        try:
            if keep:
                path.write_text(
                    "".join(json.dumps(r, ensure_ascii=False) + "\n"
                            for r in keep), encoding="utf-8")
            else:
                path.unlink()
        except OSError:
            pass
    return removed


def _normalize_item(raw, now=None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    text = redact(raw.get("text"), MAX_TEXT)
    if not text:
        return None
    try:
        importance = int(raw.get("importance") or 3)
    except (TypeError, ValueError):
        importance = 3
    importance = max(1, min(MAX_IMPORTANCE, importance))
    source = str(raw.get("source") or "observed")
    if source not in SOURCES:
        source = "observed"
    entry = {"text": text,
             "at": time.strftime("%Y-%m-%dT%H:%M:%S",
                                 time.localtime(now)),
             "importance": importance, "source": source, "active": True}
    key = raw.get("key")
    if isinstance(key, str) and key.strip():
        entry["key"] = key.strip()[:40]
    old = raw.get("supersedes")
    if isinstance(old, str) and old.strip():
        entry["supersedes"] = old.strip()[:MAX_TEXT]
    if source == "inferred":
        entry["unverified"] = True
    return entry


def parse_distilled(raw, now=None) -> list[dict]:
    """严格解析蒸馏结果：JSON 数组，最多 4 条；非法整体抛 ValueError。"""
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        obj = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("蒸馏结果不是 JSON") from exc
    if isinstance(obj, dict):
        obj = obj.get("items")
    if not isinstance(obj, list):
        raise ValueError("蒸馏结果不是数组")
    out = []
    for item in obj[:MAX_DISTILL_ITEMS]:
        entry = _normalize_item(item, now)
        if entry:
            out.append(entry)
    return out


def distill_prompt(records) -> str:
    lines = [
        "你是记忆整理器。把下面几轮对话蒸馏成最多 4 条长期记忆。",
        "只保留持久事实、关系变化、明确承诺、冲突事件；丢弃情绪、寒暄、"
        "一次性信息与聊天口水话。",
        "只输出 JSON 数组；每项：",
        '{"text":"一句话事实","importance":1-5,'
        '"source":"user_explicit|observed|inferred","key":"可选主题键"}',
        "同一主题用同一个 key；没有可记的就输出 []。",
        "对话：",
    ]
    for item in records or []:
        user = str(item.get("user") or "").strip()
        reply = str(item.get("reply") or "").strip()
        if user:
            lines.append(f"对方：{user}")
        if reply:
            lines.append(f"自己：{reply}")
    return "\n".join(lines)


def distill_records(records, provider, now=None) -> list[dict]:
    """调用注入的 provider；失败抛异常，由调用侧入 pending。"""
    if not records:
        return []
    raw = provider(distill_prompt(records))
    return parse_distilled(raw, now)


def _bigrams(text: str) -> set[str]:
    key = "".join(ch for ch in str(text or "")
                  if not ch.isspace()
                  and not unicodedata.category(ch).startswith("P"))
    if len(key) < 2:
        return {key} if key else set()
    return {key[i:i + 2] for i in range(len(key) - 1)}


def _semantic_text(text: str) -> str:
    """本地归一化 + 小词表；不引入嵌入模型，也不做单字替换。"""
    value = unicodedata.normalize("NFKC", str(text or "")).lower()
    for group in _SYNONYM_GROUPS:
        canon = group[0]
        for word in sorted(group[1:], key=len, reverse=True):
            value = value.replace(word, canon)
    return value


def similarity(left: str, right: str) -> float:
    """原始字符二元组与归一后二元组取较大值；否定词保留。"""
    a, b = _bigrams(left), _bigrams(right)
    raw = len(a & b) / len(a | b) if a and b else 0.0
    ca = _bigrams(_semantic_text(left))
    cb = _bigrams(_semantic_text(right))
    sem = len(ca & cb) / len(ca | cb) if ca and cb else 0.0
    return max(raw, sem)


def trust_line(tier, gist="") -> str:
    """四档信任表达由代码查表决定；未知档返回空串。"""
    template = TRUST_EXPRESSIONS.get(str(tier or "").strip().lower())
    if not template:
        return ""
    if "{gist}" in template:
        return template.format(gist=str(gist or "")[:MAX_TEXT])
    return template


def _is_memory_question(query) -> bool:
    return bool(MEMORY_QUESTION_RE.search(str(query or "")))


def ghost_entry(entries, query) -> dict | None:
    """只在无 active 命中时用于 GHOST 档：找已作废但曾存在的条目。"""
    best, best_score = None, 0.0
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("active") is not False:
            continue
        if entry.get("source") == "inferred" or entry.get("unverified"):
            continue
        text = str(entry.get("text") or "")
        if not text:
            continue
        score = similarity(query, text)
        if score >= GHOST_MIN_SIM and score > best_score:
            best, best_score = entry, score
    return best


def _trim_entries(entries, limit: int = MAX_EPISODES) -> list[dict]:
    """按上限裁剪，但为 GHOST 指针保留配额，不把作废条目一起硬删。

    定稿要求「留 GHOST 指针、不硬删」：episodes 到上限时优先丢最旧的
    active 条目，同时给 ``active is False`` 的作废条目留约 1/5 配额；
    active 不足时再把余额让给 GHOST。返回保持原顺序。
    """
    items = [e for e in entries or [] if isinstance(e, dict)]
    try:
        cap = max(0, int(limit))
    except (TypeError, ValueError):
        cap = MAX_EPISODES
    if len(items) <= cap:
        return items
    ghosts = [e for e in items if e.get("active") is False]
    actives = [e for e in items if e.get("active") is not False]
    ghost_keep = min(len(ghosts), GHOST_QUOTA)
    active_keep = min(len(actives), max(0, cap - ghost_keep))
    ghost_keep = min(len(ghosts), max(0, cap - active_keep))
    keep = {id(e) for e in actives[len(actives) - active_keep:]}
    keep.update(id(e) for e in ghosts[len(ghosts) - ghost_keep:])
    return [e for e in items if id(e) in keep]


def _clean_entry(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    text = raw.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    entry = {"text": text.strip()[:MAX_TEXT],
             "at": str(raw.get("at") or "")[:40]}
    try:
        importance = int(raw.get("importance") or 3)
    except (TypeError, ValueError):
        importance = 3
    entry["importance"] = max(1, min(MAX_IMPORTANCE, importance))
    source = str(raw.get("source") or "observed")
    entry["source"] = source if source in SOURCES else "observed"
    entry["active"] = raw.get("active") is not False
    try:
        entry["epoch"] = max(0, int(raw.get("epoch") or 0))
    except (TypeError, ValueError):
        entry["epoch"] = 0
    for key, limit in (("key", 40), ("supersedes", MAX_TEXT),
                       ("superseded_by", MAX_TEXT), ("topic", 60),
                       ("meeting", 64)):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            entry[key] = value.strip()[:limit]
    if entry["source"] == "inferred" or raw.get("unverified") is True:
        entry["unverified"] = True
        entry["source"] = "inferred"
    return entry


def load_episodes(sku, stem="", kind="owner", other="", root=None) -> list[dict]:
    p = episodes_path(sku, stem, kind, other, root)
    if p is None:
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        _warn(str(p), f"episodes 读取失败，按空处理：{exc}")
        return []
    items = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out = [entry for entry in (_clean_entry(x) for x in items) if entry]
    return _trim_entries(out)


def save_episodes(sku, stem="", kind="owner", other="", entries=None,
                  root=None) -> bool:
    p = episodes_path(sku, stem, kind, other, root)
    if p is None:
        return False
    kept = [e for e in (_clean_entry(x) for x in entries or []) if e]
    kept = _trim_entries(kept)
    payload = {"spec": SPEC, "spec_version": SPEC_VERSION,
               "scope": scope_key(sku, stem), "kind": kind,
               "other": str(other or "")[:80], "entries": kept}
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"write:{p}", f"episodes 写盘失败：{exc}")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def list_episode_files(sku, stem="", root=None) -> list[tuple[str, str, Path]]:
    """列出某形象的全部 episodes 文件：``(kind, other, path)``。

    只读目录名，不加载内容；用于记忆治理窗口汇总 owner / pet / meeting
    三类文件。scope 不合法时返回空列表。
    """
    if not valid_sku(sku) or not valid_stem(stem):
        return []
    scope = scope_key(sku, stem)
    base = Path(root).expanduser() if root is not None else default_root()
    try:
        paths = sorted(base.glob(f"{scope}__*.json"))
    except OSError:
        return []
    out: list[tuple[str, str, Path]] = []
    for path in paths:
        name = path.name[:-5]
        if name == f"{scope}__owner":
            out.append(("owner", "", path))
        elif name == f"{scope}__meeting":
            out.append(("meeting", "", path))
        elif name.startswith(f"{scope}__pet__"):
            other = name[len(scope) + len("__pet__"):]
            if other:
                out.append(("pet", other[:80], path))
    return out


def clear_episodes(sku, stem="", root=None) -> int:
    """删除某形象的全部 episodes 文件；返回删除个数，失败静默跳过。"""
    removed = 0
    for _kind, _other, path in list_episode_files(sku, stem, root):
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def merge_entries(entries, items) -> list[dict]:
    """写入前去重 / supersede：旧版本保留，只把 ``active`` 置 False。"""
    kept = [dict(e) for e in entries or [] if isinstance(e, dict)]
    for item in items or []:
        new = _clean_entry(item)
        if new is None:
            continue
        duplicate = next(
            (e for e in kept if e.get("active") is not False
             and similarity(e.get("text", ""), new["text"]) >= DEDUP_RATIO),
            None)
        if duplicate is not None:
            continue
        key = new.get("key")
        if key:
            for old in kept:
                if old.get("active") is False or old.get("key") != key:
                    continue
                old["active"] = False
                old["superseded_by"] = new["text"]
                new.setdefault("supersedes", old.get("text", ""))
        kept.append(new)
    return _trim_entries(kept)


def recall(entries, query, limit: int = 5, now=None, relation: int = 0) -> list[dict]:
    """sim + recency + importance + relation − redundancy；inferred 不召回。"""
    try:
        cap = max(1, int(limit))
    except (TypeError, ValueError):
        cap = 5
    moment = time.time() if now is None else float(now)
    scored = []
    for entry in entries or []:
        if not isinstance(entry, dict) or entry.get("active") is False:
            continue
        if entry.get("source") == "inferred" or entry.get("unverified"):
            continue
        text = str(entry.get("text") or "")
        if not text:
            continue
        sim = similarity(query, text)
        try:
            stamp = time.mktime(time.strptime(str(entry.get("at") or ""),
                                              "%Y-%m-%dT%H:%M:%S"))
            days = max(0.0, (moment - stamp) / 86400.0)
        except (TypeError, ValueError, OverflowError):
            days = 30.0
        recency = 1.0 / (1.0 + days / 30.0)
        importance = max(1, min(MAX_IMPORTANCE,
                                int(entry.get("importance") or 3))) / 5.0
        rel = max(0, min(5, int(relation or 0))) / 5.0
        score = 0.5 * sim + 0.2 * recency + 0.2 * importance + 0.1 * rel
        scored.append([score, entry])
    picked: list[dict] = []
    while scored and len(picked) < cap:
        for row in scored:
            if picked:
                redundancy = max(similarity(row[1].get("text", ""),
                                            p.get("text", "")) for p in picked)
                row[0] -= 0.3 * redundancy
        scored.sort(key=lambda pair: pair[0], reverse=True)
        picked.append(scored.pop(0)[1])
    return picked


def enqueue_pending(scope, records, root=None) -> bool:
    payload = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "scope": str(scope), "records": list(records or [])}
    return _append_jsonl(pending_path(root), payload)


def load_pending(scope=None, root=None) -> list[dict]:
    items = _read_jsonl(pending_path(root))
    if scope is None:
        return items
    return [x for x in items if str(x.get("scope") or "") == str(scope)]


def rewrite_pending(remaining, root=None) -> bool:
    p = pending_path(root)
    if not remaining:
        try:
            p.unlink()
        except (FileNotFoundError, OSError):
            return True
        return True
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n"
                               for x in remaining), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"pending:{p}", f"pending 写盘失败：{exc}")
        return False
    return True


def retry_pending(sku, stem="", kind="owner", other="", provider=None,
                  root=None, now=None) -> int:
    """下轮补写：成功的移出队列，失败的保留。返回成功条数。"""
    if provider is None:
        return 0
    scope = scope_key(sku, stem)
    pending = load_pending(None, root)
    remaining, written = [], 0
    for item in pending:
        if str(item.get("scope") or "") != scope:
            remaining.append(item)
            continue
        try:
            items = distill_records(item.get("records") or [], provider, now)
        except Exception:              # noqa: BLE001 —— 失败继续留在队列
            remaining.append(item)
            continue
        if not items:
            continue
        entries = load_episodes(sku, stem, kind, other, root)
        save_episodes(sku, stem, kind, other, merge_entries(entries, items),
                      root)
        written += len(items)
    rewrite_pending(remaining, root)
    return written


def epoch_path(sku, stem="", root=None) -> Path | None:
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    return ((Path(root) if root else default_root())
            / f"{scope_key(sku, stem)}.tier")


def read_epoch(sku, stem="", root=None) -> int:
    p = epoch_path(sku, stem, root)
    if p is None:
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return max(0, int(data.get("epoch") if isinstance(data, dict) else 0))
    except (OSError, ValueError, TypeError):
        return 0


def bump_epoch(sku, stem="", root=None) -> int:
    """按「蒸馏轮次」推进档位纪元；不用墙钟。"""
    p = epoch_path(sku, stem, root)
    if p is None:
        return 0
    value = read_epoch(sku, stem, root) + 1
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"epoch": value}), encoding="utf-8")
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    except OSError as exc:
        _warn(f"epoch:{p}", f"档位纪元写盘失败：{exc}")
        return 0
    return value


def tier_of_entry(entry, sku, stem="", root=None) -> str:
    if isinstance(entry, dict) and entry.get("source") == "user_explicit":
        return "exact"            # 显式事实骨架免疫模糊
    current = read_epoch(sku, stem, root)
    try:
        epoch = int(entry.get("epoch") or 0) if isinstance(entry, dict) else 0
    except (TypeError, ValueError):
        epoch = 0
    return "exact" if current > 0 and epoch == current else "fuzzy"


def maybe_distill(sku, stem="", kind="owner", other="", provider=None,
                  every: int = DEFAULT_DISTILL_EVERY, root=None,
                  now=None) -> int:
    """到 N 轮才蒸馏；失败入 pending。返回本轮落盘条数。"""
    scope = scope_key(sku, stem)
    try:
        cap = max(MIN_DISTILL_EVERY, min(MAX_DISTILL_EVERY, int(every)))
    except (TypeError, ValueError):
        cap = DEFAULT_DISTILL_EVERY
    total = count_raw(scope, root)
    written = 0
    if total > 0 and total % cap == 0:
        records = recent_raw(scope, cap, root)
        try:
            items = distill_records(records, provider, now) if provider else []
        except Exception:              # noqa: BLE001 —— 入队下轮补写
            enqueue_pending(scope, records, root)
            return 0
        if items:
            epoch = bump_epoch(sku, stem, root)
            for item in items:
                item["epoch"] = epoch
            entries = load_episodes(sku, stem, kind, other, root)
            save_episodes(sku, stem, kind, other,
                          merge_entries(entries, items), root)
            written += len(items)
    written += retry_pending(sku, stem, kind, other, provider, root, now)
    return written


def on_turn(cfg, sku, stem="", user="", reply="", peer="owner",
            kind="owner", other="", provider=None, now=None,
            root=None, affinity=0) -> int:
    """单轮入口：开关关时零写盘、零调用。"""
    if not auto_write_enabled(cfg):
        return 0
    append_raw(sku, stem, peer, user, reply, now, root, affinity)
    if provider is None:
        return 0
    return maybe_distill(sku, stem, kind, other, provider,
                         distill_every(cfg), root, now)


def recall_for_prompt(cfg, sku, stem="", query="", kind="owner",
                      other="", limit=5, relation=0, now=None,
                      root=None) -> list[str]:
    """把相关 episodes 召回成 prompt 短句；开关关时返回空列表。"""
    if not auto_write_enabled(cfg):
        return []
    entries = load_episodes(sku, stem, kind, other, root)
    picked = recall(entries, query, limit, now, relation)
    return [str(item.get("text") or "") for item in picked
            if item.get("text")]


# ---------------------------------------------------------------- v0.5.1
def hot_path(meeting_id, root=None) -> Path | None:
    value = str(meeting_id or "")
    if not value or len(value) > 64 or not MEETING_RE.fullmatch(value):
        return None
    return (Path(root) if root else default_root()) / ".hot" / f"{value}.jsonl"


def _hot_cursor_path(meeting_id, root=None) -> Path | None:
    p = hot_path(meeting_id, root)
    return p.with_suffix(".cursor") if p else None


def count_slots(meeting_id, root=None) -> int:
    p = hot_path(meeting_id, root)
    return len(_read_jsonl(p)) if p else 0


def _append_event(meeting_id, turn, speaker, target, act, topic, detail,
                  root=None) -> bool:
    """事件原文只对命中 act 的轮写；``id`` 与 ``.hot.raw`` 是同一个 ``#t``。"""
    text = redact(detail, MAX_DETAIL)
    if not text:
        return False
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "id": f"#{turn}", "meeting": str(meeting_id),
              "speaker": str(speaker), "target": str(target or "")[:40],
              "act": str(act), "topic": str(topic or "")[:MAX_TOPIC],
              "detail": text}
    return _append_jsonl(raw_path(None, root), record)


def append_turn(meeting_id, t, speaker, target="", act="neutral",
                stance="", topic="", raw="", root=None, detail="") -> int:
    """每轮 0 调用的结构化槽位；返回该会议累计条数（失败 -1）。

    ``#t`` 是唯一键：``.hot.raw`` 与 ``.raw.id`` 写同一个值，回查用
    ``(meeting, #t)``，不另建映射表。``detail`` 截断后作为 ``say`` 留在热
    槽位（供给蒸馏），但只有 ``act != neutral`` 时才额外落 ``.raw``；
    寒暄轮不写原文事件。
    """
    p = hot_path(meeting_id, root)
    if p is None:
        return -1
    try:
        turn = max(0, int(t))
    except (TypeError, ValueError):
        return -1
    speaker = str(speaker or "")
    if not valid_sku(speaker):
        return -1
    act_value = act if act in ACTS else "neutral"
    payload = {"t": turn, "meeting": str(meeting_id),
               "speaker": speaker, "target": str(target or "")[:40],
               "act": act_value,
               "stance": str(stance or "")[:20],
               "topic": redact(topic, MAX_TOPIC),
               "raw": str(raw or f"#{turn}")[:20],
               "say": redact(detail, MAX_SAY)}
    if not _append_jsonl(p, payload):
        return -1
    if act_value != "neutral":
        _append_event(meeting_id, turn, speaker, payload["target"],
                      act_value, payload["topic"], detail, root)
    return count_slots(meeting_id, root)


def event_records(meeting_id, root=None) -> list[dict]:
    """读某场会议的事件原文；定位键是 ``(meeting, #t)``，不建映射表。"""
    value = str(meeting_id or "")
    if not value:
        return []
    folder = (Path(root) if root else default_root()) / ".raw"
    try:
        files = sorted(p for p in folder.iterdir() if p.suffix == ".jsonl")
    except OSError:
        return []
    out: list[dict] = []
    for path in files:
        for item in _read_jsonl(path):
            if str(item.get("meeting") or "") != value:
                continue
            if str(item.get("detail") or ""):
                out.append(item)
    return out


def load_slots(meeting_id, root=None) -> list[dict]:
    p = hot_path(meeting_id, root)
    if p is None:
        return []
    slots = []
    for item in _read_jsonl(p)[-MAX_SLOTS:]:
        speaker = str(item.get("speaker") or "")
        if not valid_sku(speaker):
            continue
        slots.append({"t": max(0, int(item.get("t") or 0)),
                      "meeting": str(meeting_id),
                      "speaker": speaker,
                      "target": str(item.get("target") or "")[:40],
                      "act": item.get("act") if item.get("act") in ACTS
                      else "neutral",
                      "stance": str(item.get("stance") or "")[:20],
                      "topic": str(item.get("topic") or "")[:MAX_TOPIC],
                      "raw": str(item.get("raw") or "")[:20],
                      "say": str(item.get("say") or "")[:MAX_SAY]})
    return slots


def _read_cursor(meeting_id, root=None) -> int:
    p = _hot_cursor_path(meeting_id, root)
    if p is None:
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    try:
        return max(0, int(data.get("cursor") if isinstance(data, dict) else 0))
    except (TypeError, ValueError):
        return 0


def _write_cursor(meeting_id, cursor: int, root=None) -> bool:
    p = _hot_cursor_path(meeting_id, root)
    if p is None:
        return False
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"cursor": int(cursor)}), encoding="utf-8")
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    except OSError as exc:
        _warn(f"cursor:{p}", f"蒸馏游标写盘失败：{exc}")
        return False
    return True


def _display_name(sku, stem, names=None) -> str:
    """内部 id → 人设/素材显示名；支持 sku、sku::stem、sku--stem 三种键。"""
    mapping = names if isinstance(names, dict) else {}
    for key in (f"{sku}::{stem}", f"{sku}--{stem}", str(sku)):
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:40]
    return str(sku or "")


def views_prompt(slots, allowed, names=None) -> str:
    """把槽位整理成多视角蒸馏 prompt：带显示名和实际发言 ``say``。

    JSON 键仍用内部 sku（parse_views / 落盘按 sku 定位），但正文和 gist
    一律用显示名，避免模型只看到 ``custom`` 之类的内部键。
    """
    names = names if isinstance(names, dict) else {}
    listing = []
    for sku in sorted(allowed):
        label = _display_name(sku, allowed.get(sku, ""), names)
        listing.append(f"- {label}（内部 id：{sku}）" if label != sku
                       else f"- {label}")
    lines = [
        "你是记忆整理器。把下面一场讨论的逐轮槽位，按桌宠各写一句 gist。",
        "硬规则：gist 用上面列出的显示名，不要写内部 id；每行标明谁说的；"
        "提案在被接受前不算决定；Never invented。",
        "只输出一个 JSON 对象，键只能是下面这些内部 id，值是 "
        '{"topic": "话题", "gist": "一句话事实"}；没有可记的就输出 {}。',
        "不要写好感度 / 心数 / 关系格子；gist 最多 80 字。",
        "桌宠：",
        *listing,
        "槽位：",
    ]
    for slot in slots or []:
        sku = str(slot.get("speaker") or "")
        target = str(slot.get("target") or "")
        who = _display_name(sku, allowed.get(sku, ""), names)
        to = (_display_name(target, allowed.get(target, ""), names)
              if target else "主人")
        line = (f"#{slot.get('t')} {who}->{to} act:{slot.get('act')} "
                f"stance:{slot.get('stance') or '-'} "
                f"topic:{slot.get('topic') or '-'}")
        say = str(slot.get("say") or "").strip()
        if say:
            line += f" say:{say}"
        else:
            line += f" raw:{slot.get('raw') or '-'}"
        lines.append(line)
    return "\n".join(lines)


def parse_views(raw, allowed) -> dict[str, dict]:
    """严格解析多视角蒸馏：JSON 对象，键必须在 allowed 内。"""
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        obj = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("蒸馏结果不是 JSON") from exc
    if not isinstance(obj, dict):
        raise ValueError("蒸馏结果不是对象")
    names = {str(x) for x in (allowed or ())}
    views: dict[str, dict] = {}
    for key, value in obj.items():
        if str(key) not in names or not isinstance(value, dict):
            continue
        gist = redact(value.get("gist"), MAX_TEXT)
        if not gist:
            continue
        views[str(key)] = {"topic": redact(value.get("topic"), 60),
                           "gist": gist}
    return views


def _agent_pairs(agents):
    pairs: list[tuple[str, str]] = []
    for item in agents or ():
        if isinstance(item, dict):
            sku, stem = str(item.get("sku") or ""), str(item.get("stem") or "")
        else:
            try:
                sku, stem = str(item[0] or ""), str(item[1] or "")
            except (TypeError, IndexError):
                continue
        if valid_sku(sku) and valid_stem(stem) and (sku, stem) not in pairs:
            pairs.append((sku, stem))
    return pairs


def distill_meeting(meeting_id, agents, provider, need: int = DEFAULT_DISTILL_EVERY,
                    force: bool = False, root=None, now=None,
                    names=None) -> dict[str, int]:
    """累计 N 条新槽位后一次调用；按 sku 各写一份 gist。失败不改游标。

    ``names`` 是 ``{sku / sku::stem: 显示名}``，只影响 prompt 用词，
    落盘仍按 sku 定位。``force`` 用于散会时把剩余槽位补蒸馏一次。
    """
    pairs = _agent_pairs(agents)
    if not pairs or provider is None:
        return {}
    slots = load_slots(meeting_id, root)
    cursor = _read_cursor(meeting_id, root)
    pending = slots[cursor:]
    try:
        cap = max(MIN_DISTILL_EVERY, int(need))
    except (TypeError, ValueError):
        cap = DEFAULT_DISTILL_EVERY
    if not pending or (len(pending) < cap and not force):
        return {}
    allowed = dict(pairs)
    try:
        text = provider(views_prompt(pending, allowed, names))
        views = parse_views(text, allowed)
    except Exception:              # noqa: BLE001 —— 抽取失败不中断对话
        return {}
    written: dict[str, int] = {}
    for sku, view in views.items():
        epoch = bump_epoch(sku, allowed[sku], root)
        entry = {"text": view["gist"], "topic": view.get("topic") or "",
                 "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "key": f"meeting:{meeting_id}"[:40],
                 "meeting": str(meeting_id), "epoch": epoch,
                 "source": "observed", "importance": 3}
        with _WRITE_LOCK:
            entries = load_episodes(sku, allowed[sku], "meeting", "", root)
            save_episodes(sku, allowed[sku], "meeting", "",
                          merge_entries(entries, [entry]), root)
        written[sku] = 1
    if written:
        _write_cursor(meeting_id, len(slots), root)
    return written


def _clip(text, limit: int) -> str:
    value = str(text or "").strip().replace("\n", " ")
    return value[:limit]


def write_meeting_digest(meeting_id, agents, topic="", names=None,
                         root=None, slots=None) -> dict[str, int]:
    """散会兜底：不调模型，按参与者与本人实际发言写一条会议摘要。

    这是「对会议的基本认识」：即使一场短会不足 N 条、从未触发 LLM
    蒸馏，每只参会桌宠也会得到一条含对方名字和发言的 meeting episode。
    条目 ``epoch`` 取当前纪元，下一次蒸馏推进纪元后自然从 exact 退回
    fuzzy，属于刻意设计的淡化路径，而不是被删掉。
    """
    pairs = _agent_pairs(agents)
    if not pairs:
        return {}
    mapping = dict(names) if isinstance(names, dict) else {}
    for item in agents:
        if not isinstance(item, dict):
            continue
        sku = str(item.get("sku") or "")
        stem = str(item.get("stem") or "")
        label = str(item.get("name") or "").strip()
        if sku and label:
            mapping.setdefault(sku, label)
            mapping.setdefault(f"{sku}::{stem}", label)
    names = mapping
    slots = load_slots(meeting_id, root) if slots is None else slots
    labels = {pair: _display_name(pair[0], pair[1], names) for pair in pairs}
    spoken: dict[str, list[str]] = {}
    for slot in slots or []:
        say = _clip(slot.get("say"), MAX_SAY)
        if say:
            spoken.setdefault(str(slot.get("speaker") or ""), []).append(say)
    if not spoken:
        return {}
    topic = redact(topic, 60)
    written: dict[str, int] = {}
    for pair in pairs:
        sku, stem = pair
        others = [labels[p] for p in pairs if p != pair]
        text = (f"和{'、'.join(others) or '主人'}讨论了「{topic}」"
                if topic else f"和{'、'.join(others) or '主人'}聊了一次")
        own = spoken.get(sku) or []
        if own:
            text += f"；我说「{_clip(own[0], 40)}」"
        for other in pairs:
            if other == pair:
                continue
            lines = spoken.get(other[0]) or []
            if lines:
                text += f"；{labels[other]}说「{_clip(lines[0], 40)}」"
                break
        epoch = bump_epoch(sku, stem, root)
        entry = {"text": text[:MAX_TEXT], "topic": topic,
                 "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "key": f"digest:{meeting_id}"[:40],
                 "meeting": str(meeting_id), "epoch": epoch,
                 "source": "observed", "importance": 3}
        with _WRITE_LOCK:
            entries = load_episodes(sku, stem, "meeting", "", root)
            save_episodes(sku, stem, "meeting", "",
                          merge_entries(entries, [entry]), root)
        written[sku] = 1
    return written


def _event_detail_lines(meeting, sku, query, root=None,
                        limit: int = RECALL_DETAILS) -> list[dict]:
    """按当前输入匹配 topic/act，取最多 K 条主干 detail；不拼整场原文。"""
    scored: list[list] = []
    for item in event_records(meeting, root):
        if str(item.get("speaker") or "") != str(sku) \
                and str(item.get("target") or "") != str(sku):
            continue
        hay = f"{item.get('topic') or ''} {item.get('detail') or ''}"
        score = similarity(query, hay)
        if score <= MIN_EVENT_SIM:
            continue
        scored.append([score, item])
    scored.sort(key=lambda pair: pair[0], reverse=True)
    picked: list[dict] = []
    seen: set[str] = set()
    for _score, item in scored:
        ident = str(item.get("id") or "")
        if not ident or ident in seen:
            continue
        seen.add(ident)
        picked.append(item)
        if len(picked) >= max(1, int(limit)):
            break
    return picked


def _load_recall_pool(sku, stem, root) -> list[dict]:
    """owner + meeting 合并召回；``_kind`` 只在内存里标注回写目标。"""
    owner = load_episodes(sku, stem, "owner", "", root)
    meeting = load_episodes(sku, stem, "meeting", "", root)
    for entry in owner:
        entry["_kind"] = "owner"
    for entry in meeting:
        entry["_kind"] = "meeting"
    return owner + meeting


def _cue_hit(entry, sku, query, root) -> bool:
    """当前输入是否给出足够强的 cue；meeting 条目可回读主干即算命中。"""
    meeting = entry.get("meeting")
    if meeting and _event_detail_lines(meeting, sku, query, root):
        return True
    return similarity(query, str(entry.get("text") or "")) >= CUE_MIN_SIM


def _persist_tier(entry, sku, stem, root, revive: bool = False) -> bool:
    """把 cue 命中的旧条目写回当前纪元；ghost 另需解除作废。"""
    kind = entry.get("_kind") or "owner"
    if kind not in ("owner", "meeting"):
        return False
    with _WRITE_LOCK:
        entries = load_episodes(sku, stem, kind, "", root)
        target = next((item for item in entries
                       if item.get("text") == entry.get("text")
                       and item.get("at") == entry.get("at")), None)
        if target is None:
            return False
        if revive:
            target["active"] = True
            target.pop("superseded_by", None)
        epoch = read_epoch(sku, stem, root)
        if epoch > 0:
            target["epoch"] = epoch
        if not save_episodes(sku, stem, kind, "", entries, root):
            return False
    if "active" in target:
        entry["active"] = target["active"]
    if "epoch" in target:
        entry["epoch"] = target["epoch"]
    entry.pop("superseded_by", None)
    return True


def _render_recall(entry, tier, sku, query, root, lines) -> None:
    gist = str(entry.get("text") or "")[:MAX_TEXT]
    stamp = str(entry.get("at") or "")
    scope = stamp[:7] if len(stamp) >= 7 else "unknown"
    strength = similarity(query, gist)
    details = []
    if tier == "exact":
        details = _event_detail_lines(entry.get("meeting"), sku, query, root)
    marker = ",".join(str(item.get("id") or "") for item in details) or "none"
    lines.append(f"[recall] tier: {tier[:8]} | strength: {strength:.2f} | "
                 f"scope: {scope} | raw: {marker} | source: code")
    lines.append(trust_line(tier, gist))
    for item in details:
        lines.append(
            f"{str(item.get('act') or 'neutral')} "
            f"{str(item.get('speaker') or '')}->"
            f"{str(item.get('target') or 'owner')}："
            f"{str(item.get('detail') or '')[:MAX_DETAIL]}")


def recall_block(cfg, sku, stem="", query="", tier=None,
                 root=None) -> str:
    """按 cue 召回多条 gist；fuzzy/ghost 命中 cue 时回读主干并升回 exact。

    ``tier`` 为 None 时按条目所在蒸馏纪元判断 exact / fuzzy，最多取
    ``RECALL_LIMIT`` 条，每条独立渲染 ``[recall]``。fuzzy 条目命中 cue 后
    写回当前纪元、当轮按 exact 输出；ghost 仅在带 ``meeting`` 且能回读
    主干时复活，否则只回标签、不泄露旧文本。无命中才走 ghost / none。
    显式传入 ``tier`` 时保留旧的单条语义。
    """
    if not auto_write_enabled(cfg):
        return ""
    entries = _load_recall_pool(sku, stem, root)
    explicit_tier = tier is not None
    picked = recall(entries, query, 1 if explicit_tier else RECALL_LIMIT)
    if len(picked) > 1:
        picked = [picked[0]] + [
            entry for entry in picked[1:]
            if similarity(query, str(entry.get("text") or ""))
            >= MIN_RECALL_SIM or _cue_hit(entry, sku, query, root)]
    if not picked:
        ghost = ghost_entry(entries, query)
        if ghost is not None:
            if (ghost.get("meeting")
                    and _event_detail_lines(ghost["meeting"], sku, query, root)
                    and _persist_tier(ghost, sku, stem, root, revive=True)):
                lines: list[str] = []
                _render_recall(ghost, "exact", sku, query, root, lines)
                return "\n".join(lines)
            stamp = str(ghost.get("at") or "")
            scope = stamp[:7] if len(stamp) >= 7 else "unknown"
            strength = similarity(query, str(ghost.get("text") or ""))
            line = (f"[recall] tier: ghost | strength: {strength:.2f} | "
                    f"scope: {scope} | raw: none | source: code")
            return f"{line}\n{trust_line('ghost')}"
        if _is_memory_question(query):
            line = ("[recall] tier: none | strength: 0.00 | "
                    "scope: unknown | raw: none | source: code")
            return f"{line}\n{trust_line('none')}"
        return ""
    current = read_epoch(sku, stem, root)
    lines: list[str] = []
    for entry in picked:
        entry_tier = tier
        if entry_tier is None:
            entry_tier = tier_of_entry(entry, sku, stem, root)
        entry_tier = str(entry_tier or "").strip().lower()
        if entry_tier not in TRUST_TIERS:
            entry_tier = "fuzzy"
        if (entry_tier == "fuzzy" and current > 0
                and _cue_hit(entry, sku, query, root)
                and _persist_tier(entry, sku, stem, root)):
            entry_tier = "exact"
        _render_recall(entry, entry_tier, sku, query, root, lines)
    return "\n".join(lines)

