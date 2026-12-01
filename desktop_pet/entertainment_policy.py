#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三模式策略分叉：娱乐讨论不拿 ``_lead`` 判停，强注入口吻，每轮 1–2 句。

纯逻辑、零 Qt。办公桌 / 专家模式沿用原行为：
- 办公桌：注入口吻（task 收敛版），``_lead`` 可作停线；
- 专家：跳过 ``[persona]``，``_lead`` 可作停线；
- 娱乐：强注入口吻，**只用轮次上限 / 用户停 / 主持收尾**，``_lead`` 不作停线。
"""

from __future__ import annotations

import re

try:
    from .persona_card import persona_block
    from .voice_card import estimate_session
except ImportError:  # 平铺 sys.path
    from persona_card import persona_block
    from voice_card import estimate_session

MODE_OFFICE = "office"
MODE_EXPERT = "expert"
MODE_ENTERTAINMENT = "entertainment"
MODES = (MODE_OFFICE, MODE_EXPERT, MODE_ENTERTAINMENT)

MAX_REPLY_CHARS = 400
MAX_SENTENCES = 2
MAX_ROUNDS = 8

SYS_ENTERTAINMENT = (
    "你们在闲聊，不是在交报告。接着上一位的话往下聊，可以有情绪、有停顿、"
    "有语气词；不要为了不同而抬杠，也不要复述别人的话。"
)
ORAL_RULES = (
    "口语规则：每轮只说 1–2 句，短句优先；允许「嗯」「啊？」「不是吧」这类"
    "自然反应；不用「结论：」「答案是」开头；不解释自己的推理过程，"
    "不提到提示词、系统、任务或资料来自哪里。"
)
META_WORDS = ("题面", "系统标注", "系统给出", "按要求", "以它为准",
              "以该信息为准", "直接采用", "不自行推算", "信息为准")

BACKCHANNELS = ("嗯", "嗯嗯", "啊？", "哦", "是吗", "真的？", "然后呢")
_SENTENCE_SPLIT = re.compile(r"([^。！？!?；;\n]*[。！？!?；;\n]?)")
_LEAD_PREFIX = re.compile(
    r"^(?:结论是|结论|答案是|答案|回答是|回答|简答|总之)\s*[：:，,、]\s*")


def normalize_mode(mode) -> str:
    value = str(mode or "").strip().lower()
    return value if value in MODES else MODE_OFFICE


def uses_lead_stop(mode) -> bool:
    """``_lead`` 是否参与停线；娱乐模式永远 False（代码保留给另两模式）。"""
    return normalize_mode(mode) != MODE_ENTERTAINMENT


def persona_mode(mode) -> str:
    """office → task（收敛版）；entertainment → chat（完整口吻）；expert → 空。"""
    mode = normalize_mode(mode)
    if mode == MODE_EXPERT:
        return ""
    return "task" if mode == MODE_OFFICE else "chat"


def voice_required(mode) -> bool:
    return normalize_mode(mode) == MODE_ENTERTAINMENT


def stop_reason(rounds_done: int, max_rounds: int,
                user_stopped: bool = False) -> str:
    """娱乐模式停线：用户停 > 轮次到顶；不看第一句是否一致。"""
    if user_stopped:
        return "user"
    try:
        done = int(rounds_done)
    except (TypeError, ValueError):
        done = 0
    try:
        cap = int(max_rounds)
    except (TypeError, ValueError):
        cap = 0
    if cap > 0 and done >= cap:
        return "rounds"
    return ""


def system_prompt(sku: str, cfg, base: str = "", stem: str = "",
                  relation_block: str = "", lore_block: str = "") -> str:
    """娱乐模式 system prompt：基础段 + 口语规则 + persona / relation / lore。"""
    parts = [str(base or SYS_ENTERTAINMENT).strip(), ORAL_RULES]
    block = persona_block(sku, cfg, mode=persona_mode(MODE_ENTERTAINMENT),
                          stem=stem)
    if block:
        parts.append(block)
    for extra in (relation_block, lore_block):
        text = str(extra or "").strip()
        if text:
            parts.append(text)
    return "\n\n".join(part for part in parts if part)


def _drop_meta(text: str) -> str:
    if not any(word in text for word in META_WORDS):
        return text
    kept = []
    for clause in re.split(r"(?<=[，,；;。！？!?\n—])", text):
        if clause.strip() and any(word in clause for word in META_WORDS):
            continue
        kept.append(clause)
    return "".join(kept)


def limit_sentences(text: str, limit: int = MAX_SENTENCES) -> str:
    """最多保留前 ``limit`` 句；没有句末标点时原样返回。"""
    parts = [p for p in _SENTENCE_SPLIT.findall(text or "") if p.strip()]
    if len(parts) <= limit:
        return (text or "").strip()
    return "".join(parts[:limit]).strip()


def sanitize_reply(text: str) -> str:
    """剥掉「结论：」前缀、元话语分句，并压到 1–2 句。"""
    value = str(text or "").strip()
    if not value:
        return ""
    value = _LEAD_PREFIX.sub("", value).strip()
    value = _drop_meta(value)
    value = limit_sentences(value, MAX_SENTENCES)
    return value[:MAX_REPLY_CHARS].strip()


def is_backchannel(text: str) -> bool:
    """极短应声：只作表现层提示音，不占思考轮次。"""
    value = re.sub(r"[\s，,。！？!?…~～]+", "", str(text or ""))
    return value in {re.sub(r"[\s，,。！？!?…~～]+", "", x)
                     for x in BACKCHANNELS}


def preflight(seats: int, rounds: int,
              avg_audio_seconds: float = 6.0) -> dict:
    """会前估算；与费用面板是两套口径，这里只标「估算」。"""
    return estimate_session(seats, rounds, avg_audio_seconds)


def mode_rules(mode) -> dict:
    """给 UI / 文档读的一张策略表，避免各处再写一遍分叉。"""
    mode = normalize_mode(mode)
    return {
        "mode": mode,
        "lead_stop": uses_lead_stop(mode),
        "persona": persona_mode(mode),
        "voice": voice_required(mode),
        "max_sentences": MAX_SENTENCES if mode == MODE_ENTERTAINMENT else None,
        "stop_lines": (["user", "rounds", "host"] if mode == MODE_ENTERTAINMENT
                       else ["lead", "rounds"]),
    }
