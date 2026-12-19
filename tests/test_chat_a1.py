"""A1 AI 接入回归：Qt-free 纯逻辑 + provider + arbiter 边界。

CI 只装五包（没有 PyQt6），所以本文件不 import
PyQt6 / chat_worker / ui_app / pet_window / upgrade_wizard；
界面部分用离屏人工冒烟（见交付说明）。
"""

from __future__ import annotations

import ast
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import arbiter                                        # noqa: E402
import chat_contract as cc                            # noqa: E402
import chat_provider as cp                            # noqa: E402
from expr_state import STATES                         # noqa: E402


def _cfg(**chat):
    base = {
        "enabled": True,
        "base_url": "https://example.invalid/v1",
        "model": "test-model",
        "key_env": "A1_TEST_KEY",
        "timeout_ms": 1000,
        "max_tokens": 8,
        "json_mode": "object",
    }
    base.update(chat)
    return {
        "chat": base,
        "provider": "p",
        "profiles": {"p": {"surface": "openai_chat", "json_mode": "object",
                           "stream": "delta", "auth": "bearer"}},
    }


class _Resp:
    def __init__(self, lines):
        self._lines = [line.encode("utf-8") for line in lines]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._lines)


def _system_content(body: dict) -> str:
    """只看真正发出的 system message，不看 response_format。"""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return ""
    return "".join(str(m.get("content") or "") for m in msgs
                   if isinstance(m, dict) and m.get("role") == "system")


def _assert_system_payload_has_lower_json(body: dict):
    """C-3：组装后 payload 的 system content 必须含小写 json。

    不能断言 `"json" in json.dumps(body)`：json_mode=object 时
    `response_format={"type":"json_object"}` 本身就带 json，prompt 被删光也绿。
    """
    system = _system_content(body)
    assert system, "payload 缺少 system message"
    assert "json" in system


def test_example_has_no_model_id_host_or_key():
    raw = (ROOT / "desktop_pet" / "agent.json.example").read_text(encoding="utf-8")
    cfg = json.loads(raw)
    assert cfg["chat"]["enabled"] is False
    assert cfg["chat"]["thinking"] is False
    assert cfg["chat"]["model"].startswith("<")
    assert cfg["chat"]["base_url"].startswith("<")
    low = raw.lower()
    assert "http://" not in low and "https://" not in low
    assert "sk-" not in low
    assert cfg["chat"]["key_env"] == "DESKTOP_PET_API_KEY"


def test_gitignore_blocks_local_config():
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pat in ("desktop_pet/agent.json", "*.local.json", ".env"):
        assert pat in text


def test_config_missing_file_defaults_to_disabled(tmp_path):
    cfg = cc.load_agent_config(tmp_path / "missing.json")
    assert cc.chat_enabled(cfg) is False
    assert cfg["chat"]["enabled"] is False


def test_disabled_chat_makes_zero_network_calls(monkeypatch):
    called = []

    def boom(*args, **kwargs):
        called.append(1)
        raise AssertionError("disabled chat must not touch network")

    monkeypatch.setattr(cp.urllib.request, "urlopen", boom)
    cfg = _cfg(enabled=False)
    with pytest.raises(RuntimeError):
        list(cp.stream_chat(cfg, "sys", []))
    assert called == []


def test_missing_key_fails_before_network(monkeypatch):
    monkeypatch.delenv("A1_TEST_KEY", raising=False)
    called = []
    monkeypatch.setattr(cp.urllib.request, "urlopen",
                        lambda *a, **k: called.append(1))
    with pytest.raises(RuntimeError):
        list(cp.stream_chat(_cfg(), "sys", []))
    assert called == []


def test_http_error_propagates_to_worker_layer(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")

    def http_429(*args, **kwargs):
        raise urllib.error.HTTPError("u", 429, "too many", {}, None)

    monkeypatch.setattr(cp.urllib.request, "urlopen", http_429)
    with pytest.raises(urllib.error.HTTPError):
        list(cp.stream_chat(_cfg(), "sys", []))


# ---------------------------------------------------------------- 严格停止
def test_cancel_token_closes_bound_response_once():
    token = cp.CancelToken()
    closed = []

    class _Closable:
        def close(self):
            closed.append(1)

    token.bind(_Closable())
    assert token.cancelled is False
    token.cancel()
    assert token.cancelled is True
    assert closed == [1]
    token.cancel()                    # 重复取消：不抛错、不重复关闭
    assert closed == [1]


def test_cancel_token_bind_after_cancel_closes_immediately():
    token = cp.CancelToken()
    closed = []

    class _Closable:
        def close(self):
            closed.append(1)

    token.cancel()
    token.bind(_Closable())
    assert closed == [1]
    token.unbind()                    # 没有登记过也不报错


def test_iter_sse_raises_when_cancelled_midway():
    token = cp.CancelToken()
    got = []
    with pytest.raises(RuntimeError):
        for obj in cp._iter_sse(_Resp([
                'data: {"choices":[{"delta":{"content":"a"}}]}',
                'data: {"choices":[{"delta":{"content":"b"}}]}',
                "data: [DONE]"]), token):
            got.append(obj)
            token.cancel()            # 收到第一条后停止，后面不再读
    assert len(got) == 1


def test_iter_sse_maps_closed_response_error_to_cancelled():
    token = cp.CancelToken()

    class _Closed:
        def __iter__(self):
            return self

        def __next__(self):
            token.cancel()            # 另一线程关掉响应后，底层 fp 变 None
            raise AttributeError("'NoneType' object has no attribute 'peek'")

    with pytest.raises(RuntimeError, match="已取消"):
        list(cp._iter_sse(_Closed(), token))


def test_stream_chat_stops_yielding_after_cancel(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    token = cp.CancelToken()

    def fake(req, timeout=None):
        return _Resp([
            'data: {"choices":[{"delta":{"content":"一"}}]}',
            'data: {"choices":[{"delta":{"content":"二"}}]}',
            "data: [DONE]",
        ])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    pieces = []
    with pytest.raises(RuntimeError):
        for piece in cp.stream_chat(_cfg(), "sys", [], cancel=token):
            pieces.append(piece)
            token.cancel()
    assert pieces == ["一"]           # 取消后不再产出后续 token


def test_stream_chat_precancelled_makes_no_read(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    token = cp.CancelToken()
    token.cancel()
    closed = []

    def fake(req, timeout=None):
        resp = _Resp(['data: {"choices":[{"delta":{"content":"x"}}]}'])
        resp.close = lambda: closed.append(1)
        return resp

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    with pytest.raises(RuntimeError):
        list(cp.stream_chat(_cfg(), "sys", [], cancel=token))
    assert closed == [1]


def test_json_mode_object_sends_response_format_and_prompt(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    captured = {}

    def fake(req, timeout=None):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp([
            'data: {"choices":[{"delta":{"content":"{\\"text\\":\\"hi\\"}"}}]}',
            "data: [DONE]",
        ])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    sys_msg = cc.build_system_prompt(
        {"name": "小灰", "persona": "话少", "style": "短"},
        {"emotion": ["normal", "half"], "action": []})
    out = "".join(cp.stream_chat(_cfg(), sys_msg, []))
    assert out == '{"text":"hi"}'
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert "json" in sys_msg.lower()
    assert captured["body"]["messages"][0]["role"] == "system"


def test_json_mode_none_omits_response_format(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    captured = {}
    cfg = _cfg()
    cfg["profiles"]["p"]["json_mode"] = "none"

    def fake(req, timeout=None):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp(["data: [DONE]"])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    list(cp.stream_chat(cfg, "sys", []))
    assert "response_format" not in captured["body"]


@pytest.mark.parametrize("json_mode", ["object", "none"])
def test_c3_sent_system_contains_lower_json(monkeypatch, json_mode):
    """两种 profile 都断言**真正发出**的 system content。

    object 有 response_format、none 没有；后者只能靠 prompt 里的 json，
    最容易漏测。
    """
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    captured = {}
    cfg = _cfg()
    cfg["profiles"]["p"]["json_mode"] = json_mode

    def fake(req, timeout=None):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp(["data: [DONE]"])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    sys_msg = cc.build_system_prompt(
        {"name": "小灰", "persona": "话少", "style": "短"},
        {"emotion": ["normal", "half"], "action": []})
    list(cp.stream_chat(cfg, sys_msg, []))

    _assert_system_payload_has_lower_json(captured["body"])
    assert ("response_format" in captured["body"]) == (json_mode == "object")


def test_c3_helper_rejects_system_without_json():
    """负向自检：没有 json 的 system 必须让断言失败。"""
    with pytest.raises(AssertionError):
        _assert_system_payload_has_lower_json(
            {"messages": [{"role": "system", "content": "你是一只桌宠。"}]})


def test_c3_helper_rejects_uppercase_only_json():
    """负向自检：只有大写 JSON 也必须失败，与 P0-a 的精确小写同口径。"""
    with pytest.raises(AssertionError):
        _assert_system_payload_has_lower_json(
            {"messages": [{"role": "system", "content": "只输出 JSON。"}]})


def test_c3_response_format_alone_is_not_enough():
    """response_format 自带 json，不能让它把 system 断言喂成假绿。"""
    body = {
        "messages": [{"role": "system", "content": "你是一只桌宠。"}],
        "response_format": {"type": "json_object"},
    }
    assert "json" in json.dumps(body)          # 整包 dumps 会假绿
    with pytest.raises(AssertionError):
        _assert_system_payload_has_lower_json(body)


def test_cumulative_stream_yields_only_new_suffix(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    cfg = _cfg()
    cfg["profiles"]["p"]["stream"] = "cumulative"

    def fake(req, timeout=None):
        return _Resp([
            'data: {"choices":[{"message":{"content":"你"}}]}',
            'data: {"choices":[{"message":{"content":"你好"}}]}',
            "data: [DONE]",
        ])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    assert "".join(cp.stream_chat(cfg, "sys", [])) == "你好"


@pytest.mark.parametrize("raw", [
    "",
    "not json",
    "[1, 2]",
    '{"text": 1, "emotion": "normal", "action": "none"}',
    # 超过解析前长文上限（上限跟着「回复字数」可到 1 万字）
    json.dumps({"text": "x" * (cc.MAX_RAW_TEXT + 100),
                "emotion": "normal", "action": "none"}),
])
def test_safe_parse_invalid_falls_back_to_default(raw):
    assert cc.safe_parse(raw) == cc.DEFAULT_REPLY
    assert cc.safe_parse(raw, None) is None


def test_safe_parse_valid_keeps_fields():
    reply = cc.safe_parse('{"text":"嗨","emotion":"half","action":"none"}')
    assert reply == {"text": "嗨", "emotion": "half", "action": "none"}


def test_parse_json_reply_tolerates_search_wrapping():
    obj = '{"text":"涨了","emotion":"normal","action":"none"}'
    fenced = f"根据搜索结果：\n```json\n{obj}\n```\n[1] https://example.com"
    assert cc.parse_json_reply(fenced, None)["text"] == "涨了"
    embedded = f"说明 {obj} 引用 [2]"
    assert cc.parse_json_reply(embedded, None)["text"] == "涨了"
    assert cc.parse_json_reply("纯文本没有 JSON", None) is None


def test_search_enabled_resolves_global_and_profile():
    assert cp.search_enabled({"chat": {"search": True}}) is True
    assert cp.search_enabled({"chat": {"search": False}}) is False
    cfg = {"provider": "x", "chat": {"search": True},
           "profiles": {"x": {"search": {"field": "web_search_options",
                                         "value": {}}}}}
    assert cp.search_enabled(cfg) is True


def test_partial_text_streams_only_text_field():
    assert cc.partial_text('{"text":"你') == "你"
    assert cc.partial_text('{"text":"你好","emotion":"half"}') == "你好"
    assert cc.partial_text('{"te') == ""
    assert cc.partial_text('{"text":"a\\"b') == 'a"b'
    # P0-b：抽不到 text 时不能抛异常 / 不能空白卡死
    assert cc.partial_text(None) == ""
    assert cc.partial_text("") == ""
    assert cc.partial_text("你好呀") == "你好呀"
    assert cc.partial_text("x" * 80) == "x" * cc.MAX_TEXT


def test_clamp_truncates_and_normalizes():
    allowed = {"emotion": ["normal", "half"], "action": ["wave"]}
    out = cc.clamp({"text": "字" * 40, "emotion": "surprise", "action": "dance"},
                   allowed)
    assert len(out["text"]) == cc.MAX_TEXT
    assert out["emotion"] == "normal"
    assert out["action"] == "none"
    ok = cc.clamp({"text": "好", "emotion": "half", "action": "wave"}, allowed)
    assert ok == {"text": "好", "emotion": "half", "action": "wave"}


def test_derive_allowed_excludes_blink():
    allowed = cc.derive_allowed("bgy", STATES, {}, None)
    assert "blink" not in allowed["emotion"]
    assert allowed["emotion"] == ["normal", "half", "surprise", "wink_l",
                                  "wink_r", "smile"]


def _capture_body(monkeypatch, cfg, **kwargs):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    captured = {}

    def fake(req, timeout=None):
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp(["data: [DONE]"])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    list(cp.stream_chat(cfg, "sys", [], **kwargs))
    return captured["body"]


def test_search_off_by_default(monkeypatch):
    body = _capture_body(monkeypatch, _cfg())
    assert "enable_search" not in body
    assert "web_search_options" not in body


def test_search_true_sends_enable_search(monkeypatch):
    body = _capture_body(monkeypatch, _cfg(search=True))
    assert body["enable_search"] is True


def test_search_mode_omits_response_format(monkeypatch):
    """联网搜索时不发 json_object：部分中转会忽略或直接拒绝这种组合。"""
    body = _capture_body(monkeypatch, _cfg(search=True))
    assert "response_format" not in body


def test_bubble_chars_config_and_clamp_override():
    assert cc.bubble_chars({}) == 240
    assert cc.bubble_chars({"chat": {"bubble_chars": 40}}) == 40
    assert cc.bubble_chars({"chat": {"bubble_chars": 9999}}) == 400
    out = cc.clamp({"text": "x" * 200, "emotion": "normal",
                    "action": "none"}, {}, 50)
    assert len(out["text"]) == 50


def test_search_spec_can_rename_field(monkeypatch):
    body = _capture_body(monkeypatch, _cfg(
        search={"field": "web_search_options", "value": {}}))
    assert body["web_search_options"] == {}
    assert "enable_search" not in body


def test_search_profile_spec_used_when_chat_true(monkeypatch):
    cfg = _cfg(search=True)
    cfg["profiles"]["p"]["search"] = {"field": "enable_search",
                                      "value": "force"}
    body = _capture_body(monkeypatch, cfg)
    assert body["enable_search"] == "force"


def test_sku_search_override_wins(monkeypatch):
    cfg = _cfg(search=True)
    cfg["skus"] = {"bgy": {"chat": {
        "search": {"field": "web_search_options",
                   "value": {"search_context_size": "low"}}}}}
    body = _capture_body(monkeypatch, cfg, sku="bgy")
    assert body["web_search_options"] == {"search_context_size": "low"}
    assert "enable_search" not in body


def test_probe_search_uses_one_token_and_disconnects(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")
    seen = {}

    class Resp:
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            Resp.closed = True

        def __iter__(self):
            return iter([
                b'data: {"choices":[{"delta":{"content":"1"}}]}\n',
                b"data: [DONE]\n",
            ])

    def fake(req, timeout=None):
        seen.update(json.loads(req.data.decode("utf-8")))
        return Resp()

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    ok, msg = cp.probe_search(_cfg())

    assert ok is True and "接受" in msg
    assert seen["enable_search"] is True and seen["max_tokens"] == 1
    assert "response_format" not in seen      # 探测不受 json_mode 干扰
    assert [m["role"] for m in seen["messages"]] == ["system", "user"]
    assert Resp.closed is True                 # 拿到首包就断开


def test_probe_search_reports_unsupported_field(monkeypatch):
    monkeypatch.setenv("A1_TEST_KEY", "dummy")

    def fake(req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url, 400, "Bad Request", None, None)

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    ok, msg = cp.probe_search(_cfg())

    assert ok is False and "400" in msg


def test_pet_space_ai_menu_has_search_probe():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "服务端联网…" in src
    assert "_AISearchProbeWorker" in src
    assert "_toggle_search" in src


def test_derive_allowed_includes_wired_smile():
    allowed = cc.derive_allowed("bgy", STATES, {}, None)
    assert "smile" in allowed["emotion"]


def test_derive_allowed_trims_per_sku_effects():
    a = cc.derive_allowed("a", STATES, {"wave": {}}, {"enabled": ["half"]})
    b = cc.derive_allowed("b", STATES, {"wave": {}}, None)
    assert a["emotion"] == ["normal", "half"]
    assert "surprise" in b["emotion"]
    assert a["action"] == ["wave"] and b["action"] == ["wave"]


def test_build_system_prompt_contains_vocab_and_no_blink():
    prompt = cc.build_system_prompt(
        {"name": "小灰", "persona": "话少", "style": "一句"},
        {"emotion": ["normal", "half"], "action": ["wave"]})
    assert "小灰" in prompt
    # P0-a：json_object 模式的稳妥条件是小写 "json" 字样必须显式出现
    assert "json" in prompt
    assert "half" in prompt and "wave" in prompt
    assert "不会眨眼" in prompt


def test_build_system_prompt_injects_current_time():
    """模型没有实时时钟：日期 / 时间必须由 prompt 给，不能让它自己猜。"""
    import time

    now = time.mktime((2026, 11, 21, 9, 30, 0, 0, 0, -1))
    prompt = cc.build_system_prompt(
        {"name": "小灰", "persona": "话少"}, {"emotion": ["normal"]},
        now=now)
    assert "2026年11月21日 09:30" in prompt
    assert "星期" in prompt
    # 元信息以纯值注入：不写「以它为准 / 不要自己推算」这类任务框架字样
    assert "以「当前时间」为准" not in prompt
    assert "不要自己推算" not in prompt


def test_build_system_prompt_reply_limit_follows_setting():
    """字数上限可配：prompt 里的默认值与截断句都跟着设置走。"""
    prompt = cc.build_system_prompt(
        {"name": "小灰", "persona": "话少"}, {"emotion": ["normal"]},
        max_text=60)
    assert "不超过 60 字" in prompt
    assert "超过 60 字自行截断" in prompt
    default = cc.build_system_prompt(
        {"name": "小灰"}, {"emotion": ["normal"]})
    assert "超过 30 字自行截断" in default


def test_parse_json_reply_accepts_array_wrapped_objects():
    """模型偶尔把回复包进数组；取第一个像回复的元素，别整段当垃圾。"""
    raw = ('[{"text":"行行行。","emotion":"shy","action":"nod"},'
           ' {"text":"第二条"}]')
    got = cc.parse_json_reply(raw, None)
    assert got["text"] == "行行行。" and got["emotion"] == "shy"


def test_model_history_wraps_assistant_as_json():
    """历史 assistant 按 JSON 形态回传：纯文本历史会让模型输出退化成数组。"""
    got = cc.model_history([
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "你好呀"},
    ])
    assert got[0] == {"role": "user", "content": "你好"}
    assert json.loads(got[1]["content"]) == {
        "text": "你好呀", "emotion": "normal", "action": "none"}
    # 旧记录里存成数组形态的回复也归一成单个对象并保留表情
    got2 = cc.model_history([{
        "role": "assistant",
        "content": '[{"text": "行", "emotion": "smile", "action": "none"}]',
    }])
    assert json.loads(got2[0]["content"]) == {
        "text": "行", "emotion": "smile", "action": "none"}
    # 桌宠发消息前必须过这一层
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert "model_history(history)" in src


def test_salvage_reply_only_keeps_text_and_fields():
    """括号错位的假 JSON 不能让 emotion 跟着正文一起被念出来。"""
    raw = ('[("text":"不行，我尽量说清楚。","emotion":"shy",'
           '"action":"none")]')
    got = cc.salvage_reply(raw)
    assert got["text"] == "不行，我尽量说清楚。"
    assert got["emotion"] == "shy"
    assert "emotion" not in got["text"]
    assert cc.salvage_reply("   ") is None
    # 纯文本回复照原样返回，不能像 partial_text 那样只留末尾 30 字
    plain = ("这是一段没有 JSON 的普通回复，长度明显超过三十个字符，"
             "用来确认兜底时不会把尾巴截掉。")
    assert cc.salvage_reply(plain)["text"] == plain


def test_arbiter_rejects_agent_source_and_timeline_wins():
    a = arbiter.Arbiter()
    assert a.request("agent", "expr", "half", 1000, 0) is False
    assert a.request("interaction", "expr", "half", 1000, 0) is True
    assert a.request("idle", "expr", "surprise", 1000, 0) is False
    assert a.request("interaction", "expr", "normal", 1000, 0) is False
    assert a.resolve(0)["expr"] == "half"
    a.set_timeline_blink("half", now_ms=0)
    assert a.resolve(0)["expr"] == "half"
    assert a.request("interaction", "expr", "normal", 1000, 0) is False


def test_bubble_priority_and_streaming_guard_shape():
    a = arbiter.Arbiter()
    assert a.request("interaction", "bubble", "你好", 6000, 0) is True
    assert a.request("idle", "bubble", "♪", 600, 1000) is False
    assert a.request("idle", "gaze", (1.0, 1.0), 600, 1000) is True
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert 'if eff.get("bubble") and not self._chat_busy():' in src
    assert "def _chat_busy(self)" in src
    assert "def _feedback_bubble(self" in src


def test_chat_does_not_expose_launch_actions():
    """对话词表默认剔除 launch:*，避免模型把「打开计算器」当回答直接执行。"""
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert 'if not chat_cfg.get("allow_launch"):' in src
    assert 'not str(k).startswith("launch:")' in src


def test_bubble_background_is_self_painted():
    """顶层透明 QLabel 的 QSS 背景不落像素，必须自绘圆角底。"""
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert "class _BubbleLabel(QLabel)" in src
    assert "drawRoundedRect" in src
    assert "_BubbleLabel(None, Qt.WindowType.Tool" in src
    assert "background:rgba(255,255,255,240)" not in src
    # 尺寸按最长行定宽、按换行后的实际高度定高
    assert "def _soft_break" in src
    assert "int(Qt.TextFlag.TextWordWrap)" in src
    assert "lbl.setFixedSize(width, height)" in src
    # 流式气泡从头显示，不再用尾部切片顶掉前面的字
    assert "[-60:]" not in src
    assert "text[:bubble_chars(self._chat_cfg)]" in src


def test_pet_window_has_no_legacy_state_writes():
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    for forbidden in ("sm.set(", "from_agent(", "expr_state.set(",
                      "self.expr_state", 'request("agent"'):
        assert forbidden not in src
    assert 'request("interaction", "expr"' in src
    assert 'def _bubble(self, text: str, state: str = "normal", hold_ms: int = 2000)' in src
    # 动作设置入口已移除，只剩启动时这一处接线
    assert src.count("feedback.connect(self._feedback_bubble)") == 1


def test_arbiter_matrix_bytes_and_contract_isolated():
    src = (ROOT / "desktop_pet" / "arbiter.py").read_text(encoding="utf-8")
    assert 'PRIORITY = {"timeline": 3, "interaction": 2, "idle": 1}' in src
    assert 'CHANNELS = ("blink", "expr", "gaze", "body", "bubble")' in src
    assert '"agent"' not in src
    contract = (ROOT / "desktop_pet" / "chat_contract.py").read_text(encoding="utf-8")
    mods = set()
    for node in ast.walk(ast.parse(contract)):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert "upgrade_core" not in mods
    assert re.search(r"def derive_allowed\(", contract)


def test_test_collection_chain_has_no_qt_imports():
    src = Path(__file__).read_text(encoding="utf-8")
    for name in ("PyQt6", "ui_app", "chat_worker", "pet_window",
                 "upgrade_wizard"):
        assert f"import {name}" not in src
        assert f"from {name}" not in src
