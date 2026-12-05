#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 SKU 的只读人设卡：用户自备 JSON → 封闭白名单校验 → 拼进 system prompt。

落点 ``~/.config/desktop_pet/persona/<sku>.json``；只读，不提供写入接口，
不联网、不落盘，不改 manifest / schema，也不影响 allowed 词表与动作层。
缺文件 / 坏 JSON / 白名单外的字段 / 路径越界 → 回默认口吻，不抛异常。
本模块零 Qt、零第三方依赖。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SPEC = "desktop_pet_persona"
SPEC_VERSION = "1.0"
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# 只写行为，不写「毒舌 / 神秘」这类形容词标签
VOICE_PRESETS = {
    "sharp": "结论先给，句子短，不作解释",
    "warm": "先接住对方一句，再给结论",
    "calm": "只陈述事实与结论，语气平",
    "playful": "结论先给，可以带一句轻松的题外话",
    "plain": "平实口语，不用修辞",
}
EMOJI_MODES = {
    "none": "不使用 emoji",
    "sparse": "最多一个 emoji",
    "free": "",
}

MAX_NAME = 40
MAX_CONTRADICTION = 120
MAX_ANSWER_SHAPE = 200
MAX_NEVER_SAYS = 6
MAX_NEVER_CHARS = 40
MAX_EXAMPLES = 3
MAX_EXAMPLE_USER = 40
MAX_EXAMPLE_REPLY = 80
MAX_SENTENCE_CHARS = (10, 400)
MAX_TASK_BLOCK = 420
MAX_LAYERS = 3
MIN_LAYERS = 2
MAX_LAYER_TRIGGER = 60
MAX_LAYER_EXPRESSION = 120
MAX_LAYER_BREAK = 60
MAX_OWNER_IDENTITY = 600
# 被击穿条件只写「形态触发」；出现身世 / 事件词就整张卡作废，防止给模型递钩子
BREAK_BANNED = ("创伤", "身世", "童年", "小时候", "遭遇", "过去",
                "家庭", "亲人", "父母", "死亡", "去世", "遗弃")

# 运行时兜底规则：卡片没写 answer_shape 时才用；只留正向陈述
RUNTIME_RULES = ("第一句只给结论值；不自述推理、不说明信息来源、"
                 "不主动展开过去；被问到不确定的事就说不知道。")

# 封闭白名单：多一个键就整张卡回默认口吻
FIELD_KEYS = {
    "spec", "spec_version", "sku", "stem", "name", "contradiction", "layers",
    "answer_shape", "never_says", "interaction_examples", "style_metrics",
    "voice_preset", "owner_identity",
}
METRIC_KEYS = {"max_sentence_chars", "emoji"}

# 任务框架字样：不得出现在角色可见文本里，否则模型会「向题面致意」
META_FRAMES = (
    "题面", "系统标注", "系统给出", "系统给", "按要求", "以它为准",
    "以该信息为准", "直接采用", "不自行推算", "信息为准",
)
_CLAUSE_SPLIT = re.compile(r"(?<=[，,；;。！？!?\n—])")

WARN_DEDUP: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "persona"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def valid_stem(stem) -> bool:
    """空 stem 表示沿用 SKU 级旧卡；非空时与 SKU 同一套字符集。"""
    return stem in (None, "") or (isinstance(stem, str)
                                  and bool(SKU_RE.fullmatch(stem)))


def persona_path(sku, path=None, stem="") -> Path | None:
    """sku / stem 不合法时返回 None；路径支持测试注入。

    形象级文件名为 ``<sku>__<stem>.json``；没有 stem 时保持 v0.4.0 的
    ``<sku>.json``。文件名永远只由校验过的标识符决定。
    """
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    if path:
        return Path(path)
    name = f"{sku}__{stem}.json" if stem else f"{sku}.json"
    return default_root() / name


def _warn(sku: str, msg: str) -> None:
    """同一 sku 只提醒一次，避免每轮对话刷屏。"""
    if sku in WARN_DEDUP:
        return
    WARN_DEDUP.add(sku)
    print(f"[persona] {msg}", file=sys.stderr)


def _has_meta(text: str) -> bool:
    return any(word in text for word in META_FRAMES)


def _text(raw: dict, key: str, limit: int) -> str:
    value = raw.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(key)
    return value.strip()[:limit]


def _never_says(raw: dict) -> list[str]:
    value = raw.get("never_says")
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("never_says")
    out = []
    for item in value[:MAX_NEVER_SAYS]:
        if not isinstance(item, str):
            raise ValueError("never_says")
        text = item.strip()
        if text:
            out.append(text[:MAX_NEVER_CHARS])
    return out


def _examples(raw: dict) -> list[dict]:
    value = raw.get("interaction_examples")
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("interaction_examples")
    out = []
    for item in value[:MAX_EXAMPLES]:
        if not isinstance(item, dict) or set(item) - {"user", "reply"}:
            raise ValueError("interaction_examples")
        user, reply = item.get("user"), item.get("reply")
        if not isinstance(user, str) or not isinstance(reply, str):
            raise ValueError("interaction_examples")
        user = user.strip()[:MAX_EXAMPLE_USER]
        reply = reply.strip()[:MAX_EXAMPLE_REPLY]
        if user and reply:
            out.append({"user": user, "reply": reply})
    return out


def _layers(raw: dict) -> list[dict]:
    """性格形式层的 2–3 层；每层恰好触发 / 表达 / 击穿三格。

    击穿条件只写形态（连续追问 / 被替着作答），出现身世、事件词就作废，
    避免把「被问及某段过去」写成故事钩子。
    """
    value = raw.get("layers")
    if value is None:
        return []
    if not isinstance(value, list) or not MIN_LAYERS <= len(value) <= MAX_LAYERS:
        raise ValueError("layers")
    out = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {
                "trigger", "expression", "break_condition"}:
            raise ValueError("layers")
        fields = []
        for key, limit in (("trigger", MAX_LAYER_TRIGGER),
                           ("expression", MAX_LAYER_EXPRESSION),
                           ("break_condition", MAX_LAYER_BREAK)):
            text = item.get(key)
            if not isinstance(text, str):
                raise ValueError("layers")
            text = text.strip()
            if not text:
                raise ValueError("layers")
            fields.append(text[:limit])
        trigger, expression, broken = fields
        if any(word in broken for word in BREAK_BANNED):
            raise ValueError("break_condition")
        if any(_has_meta(text) for text in fields):
            raise ValueError("layers")
        out.append({"trigger": trigger, "expression": expression,
                    "break_condition": broken})
    return out


def _metrics(raw: dict) -> dict:
    value = raw.get("style_metrics")
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - METRIC_KEYS:
        raise ValueError("style_metrics")
    kept = {}
    sentences = value.get("max_sentence_chars")
    if sentences is not None:
        low, high = MAX_SENTENCE_CHARS
        if isinstance(sentences, bool) or not isinstance(sentences, int) \
                or not low <= sentences <= high:
            raise ValueError("max_sentence_chars")
        kept["max_sentence_chars"] = sentences
    emoji = value.get("emoji")
    if emoji is not None:
        if emoji not in EMOJI_MODES:
            raise ValueError("emoji")
        kept["emoji"] = emoji
    return kept


def normalize_persona(raw, sku, stem="") -> dict | None:
    """封闭白名单校验；任一字段不认识 / 类型不对 / 含任务框架字样 → None。"""
    if not isinstance(raw, dict):
        return None
    if set(raw) - FIELD_KEYS:                  # 未知字段：整张卡作废
        return None
    if raw.get("spec") != SPEC:
        return None
    version = raw.get("spec_version")
    if not isinstance(version, str) or version.split(".")[0] != "1":
        return None
    if not valid_sku(sku) or str(raw.get("sku") or "") != str(sku):
        return None
    if not valid_stem(stem):
        return None
    if "stem" in raw and str(raw.get("stem") or "") != str(stem or ""):
        return None
    try:
        name = _text(raw, "name", MAX_NAME)
        contradiction = _text(raw, "contradiction", MAX_CONTRADICTION)
        answer_shape = _text(raw, "answer_shape", MAX_ANSWER_SHAPE)
        never = _never_says(raw)
        examples = _examples(raw)
        metrics = _metrics(raw)
        layers = _layers(raw)
        owner_identity = _text(raw, "owner_identity", MAX_OWNER_IDENTITY)
        voice = raw.get("voice_preset")
        if voice is not None and voice not in VOICE_PRESETS:
            raise ValueError("voice_preset")
    except ValueError:
        return None

    visible = [name, contradiction, answer_shape]
    visible.extend(item["user"] for item in examples)
    visible.extend(item["reply"] for item in examples)
    if voice:
        visible.append(VOICE_PRESETS[voice])
    if any(_has_meta(text) for text in visible):   # 元信息隔离
        return None

    card: dict = {"spec": SPEC, "spec_version": SPEC_VERSION, "sku": str(sku)}
    if stem:
        card["stem"] = str(stem)
    if name:
        card["name"] = name
    if contradiction:
        card["contradiction"] = contradiction
    if answer_shape:
        card["answer_shape"] = answer_shape
    if layers:
        card["layers"] = layers
    if never:
        card["never_says"] = never
    if examples:
        card["interaction_examples"] = examples
    if metrics:
        card["style_metrics"] = metrics
    if voice:
        card["voice_preset"] = voice
    if owner_identity:
        card["owner_identity"] = owner_identity
    return card


def _load_file(p: Path, sku, stem="", warn: bool = True):
    """读一个卡文件；不存在返回 None，存在但损坏 / 不合规也返回 None。"""
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        if warn:
            _warn(str(sku), f"人设卡读取失败，已按默认口吻：{p.name}")
        return None
    card = normalize_persona(raw, sku, stem)
    if card is None and warn:
        _warn(str(sku), f"人设卡格式不合规，已按默认口吻：{p.name}")
    return card


def load_persona(sku, path=None, stem="") -> dict | None:
    """读人设卡；文件缺失 / 损坏 / 不合规一律返回 None（回默认口吻）。

    有 stem 时先读 ``<sku>__<stem>.json``；该文件不存在才回落到
    ``<sku>.json``（旧卡只作人设兜底）。形象级文件存在但不合规时**不**
    回落，避免坏卡被旧卡悄悄顶替。
    """
    if not valid_sku(sku) or not valid_stem(stem):
        return None
    if path:
        p = persona_path(sku, path, stem)
        return _load_file(p, sku, stem) if p else None
    target = persona_path(sku, None, stem)
    if target is None:
        return None
    card = _load_file(target, sku, stem)
    if card is not None or not stem or target.exists():
        return card
    return _load_file(default_root() / f"{sku}.json", sku)


def persona_enabled(cfg) -> bool:
    """独立开关 persona.enabled，默认关；与 chat.enabled 互不影响。"""
    block = cfg.get("persona") if isinstance(cfg, dict) else None
    return isinstance(block, dict) and block.get("enabled") is True


def persona_v5_enabled(cfg) -> bool:
    """v0.5.0 性格形式层开关，默认关；关时 layers 完全不进 prompt。"""
    block = cfg.get("persona_v5") if isinstance(cfg, dict) else None
    return isinstance(block, dict) and block.get("enabled") is True


def persona_block(sku, cfg=None, path=None, mode="chat", stem="") -> str:
    """开关打开且卡片可用时返回每轮请求里的短 persona 段；否则空串。

    只输出几行（``[persona]`` + 回答形态 + 口吻 + U/A 范例 + 风格限制），
    不展开、不解释、不带 lore。``mode="task"``（开会 / 事实问答）把范例
    收到 2 条，整段更短。``never_says`` 只给输出守卫用，**绝不拼进 prompt**。
    ``persona_v5.enabled`` 打开且卡片有 ``layers`` 时，再追加形态层；
    默认关时输出与 v0.4.0 完全一致。
    """
    if not persona_enabled(cfg):
        return ""
    card = load_persona(sku, path, stem)
    if not card:
        return ""
    task = str(mode or "").strip().lower() == "task"
    lines = ["[persona]", card.get("answer_shape") or RUNTIME_RULES]
    voice = card.get("contradiction") or VOICE_PRESETS.get(
        card.get("voice_preset"), "")
    if voice:
        lines.append(f"口吻：{voice}")
    examples = card.get("interaction_examples") or []
    if task:
        examples = examples[:2]
    lines.extend(f"U: {item['user']}  A: {item['reply']}" for item in examples)
    metrics = card.get("style_metrics") or {}
    limits = []
    if metrics.get("max_sentence_chars"):
        limits.append(f"单句不超过 {metrics['max_sentence_chars']} 字")
    emoji_text = EMOJI_MODES.get(metrics.get("emoji"), "")
    if emoji_text:
        limits.append(emoji_text)
    if limits:
        lines.append("；".join(limits))
    layers = card.get("layers") if persona_v5_enabled(cfg) else None
    if layers:
        lines.append("层次：")
        for item in layers:
            lines.append(
                f"- 当{item['trigger']}：{item['expression']}"
                f"（{item['break_condition']}时收回）")
    overlay = _skill_overlay(cfg)
    if overlay:
        lines.append(overlay)
    block = "\n".join(lines)
    if task and len(block) > MAX_TASK_BLOCK:
        block = block[:MAX_TASK_BLOCK].rstrip() + "…"
    return block


def owner_block(sku, path=None, stem="") -> str:
    """主人自述的身份与共同故事；没有就返回空串。

    不受 ``persona.enabled`` 影响：只要写过这段，单聊每轮都会带上，
    让桌宠始终知道「你是谁」。语气是说明而不是可复述台词。
    """
    card = load_persona(sku, path, stem)
    text = str((card or {}).get("owner_identity") or "").strip()
    if not text:
        return ""
    return ("[owner] 主人自述的身份与你们之间的故事（按此理解关系，"
            "自然遵守，不要逐字复述）：\n" + text)


def _skill_overlay(cfg) -> str:
    """已选人设 skill 的短指令；未选 / 缺失时返回空串。"""
    try:
        from .skills import persona_overlay
    except ImportError:
        try:
            from skills import persona_overlay
        except ImportError:
            return ""
    try:
        return persona_overlay(cfg)
    except Exception:
        return ""


def guard_reply(text, sku, cfg=None, path=None, stem="") -> str:
    """输出后守卫：删掉含禁语或任务框架字样的分句。

    只在本开关打开且卡片可用时生效；命中后剩空串就返回空串，
    由调用方按「回答为空」处理。禁语表只在这里用，不拼进 prompt。
    """
    if not isinstance(text, str):
        return ""
    if not text or not persona_enabled(cfg):
        return text
    card = load_persona(sku, path, stem)
    if not card:
        return text
    banned = tuple(card.get("never_says") or ()) + META_FRAMES
    kept = []
    for clause in _CLAUSE_SPLIT.split(text):
        core = clause.strip()
        if core and any(word in core for word in banned):
            continue
        kept.append(clause)
    return "".join(kept).strip()
