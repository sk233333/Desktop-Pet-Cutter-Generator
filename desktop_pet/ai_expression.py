"""AI 受约束选择表情（AUTH-05）。

AI 只能在封闭的 5 个覆盖层键里选一个，越界一律回 ``normal``；
不生成新状态名、不画新图、不写盘。``chat`` 调用由调用方注入，本模块零网络。

纯标准库；不 import PyQt6 / numpy / cv2，也不改 expr_state 的 STATES。
"""

from __future__ import annotations

import json

import expr_alias

try:                                          # 与契约同源，同时保留本地兜底
    from ai_motion_contract import EXPRESSION_STATES as _CONTRACT_KEYS
except ImportError:                           # 单独导入本模块时仍可用
    _CONTRACT_KEYS = None

OVERLAY_KEYS = (tuple(_CONTRACT_KEYS) if _CONTRACT_KEYS
                else ("joy", "sleepy", "angry", "sad", "shy"))

MAX_RAW_LEN = 2000
MAX_REASON_LEN = 80
FALLBACK = {"expression": "normal", "reason": "fallback"}

# 覆盖层缺图时降级到的基态：至少让 AI 选的表情看得见，而不是 no-op。
# joy/shy 需要微笑覆盖层；没有就退到半眼（眼睑微垂比完全不动更有表情）。
OVERLAY_FALLBACK = {
    "joy": "smile",
    "shy": "smile",
    "sleepy": "half",
    "sad": "half",
    "angry": "surprise",
}


def fallback_state(key, has_smile=True) -> str | None:
    """覆盖层键缺图时该显示哪个基态；不是覆盖层键返回 None。"""
    state = OVERLAY_FALLBACK.get(key)
    if state == "smile" and not has_smile:
        return "half"
    return state


def _fallback() -> dict:
    return dict(FALLBACK)


def build_prompt(persona, context, allowed) -> str:
    """拼严格 JSON 指令：只允许输出 {"expression":"...","reason":"..."}。

    allowed 为空时只提示 normal（即「没有可用表情」）。
    """
    p = persona if isinstance(persona, dict) else {}
    name = str(p.get("name") or "桌宠")
    persona_text = str(p.get("persona") or "")

    seen: set[str] = set()
    keys: list[str] = []
    for key in (allowed or ()):
        if isinstance(key, str) and key not in seen:
            seen.add(key)
            keys.append(key)
    expr_line = "、".join(keys) if keys else "（无可用表情，只能填 normal）"

    ctx = context if isinstance(context, dict) else {}
    try:
        ctx_text = json.dumps(ctx, ensure_ascii=False, sort_keys=True)[:500]
    except (TypeError, ValueError):
        ctx_text = "{}"

    return (
        f"你是{name}。{persona_text}\n"
        f"当前情境：{ctx_text}\n"
        "根据情境选一个最合适的表情。只输出一个严格 JSON 对象（json），"
        "不要 markdown、不要解释、不要跳出角色：\n"
        '{"expression":"...","reason":"..."}\n'
        f"expression 只能从以下值里选：{expr_line}\n"
        "没有合适的就填 normal。不要发明新的状态名，"
        "不要输出表情以外的字段。\n"
        f"reason 用一句简短中文说明，不超过 {MAX_REASON_LEN} 字。\n"
    )


def _loads_choice(s: str):
    """容忍 Markdown 围栏和前后说明文字，只取第一个 JSON 对象。"""
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        pass
    if "```" in s:
        parts = s.split("```")
        if len(parts) >= 3:
            block = parts[1]
            if block.lstrip().lower().startswith("json"):
                block = block.lstrip()[4:]
            try:
                return json.loads(block.strip())
            except (TypeError, ValueError):
                pass
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j:
        try:
            return json.loads(s[i:j + 1])
        except (TypeError, ValueError):
            return None
    return None


def parse_choice(raw, allowed) -> dict | None:
    """解析 AI 输出；允许围栏/夹带说明，越界 / 坏 JSON / 超长 / 非对象一律 None。"""
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s or len(s) > MAX_RAW_LEN:
        return None
    obj = _loads_choice(s)
    if not isinstance(obj, dict):
        return None

    choices = allowed or ()
    if isinstance(choices, str):
        return None
    expr = obj.get("expression")
    if not isinstance(expr, str) or expr not in choices:
        return None

    reason = obj.get("reason")
    if not isinstance(reason, str):
        reason = ""
    return {"expression": expr, "reason": reason.strip()[:MAX_REASON_LEN]}


def choose_expression(chat, persona, context, *,
                      allowed=OVERLAY_KEYS, alias=True) -> dict:
    """注入 chat 选表情；任何异常 / 空 / 非法输出都回 normal，不抛异常。"""
    base = [k for k in (allowed or ()) if k in OVERLAY_KEYS]
    if alias:
        extra = [a for a in expr_alias.known_aliases()
                 if expr_alias.normalize(a) in base]
        prompt_keys = base + extra
    else:
        prompt_keys = base

    prompt = build_prompt(persona, context, prompt_keys)
    try:
        raw = chat(prompt)
    except Exception:                         # noqa: BLE001 —— 调用方注入，失败即回退
        return _fallback()

    if isinstance(raw, dict):
        raw = raw.get("text")

    choice = parse_choice(raw, prompt_keys)
    if choice is None:
        return _fallback()

    expr = choice["expression"]
    if alias:
        expr = expr_alias.normalize(expr) or expr
    if expr not in base:
        return _fallback()
    return {"expression": expr, "reason": choice["reason"]}


def apply_to_arbiter(arbiter, choice, *, source="ai_expr", hold_ms=1200) -> dict:
    """把合法 choice 交给仲裁器；非法值回 normal，arbiter 为 None 不崩。"""
    expr = "normal"
    if isinstance(choice, dict):
        cand = choice.get("expression")
        if isinstance(cand, str) and cand in OVERLAY_KEYS:
            expr = cand

    if arbiter is None:
        return {"applied": False, "expression": expr}
    try:
        applied = bool(arbiter.request(source, "expr", expr, hold_ms))
    except Exception:                         # noqa: BLE001 —— 仲裁器失败视为未应用
        applied = False
    return {"applied": applied, "expression": expr}
