#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 v0.5.0 的 relation / lore 段拼给单聊与娱乐讨论共用。

固定顺序由 ``chat_contract.build_system_prompt`` 决定：
``[persona] → [relation] → [tone] → [lore] → 当前输入``。
三个开关全关时两个函数都返回空串，调用侧生成的 prompt 与 v0.4.0 一致。
本模块零 Qt、零网络，只读配置与本机 JSON。
"""

from __future__ import annotations

try:
    from .persona_card import persona_v5_enabled
    from .persona_lore import known_segments, load_lore, lore_block
    from .relation_store import (both_zero, ensure_relations, hearts_of,
                                 impression_of, load_relations,
                                 relation_enabled, relation_line, target_key,
                                 tone_block)
    from .user_data import pet_label
except ImportError:  # 平铺 sys.path
    from persona_card import persona_v5_enabled
    from persona_lore import known_segments, load_lore, lore_block
    from relation_store import (both_zero, ensure_relations, hearts_of,
                                impression_of, load_relations,
                                relation_enabled, relation_line, target_key,
                                tone_block)
    from user_data import pet_label


def _skill_suppress_lore(cfg) -> bool:
    """已选人设 skill 要求“削弱情节”时，整段 lore 不注入。"""
    try:
        from .skills import suppress_lore
    except ImportError:
        try:
            from skills import suppress_lore
        except ImportError:
            return False
    try:
        return suppress_lore(cfg)
    except Exception:
        return False


def relation_section(cfg, sku, stem="", target="owner", peers=(),
                     root=None) -> str:
    """``[relation]`` 纯值（可选 ``[tone]`` 行为档）；开关关时为空串。"""
    if not relation_enabled(cfg):
        return ""
    data = ensure_relations(sku, stem, peers, root)
    label = ""
    if str(target) != "owner" and "::" in str(target):
        peer_sku, peer_stem = str(target).split("::", 1)
        label = pet_label(peer_sku, peer_stem)
    line = relation_line(data, target, label=label)
    if not line:
        return ""
    if persona_v5_enabled(cfg):
        tone = tone_block(hearts_of(data, target))
        if tone:
            line = f"{line}\n{tone}"
    impression = impression_of(data, target)
    if impression and str(target) != "owner":
        shown = label or str(target)
        line = f"{line}\n[impression] 对{shown}的现有印象：{impression}"
    return line


def lore_section(cfg, sku, stem="", text="", target="owner", root=None,
                 relation_root=None) -> str:
    """``[lore]`` 命中段；未命中整段不存在。"""
    if not persona_v5_enabled(cfg):
        return ""
    if _skill_suppress_lore(cfg):
        return ""
    entries = load_lore(sku, stem, root)
    if not entries:
        return ""
    if relation_enabled(cfg):
        data = load_relations(sku, stem, relation_root)
        hearts = hearts_of(data, target)
        familiarity = (data.get("familiarity") or {}).get(str(target))
        familiarity = familiarity if isinstance(familiarity, int) else 0
    else:
        hearts, familiarity = 2, 0
    return lore_block(entries, text, hearts, familiarity)


def context_blocks(cfg, sku, stem="", text="", target="owner",
                   peers=(), relation_root=None,
                   lore_root=None) -> tuple[str, str]:
    """返回 ``(relation_block, lore_block)``；用于单聊 system prompt。

    relation 与 lore 默认各自落盘目录不同，测试可分别注入临时根，
    避免两个 ``<sku>__<stem>.json`` 同名文件互相覆盖。
    """
    return (relation_section(cfg, sku, stem, target, peers, relation_root),
            lore_section(cfg, sku, stem, text, target, lore_root,
                         relation_root))


def mutual_exposure_block(cfg, speaker, target, relation_root=None,
                          lore_root=None) -> str:
    """双向 0 时的揭短提示段：只用已解锁的 sayable，不扩散到 owner。"""
    if not relation_enabled(cfg):
        return ""
    sp_sku, sp_stem = speaker
    tg_sku, tg_stem = target
    left = load_relations(sp_sku, sp_stem, relation_root)
    right = load_relations(tg_sku, tg_stem, relation_root)
    if not both_zero(left, right, target_key(tg_sku, tg_stem),
                     target_key(sp_sku, sp_stem)):
        return ""
    entries = load_lore(tg_sku, tg_stem, lore_root)
    known = known_segments(entries, left.get("known_lore") or [])
    lines = ["[互揭短] 你们互相都看不顺眼：只能用短句互怼，不主动示好。"]
    for item in known[:3]:
        if item.get("sayable"):
            lines.append(f"- 可以提这句已知旧账：{item['sayable']}")
    if len(lines) == 1:
        lines.append("- 没有已知旧账就只短句怼，不翻新料。")
    lines.append("不要编新身世，不要展开没解锁的过去，不要扯到主人。")
    return "\n".join(lines)
