#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 纯逻辑层：人设 prompt、JSON 解析、词表裁剪、配置读取。

零 Qt、零第三方依赖，可被 CI 五包环境直接收集。
本模块**不** import upgrade_core / ui_app / pet_window / chat_worker。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

MAX_TEXT = 30          # 回复字数默认上限（可在桌宠设置里改）
MIN_TEXT = 10
MAX_TEXT_CUSTOM = 10000
MAX_RAW_TEXT = 12000   # 解析前先挡住的异常长文本（要容得下 10000 字正文）
DEFAULT_REPLY = {"text": "…", "emotion": "normal", "action": "none"}
# 语义提示只允许封闭覆盖层键；它只改变取图，不改变状态名 / 词表。
MOOD_KEYS = ("joy", "sleepy", "angry", "sad", "shy")

# effect_table.json 里「效果 id → 表情状态」的投影；derive_allowed 只看
# effects.enabled 的 id，不读表本身（避免多一份运行时依赖）。
_EFFECT_STATES = {
    "blink": "blink",
    "slow_blink": "blink",
    "half": "half",
    "wink_r": "wink_r",
    "perk": "surprise",
    "yawn": "surprise",
    "zzz": "half",
}

_DEFAULT_CHAT = {
    "enabled": False,
    "base_url": "",
    "model": "",
    "key_env": "DESKTOP_PET_API_KEY",
    "thinking": False,
    "search": False,      # 服务端联网搜索参数，默认关；按 provider 声明字段
    "web_search": True,   # 应用侧联网检索（先搜再喂），默认开；需 web_search 配置
    "search_mode": "tool",  # tool=模型自主调用搜索（默认）；inject=每次先搜再喂
    "allow_launch": False,  # 对话能否调用 launch:* 动作（默认关，避免聊天代开程序）
    "voice": False,       # AI 回复朗读；需先在桌宠空间选好音色，默认关
    "timeout_ms": 8000,
    "max_tokens": 512,
    "reply_chars": MAX_TEXT,  # 单条回复字数上限，默认 30

    "history": 10,
    "json_mode": "object",
    "retry": 0,           # 失败重试次数（默认关）；已吐字不再重试
    "usage_log": False,   # token / 费用估算只打类别，默认关
    "keyring": False,     # 可选系统钥匙串，默认关
    "key_file": "",       # 可选 0600 key 文件，环境变量优先
}

# 自动记忆默认开：每轮原文 0 调用落盘，每 5 轮蒸馏一次。
# 显式存过 false 的配置仍尊重用户选择（空块按默认 true 补齐）。
_DEFAULT_MEMORY = {"enabled": True, "distill_every": 5}
# 人设两层（性格形式层 + 故事层）默认开启；agent.json 显式写 false 可关
_DEFAULT_PERSONA_V5 = {"enabled": True}
# 人设 / 记忆 skill 默认选中；显式写空字符串 = 用户主动关闭该 skill。
_DEFAULT_SKILLS = {"persona": "persona_form", "memory": "memory_default"}
# 娱乐讨论缺省开启；界面不提供开关，字段仅为旧配置兼容保留。
_DEFAULT_ENTERTAINMENT = {"enabled": True}

# 单次回复 token 上限：常用档位 + 自定义。
# 档位按主流模型常见的输出上限取；自定义允许填任意正整数，只防溢出。
TOKEN_PRESETS = (512, 1024, 2048, 4096, 8192, 16384, 32768)
MIN_MAX_TOKENS = 1
NORMAL_MAX_TOKENS = 1024
REASONING_MAX_TOKENS = 32768
MAX_CUSTOM_TOKENS = 1_000_000_000


def _default_copy(default) -> dict | None:
    return None if default is None else dict(default)


def clamp_reply_chars(value, default: int = MAX_TEXT) -> int:
    """把回复字数上限夹到 [10, 10000]；非法值回落到 default。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = int(default)
    return max(MIN_TEXT, min(MAX_TEXT_CUSTOM, n))


def _now_line(now=None) -> str:
    """本地时间一行，带星期；模型没有实时时钟，必须由 prompt 提供。"""
    t = time.localtime() if now is None else time.localtime(now)
    week = "一二三四五六日"[t.tm_wday]
    return time.strftime("%Y年%m月%d日 %H:%M", t) + f" 星期{week}"


def build_system_prompt(persona: dict, allowed: dict, memories=None,
                        now=None, persona_block: str = "",
                        relation_block: str = "", lore_block: str = "",
                        max_text: int = MAX_TEXT) -> str:
    """按运行时词表拼 system prompt；词表为空时只留 normal / none。

    `persona_block` 是用户自备的只读人设卡（见 persona_card.py），
    `relation_block` / `lore_block` 是 v0.5.0 的心数纯值与故事命中段。
    三段都为空时 prompt 与 v0.4.0 完全一致；固定顺序为
    persona → relation → lore → 当前时间。
    `max_text` 是单条回复的字数上限（默认 30，桌宠设置里可改）。
    """
    p = persona if isinstance(persona, dict) else {}
    name = str(p.get("name") or "桌宠")
    persona_text = str(p.get("persona") or "")
    story = str(p.get("story") or "").strip()
    story_line = f"故事背景：{story}\n" if story else ""
    limit = clamp_reply_chars(max_text)
    style = str(p.get("style") or f"一句口语，不超过 {limit} 字")
    card_block = str(persona_block or "").strip()
    card_block = f"\n{card_block}\n" if card_block else ""
    extra_block = ""
    for block in (relation_block, lore_block):
        text = str(block or "").strip()
        if text:
            extra_block += f"\n{text}\n"
    emos = [str(x) for x in (allowed or {}).get("emotion") or []]
    acts = [str(x) for x in (allowed or {}).get("action") or []]
    if "normal" not in emos:
        emos.insert(0, "normal")
    emotion_line = "、".join(emos)
    action_line = "、".join(acts) if acts else "（无可用动作，只能填 none）"
    memory_block = ""
    lines = [str(m).strip() for m in (memories or []) if str(m).strip()]
    if lines:
        memory_block = ("\n已知的长期记忆（用户显式要求记住，只作参考，"
                        "不要复述原文；这些是用户的事，不是你的身世，"
                        "不要改写成第一人称经历）：\n"
                        + "\n".join(f"- {m}" for m in lines) + "\n")
    return (
        f"你是{name}。{persona_text}\n"
        f"{story_line}"
        f"说话风格：{style}\n"
        f"{card_block}"
        f"{extra_block}"
        f"当前时间：{_now_line(now)}\n"
        f"{memory_block}"
        "\n"
        "只输出严格 JSON（json），不要 markdown、不要解释、不要跳出角色：\n"
        '{"text":"...","emotion":"...","action":"...",'
        '"mood_hint":"...","remember":"..."}\n'
        "\n"
        f"emotion 只能从以下值里选：{emotion_line}\n"
        f"action 只能从以下值里选：{action_line}，没有动作就填 \"none\"\n"
        f"mood_hint 只能从以下值里选或省略：{'、'.join(MOOD_KEYS)}\n"
        "remember 只在用户明确要求记住时填写，否则省略；不要写入聊天全文。\n"
        "你不会眨眼，眨眼由宠物自己控制；不要试图指挥眨眼。\n"
        f"text 超过 {limit} 字自行截断。\n"
    )


def safe_parse(raw: str, default=DEFAULT_REPLY) -> dict | None:
    """严格 JSON 解析；任何不合格输入整体归一到 default。

    default=None 时返回 None（worker 用它区分「乱码」与「合法默认值」）。
    """
    if not isinstance(raw, str) or not raw.strip():
        return _default_copy(default)
    if len(raw) > MAX_RAW_TEXT:
        return _default_copy(default)
    try:
        obj = json.loads(raw)
    except (TypeError, ValueError):
        return _default_copy(default)
    if not isinstance(obj, dict):
        return _default_copy(default)
    text = obj.get("text")
    emotion = obj.get("emotion")
    action = obj.get("action")
    if not all(isinstance(v, str) for v in (text, emotion, action)):
        return _default_copy(default)
    out = {"text": text, "emotion": emotion, "action": action}
    hint = obj.get("mood_hint")
    if hint in MOOD_KEYS:
        out["mood_hint"] = hint
    remember = obj.get("remember")
    if isinstance(remember, str) and remember.strip():
        out["remember"] = remember.strip()[:200]
    return out


_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def parse_json_reply(raw: str, default=None) -> dict | None:
    """先严格解析；失败时从代码围栏或前后说明里抠第一个 JSON 对象。

    联网搜索常把正文写成「说明 + ```json ... ``` + 引用链接」，服务端也可能
    忽略 ``response_format``。这里只做容错提取，字段校验仍交给 safe_parse。
    """
    got = safe_parse(raw, None)
    if got is not None:
        return got
    if not isinstance(raw, str):
        return _default_copy(default)
    text = raw.strip()
    if len(text) > MAX_RAW_TEXT * 2:
        return _default_copy(default)
    candidates = []
    fence = _JSON_FENCE.search(text)
    if fence:
        candidates.append(fence.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start:end + 1])
    for cand in candidates:
        got = safe_parse(cand.strip(), None)
        if got is not None:
            return got
    # 模型偶尔把回复包进数组（[{"text":…}, …]）：取第一个像回复的元素
    try:
        loaded = json.loads(text)
    except (TypeError, ValueError):
        loaded = None
    if isinstance(loaded, list):
        for item in loaded:
            if isinstance(item, dict):
                got = safe_parse(json.dumps(item, ensure_ascii=False), None)
                if got is not None:
                    return got
    return _default_copy(default)


_TEXT_KEY = re.compile(r'"text"\s*:\s*"')


def partial_text(raw: str) -> str:
    """从流式 JSON 里取出已到达的 `text` 值，供气泡逐字显示。

    模型被要求输出整个 JSON，chunk 里带的是 `{"text":"你` 这类片段；
    直接把原文塞进气泡会先闪一串括号和字段名。
    """
    if not isinstance(raw, str):
        return ""
    m = _TEXT_KEY.search(raw)
    if not m:
        s = raw.lstrip()
        # 还在 JSON 头部（还没到 text 字段）→ 返回空，气泡显示省略号；
        # json_mode=none / 模型不按 JSON 吐纯文本 → 回退为可见原文尾部。
        if not s or s.startswith("{"):
            return ""
        return s[-MAX_TEXT:]
    start = m.end()
    i, esc = start, False
    while i < len(raw):
        ch = raw[i]
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            break
        i += 1
    frag = raw[start:i]
    try:
        return json.loads('"' + frag + '"')
    except ValueError:
        return (frag.replace("\\n", "\n").replace("\\t", "\t")
                .replace('\\"', '"').replace("\\\\", "\\"))


_EMOTION_KEY = re.compile(r'"emotion"\s*:\s*"([^"\\]{1,40})"')
_ACTION_KEY = re.compile(r'"action"\s*:\s*"([^"\\]{1,40})"')
_MOOD_KEY = re.compile(r'"mood_hint"\s*:\s*"([^"\\]{1,20})"')


def salvage_reply(raw: str) -> dict | None:
    """解析失败时的兜底：从残缺 JSON 里抠出 text / emotion / action。

    模型偶尔把对象写成 ``[("text":"…","emotion":"normal","action":"none")]``
    这类括号错位的形式，严格解析整体失败。此时若把原文当正文，气泡和朗读
    都会把 emotion 字段一起带出来，所以先按 `text` 字段抠正文，抠不到才
    退回整段原文。空输入返回 None。
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = partial_text(raw).strip() if _TEXT_KEY.search(raw) else ""
    if not text:
        text = raw.strip()
    if not text:
        return None
    out = {"text": text[:MAX_RAW_TEXT], "emotion": "normal", "action": "none"}
    m = _EMOTION_KEY.search(raw)
    if m:
        out["emotion"] = m.group(1)
    m = _ACTION_KEY.search(raw)
    if m:
        out["action"] = m.group(1)
    m = _MOOD_KEY.search(raw)
    if m and m.group(1) in MOOD_KEYS:
        out["mood_hint"] = m.group(1)
    return out


def model_history(history) -> list[dict]:
    """把本地多轮记录转成发给模型的 messages。

    本地 / 聊天记录里的 assistant 存的是纯正文，但 prompt 要求每轮都输出
    JSON。历史里的 assistant 若直接发纯文本，长对话后模型会跟着模仿成数组
    或残缺 JSON（[6]、["杂口" \\t]），把正文丢掉；这里统一回包成
    ``{"text": …, "emotion": "normal", "action": "none"}`` 保持示例一致。
    """
    out: list[dict] = []
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        content = str(m.get("content") or "")
        if role == "assistant":
            got = None
            if content.strip()[:1] in ("{", "["):
                got = parse_json_reply(content, None)
            if got is not None and str(got.get("text") or "").strip():
                wrap = {k: got.get(k) for k in ("text", "emotion", "action")}
                if got.get("mood_hint"):
                    wrap["mood_hint"] = got["mood_hint"]
                content = json.dumps(wrap, ensure_ascii=False)
            else:
                content = json.dumps({"text": content, "emotion": "normal",
                                      "action": "none"}, ensure_ascii=False)
        out.append({"role": role, "content": content})
    return out


def bubble_chars(cfg: dict) -> int:
    """气泡最多显示多少字；默认 240（约 11 行），限制在 10–400。"""
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    try:
        n = int(chat.get("bubble_chars") or 240)
    except (TypeError, ValueError):
        n = 240
    return max(10, min(400, n))


def clamp(reply: dict, allowed: dict,
          max_text: int = MAX_TEXT) -> dict:
    """把已解析的回复裁到词表内：越界 emotion → normal，action → none。"""
    r = reply if isinstance(reply, dict) else {}
    emos = (allowed or {}).get("emotion") or []
    acts = (allowed or {}).get("action") or []
    text = r.get("text")
    text = text if isinstance(text, str) else ""
    emotion = r.get("emotion")
    action = r.get("action")
    if emotion not in emos:
        emotion = "normal"
    if action not in acts:
        action = "none"
    limit = max_text if isinstance(max_text, int) and max_text > 0 else MAX_TEXT
    out = {"text": text[:limit], "emotion": emotion, "action": action}
    hint = r.get("mood_hint")
    if hint in MOOD_KEYS:
        out["mood_hint"] = hint
    remember = r.get("remember")
    if isinstance(remember, str) and remember.strip():
        out["remember"] = remember.strip()[:200]
    return out


def _enabled_states(enabled: set[str]) -> set[str]:
    out = set()
    for name in enabled:
        if name in _EFFECT_STATES:
            out.add(_EFFECT_STATES[name])
        else:
            out.add(name)
    return out


def derive_allowed(sku: str, expr_states, action_registry, effects_cfg) -> dict:
    """从运行时真实产物反推词表。

    - emotion 只取 expr_states（`ExprBank.STATES` / `expr_state.STATES`），
      **不看 apply() 的 smile→half 别名**，并排除 blink / smile；
    - 按逐 SKU `effects.enabled` 裁剪；缺省（None）表示不裁；
    - action 只取 ActionBridge.registry 的 id，手填配置只作裁剪上限；
    - sku 只用于调用侧日志，不改变结果。
    """
    del sku  # 契约保留参数；词表不随 SKU 名变化，只随真实产物变化
    states = [str(s) for s in (expr_states or ())]
    enabled = None
    if isinstance(effects_cfg, dict):
        raw = effects_cfg.get("enabled")
        if isinstance(raw, (list, tuple)):
            enabled = {str(x) for x in raw}
    keep = _enabled_states(enabled) if enabled is not None else None

    emos = ["normal"]
    for state in states:
        # B-2 R2-B：smile 已接线（PetWindow 独立覆盖层），进词表
        if state in ("blink", "normal"):
            continue
        if keep is not None and state not in keep:
            continue
        if state not in emos:
            emos.append(state)

    reg = action_registry
    if hasattr(reg, "registry"):
        reg = reg.registry
    if isinstance(reg, dict):
        actions = [str(k) for k in reg.keys() if str(k)]
    elif isinstance(reg, (list, tuple, set)):
        actions = [str(k) for k in reg if str(k)]
    else:
        actions = []
    return {"emotion": emos, "action": actions}


def chat_enabled(cfg: dict) -> bool:
    """配置总开关；缺省 / 非法一律按关闭处理。"""
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    return chat.get("enabled") is True if isinstance(chat, dict) else False


def retry_attempts(cfg: dict, limit: int = 2) -> int:
    """``chat.retry`` → 总尝试次数；默认 0 = 只跑一次。

    上限默认 2 次重试（共 3 次尝试）。「已吐字是否重试」由调用侧判断，
    这里只给次数，不改变流式语义。
    """
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    try:
        retry = int(chat.get("retry") or 0)
    except (TypeError, ValueError):
        retry = 0
    try:
        cap = max(0, int(limit))
    except (TypeError, ValueError):
        cap = 2
    return 1 + max(0, min(retry, cap))


def load_agent_config(path=None) -> dict:
    """读用户目录的 agent.json；缺失或损坏时返回「关闭」配置，不抛异常。"""
    if path:
        p = Path(path)
    else:
        try:
            from .user_data import resolve_config
        except ImportError:
            from user_data import resolve_config
        p = resolve_config("agent.json")
    cfg = {"chat": dict(_DEFAULT_CHAT), "provider": "", "profiles": {},
           "skus": {}, "agent": {}, "voice": {}, "cloud": {},
           "multi_agent": {}, "weights": {}, "routing": {}, "mcp": {},
           "persona": {}, "web_search": {},
           "entertainment": dict(_DEFAULT_ENTERTAINMENT),
           "persona_v5": dict(_DEFAULT_PERSONA_V5),
           "memory_autowrite": dict(_DEFAULT_MEMORY),
           "relation": {}, "skills": dict(_DEFAULT_SKILLS)}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return cfg
    except (OSError, ValueError) as exc:
        print(f"[chat] 配置读取失败，按关闭处理：{exc}", file=sys.stderr)
        return cfg
    if not isinstance(data, dict):
        print("[chat] agent.json 顶层必须是对象，按关闭处理", file=sys.stderr)
        return cfg
    chat = data.get("chat")
    if isinstance(chat, dict):
        cfg["chat"].update(chat)
    for key in ("provider",):
        if isinstance(data.get(key), str):
            cfg[key] = data[key]
    for key in ("profiles", "skus", "agent", "voice", "cloud",
                "multi_agent", "weights", "routing", "mcp", "persona",
                "web_search", "entertainment", "persona_v5",
                "memory_autowrite", "relation", "skills"):
        if isinstance(data.get(key), dict):
            cfg[key] = data[key]
    mem = data.get("memory_autowrite")
    if isinstance(mem, dict):
        merged = dict(_DEFAULT_MEMORY)
        merged.update(mem)
        cfg["memory_autowrite"] = merged
    pv5 = data.get("persona_v5")
    if isinstance(pv5, dict):
        merged = dict(_DEFAULT_PERSONA_V5)
        merged.update(pv5)
        cfg["persona_v5"] = merged
    ent = data.get("entertainment")
    if isinstance(ent, dict):
        merged = dict(_DEFAULT_ENTERTAINMENT)
        merged.update(ent)
        cfg["entertainment"] = merged
    skills = data.get("skills")
    if isinstance(skills, dict):
        merged = dict(_DEFAULT_SKILLS)
        for key in _DEFAULT_SKILLS:
            if isinstance(skills.get(key), str):
                merged[key] = skills[key]
        cfg["skills"] = merged
    return cfg


def mcp_ask_enabled(cfg: dict) -> bool:
    """外部 MCP（如 Trae）能否让桌宠真正发一次对话请求。

    默认关闭：必须 ``mcp.allow_ask=true`` 且 ``chat.enabled=true``；
    外部工具触发的是真实付费请求，不能靠默认值打开。
    """
    mcp = cfg.get("mcp") if isinstance(cfg, dict) else None
    return bool(isinstance(mcp, dict) and mcp.get("allow_ask") is True
                and chat_enabled(cfg))


def write_sku_persona(sku: str, name: str, persona: str,
                      path=None) -> dict:
    """更新 ``skus[sku]`` 的名字 / 人设，其它字段原样保留。

    名字或人设为空时删掉对应字段；两者都空则移除该 SKU 条目。返回新配置。
    只改 agent.json，不碰 manifest / 素材文件。
    """
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    entry = dict(raw) if isinstance(raw, dict) else {}
    name, persona = str(name or "").strip(), str(persona or "").strip()
    if name:
        entry["name"] = name
    else:
        entry.pop("name", None)
    if persona:
        entry["persona"] = persona
    else:
        entry.pop("persona", None)
    if entry:
        skus[sku] = entry
    else:
        skus.pop(sku, None)
    save_agent_config(cfg, path)
    return cfg


def apply_chat_profile(entry: dict, path=None) -> dict:
    """只把已保存配置的接口字段写进 ``chat``。

    不碰 ``skus`` / 人设 / 其它顶层配置——换模型不会顺带清掉 SKU。
    ``entry`` 来自 ``model_profiles``：base_url / model / key_env / provider。
    """
    cfg = load_agent_config(path)
    chat = cfg.setdefault("chat", {})
    if not isinstance(chat, dict):
        chat = cfg["chat"] = {}
    chat["base_url"] = str(entry.get("base_url") or "").strip()
    chat["model"] = str(entry.get("model") or "").strip()
    chat["key_env"] = (str(entry.get("key_env") or "").strip()
                       or "DESKTOP_PET_API_KEY")
    cfg["provider"] = str(entry.get("provider") or "").strip()
    save_agent_config(cfg, path)
    return cfg


def sku_chat_override(cfg: dict, sku: str) -> dict:
    """取 ``skus[sku].chat`` 的接口覆盖；没有 / 结构不对返回空 dict。"""
    entry = (cfg.get("skus") or {}).get(str(sku or ""))
    chat = entry.get("chat") if isinstance(entry, dict) else None
    return chat if isinstance(chat, dict) else {}


def apply_sku_chat_profile(sku: str, entry: dict, path=None) -> dict:
    """把已保存配置绑到单个 SKU；只写 ``skus[sku].chat``。

    名字 / 人设 / 其它 SKU / 全局 ``chat`` 都不动。换绑只影响这一只桌宠。
    """
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    chat = {
        "base_url": str(entry.get("base_url") or "").strip(),
        "model": str(entry.get("model") or "").strip(),
        "key_env": (str(entry.get("key_env") or "").strip()
                    or "DESKTOP_PET_API_KEY"),
        "provider": str(entry.get("provider") or "").strip(),
    }
    key_file = str(entry.get("key_file") or "").strip()
    if key_file:
        chat["key_file"] = key_file
    prev = slot.get("chat") if isinstance(slot.get("chat"), dict) else {}
    # 换接口不重置这只桌宠单独设过的联网搜索开关
    if prev.get("search") is not None:
        chat["search"] = prev["search"]
    if not chat["base_url"] or not chat["model"]:
        raise ValueError("配置缺少 base_url 或 model")
    slot["chat"] = chat
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def clear_sku_chat_profile(sku: str, path=None) -> dict:
    """解除该 SKU 的接口绑定，回到全局 ``chat``；人设原样保留。"""
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    if isinstance(raw, dict) and "chat" in raw:
        slot = dict(raw)
        slot.pop("chat", None)
        if slot:
            skus[sku] = slot
        else:
            skus.pop(sku, None)
        save_agent_config(cfg, path)
    return cfg


def _pets_slot(sku_entry) -> dict:
    """取 ``skus[sku].pets`` 子表；结构不对时返回空 dict。"""
    pets = sku_entry.get("pets") if isinstance(sku_entry, dict) else None
    return pets if isinstance(pets, dict) else {}


def pet_entry(cfg: dict, sku: str, stem: str = "") -> dict:
    """取某只桌宠自己的配置（``skus[sku].pets[stem]``）；没有返回 {}。

    人设与接口绑定都按「SKU + stem」隔离，同 SKU 的其它桌宠互不影响。
    """
    entry = (cfg.get("skus") or {}).get(str(sku or ""))
    slot = _pets_slot(entry).get(str(stem or "")) if stem else None
    return slot if isinstance(slot, dict) else {}


def resolve_persona(cfg: dict, sku: str, stem: str = "") -> dict:
    """这只桌宠的人设：自己的 name / persona 优先，缺失才回落 SKU 级。

    兼容旧配置（只写过 ``skus[sku]``）；``pets`` 子表不参与 system prompt。
    """
    entry = (cfg.get("skus") or {}).get(str(sku or ""))
    base = dict(entry) if isinstance(entry, dict) else {}
    base.pop("pets", None)
    own = pet_entry(cfg, sku, stem)
    for key in ("name", "persona", "story"):
        if key in own:
            base[key] = own[key]
    return base


def write_pet_persona(sku: str, stem: str, name: str, persona: str,
                      path=None, story: str = "") -> dict:
    """只更新 ``skus[sku].pets[stem]`` 的名字 / 性格 / 故事，不动同 SKU 其它桌宠。

    名字、性格或故事为空时删掉对应字段；全空则移除该桌宠自己的条目。
    只改 agent.json，不碰 manifest / 素材文件。
    """
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    name, persona = str(name or "").strip(), str(persona or "").strip()
    story = str(story or "").strip()
    if name:
        own["name"] = name
    else:
        own.pop("name", None)
    if persona:
        own["persona"] = persona
    else:
        own.pop("persona", None)
    if story:
        own["story"] = story
    else:
        own.pop("story", None)
    if own:
        pets[stem] = own
    else:
        pets.pop(stem, None)
    if pets:
        slot["pets"] = pets
    else:
        slot.pop("pets", None)
    if slot:
        skus[sku] = slot
    else:
        skus.pop(sku, None)
    save_agent_config(cfg, path)
    return cfg


def pet_chat_override(cfg: dict, sku: str, stem: str = "") -> dict:
    """这只桌宠的接口绑定：自己的 chat 优先，缺字段回落 ``skus[sku].chat``。

    按字段合并而不是整块覆盖：单只桌宠只补了 ``search`` / ``max_tokens``
    时，接口与模型仍沿用 SKU 级绑定，不会掉回全局。
    """
    own = pet_entry(cfg, sku, stem).get("chat")
    base = sku_chat_override(cfg, sku)
    if isinstance(own, dict):
        merged = dict(base)
        merged.update(own)
        return merged
    return base


def apply_pet_chat_profile(sku: str, stem: str, entry: dict, path=None) -> dict:
    """把已保存配置绑到单只桌宠；不动同 SKU 其它桌宠与 SKU 级人设。"""
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    prev = own.get("chat") if isinstance(own.get("chat"), dict) else {}
    chat = {
        "base_url": str(entry.get("base_url") or "").strip(),
        "model": str(entry.get("model") or "").strip(),
        "key_env": (str(entry.get("key_env") or "").strip()
                    or "DESKTOP_PET_API_KEY"),
        "provider": str(entry.get("provider") or "").strip(),
    }
    key_file = str(entry.get("key_file") or "").strip()
    if key_file:
        chat["key_file"] = key_file
    # 换接口不重置这只桌宠单独设过的 token 上限 / 回复字数
    if isinstance(prev.get("max_tokens"), int) and prev["max_tokens"] > 0:
        chat["max_tokens"] = prev["max_tokens"]
    if prev.get("reply_chars") is not None:
        chat["reply_chars"] = prev["reply_chars"]
    # 联网搜索开关同理
    if prev.get("search") is not None:
        chat["search"] = prev["search"]
    if prev.get("web_search") is not None:
        chat["web_search"] = prev["web_search"]
    if prev.get("search_mode"):
        chat["search_mode"] = prev["search_mode"]
    if not chat["base_url"] or not chat["model"]:
        raise ValueError("配置缺少 base_url 或 model")
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def clamp_max_tokens(value, default: int = NORMAL_MAX_TOKENS) -> int:
    """把 token 上限夹到 [1, MAX_CUSTOM_TOKENS]；非法值回落到 default。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = int(default)
    return max(MIN_MAX_TOKENS, min(MAX_CUSTOM_TOKENS, n))


def pet_max_tokens(cfg: dict, sku: str, stem: str = "") -> int:
    """这只桌宠当前生效的 token 上限：自己设过用自己的，否则用全局。"""
    own = pet_entry(cfg, sku, stem).get("chat")
    own = own if isinstance(own, dict) else {}
    try:
        value = int(own.get("max_tokens") or 0)
    except (TypeError, ValueError):
        value = 0
    if value > 0:
        return value
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    try:
        value = int(chat.get("max_tokens") or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else NORMAL_MAX_TOKENS


def write_pet_max_tokens(sku: str, stem: str, value, path=None) -> dict:
    """只改这只桌宠的单次回复 token 上限；不动接口 / 人设 / 其它桌宠。"""
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    chat = dict(own.get("chat")) if isinstance(own.get("chat"), dict) else {}
    chat["max_tokens"] = clamp_max_tokens(value)
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def pet_reply_chars(cfg: dict, sku: str = "", stem: str = "") -> int:
    """这只桌宠的回复字数上限：自己设过用自己的，否则用全局，默认 30。"""
    own = pet_entry(cfg, sku, stem).get("chat")
    own = own if isinstance(own, dict) else {}
    if own.get("reply_chars") is not None:
        return clamp_reply_chars(own.get("reply_chars"))
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    return clamp_reply_chars(chat.get("reply_chars"))


def write_pet_reply_chars(sku: str, stem: str, value, path=None) -> dict:
    """只改这只桌宠的回复字数上限；不动接口 / 人设 / 其它桌宠。"""
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    chat = dict(own.get("chat")) if isinstance(own.get("chat"), dict) else {}
    chat["reply_chars"] = clamp_reply_chars(value)
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def write_pet_search(sku: str, stem: str, value, path=None) -> dict:
    """只改这只桌宠的服务端联网搜索开关。

    ``False`` 写成显式关闭（而不是删字段），这样全局 ``chat.search=true``
    时也能把单只桌宠单独关掉。
    """
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    if isinstance(value, dict):
        field = str(value.get("field") or "").strip()
        if not field:
            raise ValueError("search.field 不能为空")
        value = {"field": field, "value": value.get("value", True)}
    else:
        value = bool(value)
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    chat = dict(own.get("chat")) if isinstance(own.get("chat"), dict) else {}
    chat["search"] = value
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def write_pet_web_search(sku: str, stem: str, value, path=None) -> dict:
    """只改这只桌宠的本地联网检索开关（应用侧先搜再喂）。

    与 ``write_pet_search``（服务端字段）是两个独立开关；``False`` 写成显式
    关闭（没写过时默认开），``True`` 写成显式开启。
    """
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    chat = dict(own.get("chat")) if isinstance(own.get("chat"), dict) else {}
    chat["web_search"] = bool(value)
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def write_pet_search_mode(sku: str, stem: str, mode: str, path=None) -> dict:
    """只改这只桌宠的联网模式：``inject``（先搜再喂）或 ``tool``（自主调用）。"""
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    value = "tool" if str(mode or "").strip().lower() == "tool" else "inject"
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    slot = dict(raw) if isinstance(raw, dict) else {}
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    chat = dict(own.get("chat")) if isinstance(own.get("chat"), dict) else {}
    chat["search_mode"] = value
    own["chat"] = chat
    pets[stem] = own
    slot["pets"] = pets
    skus[sku] = slot
    save_agent_config(cfg, path)
    return cfg


def clear_pet_chat_profile(sku: str, stem: str, path=None) -> dict:
    """解除这只桌宠的接口绑定，回到全局 ``chat``；人设与别人保持不动。

    旧配置里若还留着 SKU 级 ``chat``，一并清掉——菜单这一项的语义是
    「跟随全局」，否则点完仍会被 SKU 级旧绑定接住。
    """
    sku, stem = str(sku or ""), str(stem or "")
    if not sku or not stem:
        raise ValueError("缺少 sku 或 stem")
    cfg = load_agent_config(path)
    skus = cfg.setdefault("skus", {})
    raw = skus.get(sku)
    if not isinstance(raw, dict):
        return cfg
    slot = dict(raw)
    pets = dict(_pets_slot(slot))
    own = pets.get(stem)
    own = dict(own) if isinstance(own, dict) else {}
    own.pop("chat", None)
    if own:
        pets[stem] = own
    else:
        pets.pop(stem, None)
    if pets:
        slot["pets"] = pets
    else:
        slot.pop("pets", None)
    slot.pop("chat", None)
    if slot:
        skus[sku] = slot
    else:
        skus.pop(sku, None)
    save_agent_config(cfg, path)
    return cfg


def save_agent_config(cfg: dict, path=None) -> Path:
    """原子写回 agent.json；保留现有未知字段，权限 0600。

    只应在用户显式切换开关时调用；不写密钥，只写 key_env 等配置。
    """
    if path:
        p = Path(path)
    else:
        try:
            from .user_data import config_root
        except ImportError:
            from user_data import config_root
        p = config_root() / "agent.json"
    current = {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            current = raw
    except (OSError, ValueError):
        current = {}
    for key, value in (cfg or {}).items():
        current[key] = value
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, p)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p
