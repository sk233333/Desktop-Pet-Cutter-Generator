"""AUTH-05：AI 只在封闭覆盖层键里选表情，越界 / 异常一律回 normal。

chat 与 arbiter 都是注入的假实现：不联网、不起 Qt、不写盘。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import ai_expression as ae                                  # noqa: E402
import ai_motion_contract as amc                            # noqa: E402

PERSONA = {"name": "团子", "persona": "一只安静的桌宠"}


class FakeChat:
    """记录 prompt，按预设返回 / 抛错。"""

    def __init__(self, reply=None, raise_exc=None):
        self.reply = reply
        self.raise_exc = raise_exc
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.reply


class FakeArbiter:
    """记录 request 调用，返回预设值。"""

    def __init__(self, accepted=True, raise_exc=None):
        self.accepted = accepted
        self.raise_exc = raise_exc
        self.calls = []

    def request(self, source, channel, value, hold_ms=None):
        self.calls.append((source, channel, value, hold_ms))
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.accepted


# ---------------------------------------------------------------- 常量
def test_overlay_keys_closed_and_match_contract():
    assert ae.OVERLAY_KEYS == ("joy", "sleepy", "angry", "sad", "shy")
    assert ae.OVERLAY_KEYS == tuple(amc.EXPRESSION_STATES)


# ---------------------------------------------------------------- prompt
def test_prompt_only_contains_allowed_keys():
    prompt = ae.build_prompt(PERSONA, {"mood": "calm"}, ("joy", "sad"))
    assert "joy" in prompt and "sad" in prompt
    for other in ("sleepy", "angry", "shy"):
        assert other not in prompt
    for alias in ("happy", "tired", "mad", "blue", "bashful"):
        assert alias not in prompt


def test_prompt_asks_for_strict_json_shape():
    prompt = ae.build_prompt(PERSONA, {}, ("joy",))
    assert '{"expression":"...","reason":"..."}' in prompt
    assert "json" in prompt
    assert "不要发明新的状态名" in prompt


def test_prompt_with_empty_allowed_only_normal():
    prompt = ae.build_prompt(PERSONA, {}, ())
    assert "normal" in prompt
    for key in ae.OVERLAY_KEYS:
        assert key not in prompt


# ---------------------------------------------------------------- parse
def test_parse_choice_valid():
    raw = json.dumps({"expression": "joy", "reason": "用户夸它"},
                     ensure_ascii=False)
    got = ae.parse_choice(raw, ae.OVERLAY_KEYS)
    assert got == {"expression": "joy", "reason": "用户夸它"}


def test_parse_choice_truncates_reason():
    raw = json.dumps({"expression": "sad", "reason": "很" * 200},
                     ensure_ascii=False)
    got = ae.parse_choice(raw, ae.OVERLAY_KEYS)
    assert got["reason"] == "很" * ae.MAX_REASON_LEN
    assert len(got["reason"]) == 80


def test_parse_choice_missing_reason_is_empty():
    got = ae.parse_choice('{"expression":"shy"}', ae.OVERLAY_KEYS)
    assert got == {"expression": "shy", "reason": ""}


def test_parse_choice_out_of_allowed_returns_none():
    raw = '{"expression":"angry","reason":"x"}'
    assert ae.parse_choice(raw, ("joy", "sad")) is None
    assert ae.parse_choice(raw, ()) is None
    assert ae.parse_choice(raw, None) is None


def test_parse_choice_bad_json_returns_none():
    assert ae.parse_choice("{not json", ae.OVERLAY_KEYS) is None
    assert ae.parse_choice("", ae.OVERLAY_KEYS) is None
    assert ae.parse_choice("   ", ae.OVERLAY_KEYS) is None


def test_parse_choice_non_dict_returns_none():
    assert ae.parse_choice('["joy"]', ae.OVERLAY_KEYS) is None
    assert ae.parse_choice('"joy"', ae.OVERLAY_KEYS) is None


def test_parse_choice_too_long_returns_none():
    raw = json.dumps({"expression": "joy", "reason": "x" * ae.MAX_RAW_LEN})
    assert len(raw) > ae.MAX_RAW_LEN
    assert ae.parse_choice(raw, ae.OVERLAY_KEYS) is None


def test_parse_choice_rejects_non_string_raw():
    assert ae.parse_choice(None, ae.OVERLAY_KEYS) is None
    assert ae.parse_choice({"expression": "joy"}, ae.OVERLAY_KEYS) is None


# ---------------------------------------------------------------- choose
def test_choose_valid_json_text():
    chat = FakeChat(json.dumps({"expression": "joy", "reason": "开心"}))
    got = ae.choose_expression(chat, PERSONA, {"event": "praise"})
    assert got == {"expression": "joy", "reason": "开心"}
    assert "joy" in chat.prompts[0] and "happy" in chat.prompts[0]


def test_choose_accepts_dict_response():
    chat = FakeChat({"text": '{"expression":"sad","reason":"难过"}'})
    got = ae.choose_expression(chat, PERSONA, {})
    assert got == {"expression": "sad", "reason": "难过"}


def test_choose_normalizes_alias():
    chat = FakeChat({"text": '{"expression":"happy","reason":"高兴"}'})
    got = ae.choose_expression(chat, PERSONA, {})
    assert got == {"expression": "joy", "reason": "高兴"}


def test_choose_alias_disabled_rejects_alias():
    chat = FakeChat('{"expression":"happy","reason":"高兴"}')
    got = ae.choose_expression(chat, PERSONA, {}, alias=False)
    assert got == ae.FALLBACK
    assert "happy" not in chat.prompts[0]


def test_choose_out_of_allowed_falls_back():
    chat = FakeChat('{"expression":"angry","reason":"生气"}')
    got = ae.choose_expression(chat, PERSONA, {}, allowed=("joy", "sad"))
    assert got == ae.FALLBACK


def test_choose_exception_falls_back():
    chat = FakeChat(raise_exc=RuntimeError("boom"))
    got = ae.choose_expression(chat, PERSONA, {})
    assert got == ae.FALLBACK


def test_choose_empty_or_invalid_reply_falls_back():
    for reply in (None, "", "   ", "{bad json", ["joy"]):
        assert ae.choose_expression(FakeChat(reply), PERSONA, {}) == ae.FALLBACK


def test_choose_empty_allowed_only_normal():
    chat = FakeChat('{"expression":"joy","reason":"x"}')
    got = ae.choose_expression(chat, PERSONA, {}, allowed=())
    assert got == ae.FALLBACK
    assert "joy" not in chat.prompts[0]


def test_choose_returns_fresh_fallback_dict():
    got = ae.choose_expression(FakeChat(""), PERSONA, {})
    got["expression"] = "angry"
    assert ae.FALLBACK["expression"] == "normal"


# ---------------------------------------------------------------- arbiter
def test_apply_to_arbiter_uses_expr_channel():
    arbiter = FakeArbiter(accepted=True)
    got = ae.apply_to_arbiter(arbiter, {"expression": "joy", "reason": "x"})
    assert got == {"applied": True, "expression": "joy"}
    assert arbiter.calls == [("ai_expr", "expr", "joy", 1200)]


def test_apply_to_arbiter_custom_source_and_hold():
    arbiter = FakeArbiter(accepted=True)
    ae.apply_to_arbiter(arbiter, {"expression": "sad"}, source="interaction",
                        hold_ms=3000)
    assert arbiter.calls == [("interaction", "expr", "sad", 3000)]


def test_apply_invalid_expression_falls_back_to_normal():
    arbiter = FakeArbiter(accepted=True)
    for choice in ({"expression": "surprise"}, {"expression": "happy"},
                   {"expression": 123}, {}, None):
        got = ae.apply_to_arbiter(arbiter, choice)
        assert got == {"applied": True, "expression": "normal"}
    assert [c[2] for c in arbiter.calls] == ["normal"] * 5


def test_apply_none_arbiter_does_not_crash():
    got = ae.apply_to_arbiter(None, {"expression": "joy"})
    assert got == {"applied": False, "expression": "joy"}


def test_apply_rejected_or_raising_arbiter():
    assert ae.apply_to_arbiter(FakeArbiter(accepted=False),
                               {"expression": "shy"}) == {
        "applied": False, "expression": "shy"}
    assert ae.apply_to_arbiter(FakeArbiter(raise_exc=RuntimeError("x")),
                               {"expression": "shy"}) == {
        "applied": False, "expression": "shy"}


# ---------------------------------------------------------------- 源码守卫
def test_source_does_not_invent_states_or_touch_expr_state():
    src = (ROOT / "desktop_pet" / "ai_expression.py").read_text(encoding="utf-8")
    # OVERLAY_FALLBACK 会把覆盖层键降级到真实基态（smile/half/surprise），
    # 其余别名 / 单眼眨眼 / jito 仍然不允许出现在 AI 模块里。
    for name in ("wink_l", "wink_r", "blink", "jito",
                 "happy", "tired", "mad", "blue", "bashful"):
        assert name not in src
    assert "import expr_state" not in src
    assert "STATES =" not in src
