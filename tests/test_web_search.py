"""应用侧联网检索：博查适配、缓存、注入块与接线守卫（不依赖 Qt）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_contract as cc  # noqa: E402
import chat_provider as cp  # noqa: E402
import web_search as ws  # noqa: E402


BOCHA_OK = {
    "code": 200,
    "data": {"webPages": {"value": [
        {"name": "新乡天气", "url": "https://example.com/a",
         "summary": "今天 16℃ 阴", "datePublished": "2026-11-27T08:00:00"},
        {"name": "河南天气", "url": "https://example.com/b",
         "snippet": "多云转晴", "date": "2026-11-27"},
    ]}},
}


def test_ready_requires_key_and_known_provider(monkeypatch):
    monkeypatch.delenv("BOCHA_API_KEY", raising=False)
    assert ws.ready({}) is False
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    assert ws.ready({"web_search": {"provider": "bocha"}}) is True
    assert ws.ready({"web_search": {"provider": "other"}}) is False


def test_config_clamps_values():
    conf = ws.config({"web_search": {"max_results": 99, "timeout_ms": 1}})
    assert conf["max_results"] == ws.MAX_RESULTS
    assert conf["timeout_ms"] == 1000
    assert ws.config({})["provider"] == "bocha"


def test_parse_bocha_payload():
    rows = ws.parse_results(BOCHA_OK)
    assert rows[0] == {"title": "新乡天气", "url": "https://example.com/a",
                       "snippet": "今天 16℃ 阴", "date": "2026-11-27"}
    assert rows[1]["snippet"] == "多云转晴"
    # 空壳不产生空条目
    assert ws.parse_results({"data": {"webPages": {"value": [
        {"name": "", "url": "https://x", "summary": ""}]}}}) == []


def test_search_posts_query_and_auth(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    seen = {}

    def fake(url, payload, headers, timeout):
        seen.update(url=url, payload=payload, headers=headers, timeout=timeout)
        return BOCHA_OK

    monkeypatch.setattr(ws, "_post_json", fake)
    ws.clear_cache()
    rows = ws.search({"web_search": {"max_results": 5}}, "今天 新乡 天气")
    assert seen["url"].startswith("https://api.bochaai.com/")
    assert seen["payload"]["query"] == "今天 新乡 天气"
    assert seen["payload"]["count"] == 5
    assert seen["headers"]["Authorization"] == "Bearer test-key"
    assert len(rows) == 2


def test_search_result_is_cached(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    calls = {"n": 0}

    def fake(url, payload, headers, timeout):
        calls["n"] += 1
        return BOCHA_OK

    monkeypatch.setattr(ws, "_post_json", fake)
    ws.clear_cache()
    cfg = {"web_search": {}}
    ws.search(cfg, "同一句话")
    ws.search(cfg, "同一句话")
    assert calls["n"] == 1


def test_search_truncates_long_query(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    seen = {}

    def fake(url, payload, headers, timeout):
        seen.update(payload)
        return BOCHA_OK

    monkeypatch.setattr(ws, "_post_json", fake)
    ws.clear_cache()
    ws.search({"web_search": {}}, "长" * 800)
    assert len(seen["query"]) == ws.QUERY_CHARS


def test_block_lists_sources_and_rule():
    text = ws.block(ws.parse_results(BOCHA_OK), "新乡天气")
    assert "[联网资料]" in text
    assert "https://example.com/a" in text
    assert "2026-11-27" in text
    assert "不要编造数字、日期或链接" in text


def test_block_without_results_says_not_found():
    text = ws.block([], "新乡天气")
    assert "没有检索到可用资料" in text
    assert "不要编造" in text


def test_block_for_failure_is_soft(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")

    def boom(*_a, **_k):
        raise RuntimeError("网络错误")

    monkeypatch.setattr(ws, "_post_json", boom)
    ws.clear_cache()
    text = ws.block_for({"web_search": {}}, "今天天气")
    assert "检索失败" in text
    assert "不要编造" in text


def test_block_for_disabled_returns_empty(monkeypatch):
    monkeypatch.delenv("BOCHA_API_KEY", raising=False)
    assert ws.block_for({}, "今天天气") == ""


def test_enabled_for_pet_uses_pet_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    target = tmp_path / "agent.json"

    cfg = cc.load_agent_config(target)
    assert ws.enabled_for_pet(cfg, "cat", "a") is True  # 默认开

    cc.write_pet_web_search("cat", "a", False, target)
    cfg = cc.load_agent_config(target)
    assert cc.pet_chat_override(cfg, "cat", "a")["web_search"] is False
    assert ws.enabled_for_pet(cfg, "cat", "a") is False
    assert ws.enabled_for_pet(cfg, "cat", "b") is True

    cc.write_pet_web_search("cat", "a", True, target)
    cfg = cc.load_agent_config(target)
    assert ws.enabled_for_pet(cfg, "cat", "a") is True


def test_sources_footer_dedupes_and_skips_non_http():
    rows = [{"title": "A", "url": "https://a"},
            {"title": "A2", "url": "https://a"},
            {"title": "坏链接", "url": "not-a-url"},
            {"title": "B", "url": "https://b"}]
    out = ws.sources_footer(rows)
    assert out.startswith("\n\n来源：")
    assert out.count("https://a") == 1
    assert "https://b" in out
    assert ws.sources_footer([]) == ""
    assert ws.sources_footer([{"title": "x", "url": ""}]) == ""


def test_attach_sources_only_when_missing():
    rows = [{"title": "A", "url": "https://a"}]
    assert ws.attach_sources("晴天", rows).endswith("https://a")
    assert ws.attach_sources("见 https://a", rows) == "见 https://a"
    assert ws.attach_sources("晴天", []) == "晴天"


def test_noise_filter_drops_calendar_pages():
    noise = {"title": "2026年11月28日黄历", "url": "https://x",
             "snippet": "财神方位"}
    ok = {"title": "新乡天气预报", "url": "https://y", "snippet": "晴"}
    assert ws._is_noise(noise, "新乡今天天气") is True
    assert ws._is_noise(ok, "新乡今天天气") is False
    # 问的就是黄历时不滤
    assert ws._is_noise(noise, "今天黄历宜忌") is False


def test_block_tells_model_to_ignore_noise():
    text = ws.block([{"title": "A", "url": "https://a", "snippet": "s"}])
    assert "忽略与问题无关的条目" in text
    assert "来源只列实际引用的链接" in text


def test_parse_queries_and_fallback():
    assert ws._parse_queries('["a", "b", "a"]', 3) == ["a", "b"]
    assert ws._parse_queries('```json\n["x", "y"]\n```', 2) == ["x", "y"]
    assert ws._parse_queries("q1\n- q2\n", 5) == ["q1", "q2"]
    assert ws._fallback_queries("") == []
    assert ws._fallback_queries("今天天气怎么样")[0] == "今天天气怎么样"
    assert len(ws._fallback_queries("今天天气怎么样")) == 2
    assert ws._fallback_queries("短") == ["短"]


def test_dedupe_by_url():
    rows = [{"title": "a", "url": "u"}, {"title": "b", "url": "u"},
            {"title": "c", "url": "v"}, {"title": "d"}]
    assert [r["title"] for r in ws._dedupe(rows)] == ["a", "c", "d"]


def test_research_searches_multiple_queries(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "k")
    monkeypatch.setattr(ws, "plan_queries",
                        lambda cfg, q, limit: ["q1", "q2", "q3"])
    calls = []

    def fake_search(cfg, q):
        calls.append(q)
        return [{"title": q, "url": f"https://x/{q}", "snippet": "s"}]

    monkeypatch.setattr(ws, "search", fake_search)
    text = ws.research({"chat": {"base_url": "https://x"}}, "问题",
                       target=3)
    assert sorted(calls) == ["q1", "q2", "q3"]
    assert "共 3 条" in text


def test_research_keeps_searching_until_target(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "k")
    monkeypatch.setattr(ws, "plan_queries", lambda cfg, q, limit: ["q1"])
    seq = iter([["a"], ["b"], ["c"]])
    monkeypatch.setattr(ws, "supplement_queries",
                        lambda *a, **k: next(seq, []))
    calls = []

    def fake_search(cfg, q):
        calls.append(q)
        return [{"title": f"{q}{i}", "url": f"https://x/{q}/{i}",
                 "snippet": "s"} for i in range(3)]

    monkeypatch.setattr(ws, "search", fake_search)
    text = ws.research({"chat": {"base_url": "https://x"}}, "问题")
    # 默认 target=10：3 → 6 → 9 → 12，第四批够 10 条就停
    assert calls == ["q1", "a", "b", "c"]
    assert "共 10 条" in text


def test_research_respects_rounds(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "k")
    monkeypatch.setattr(ws, "plan_queries", lambda cfg, q, limit: ["q1"])
    monkeypatch.setattr(ws, "supplement_queries",
                        lambda *a, **k: ["new"])
    calls = []

    def fake_search(cfg, q):
        calls.append(q)
        return [{"title": q, "url": f"https://x/{q}", "snippet": "s"}]

    monkeypatch.setattr(ws, "search", fake_search)
    ws.research({"chat": {"base_url": "https://x"}}, "问题",
                rounds=2, target=99)
    # 只允许 1 轮补搜：初始 1 批 + 补 1 批
    assert calls == ["q1", "new"]


def test_research_supplements_when_results_thin(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "k")
    monkeypatch.setattr(ws, "plan_queries",
                        lambda cfg, q, limit: ["q1", "q2"])
    monkeypatch.setattr(
        ws, "supplement_queries",
        lambda cfg, q, seen, limit=2, exclude=(): ["问题 最新"])
    calls = []

    def fake_search(cfg, q):
        calls.append(q)
        if q == "q2":
            return [{"title": "唯一", "url": "https://x/only", "snippet": "s"}]
        return []

    monkeypatch.setattr(ws, "search", fake_search)
    text = ws.research({"chat": {"base_url": "https://x"}}, "问题")
    # 资料不足 3 条，换词补搜，且只补一轮
    assert calls.count("问题 最新") == 1
    assert "共 1 条" in text

    calls.clear()
    ws.research({"chat": {"base_url": "https://x"}}, "问题", rounds=1)
    assert "问题 最新" not in calls


def test_supplement_queries_uses_model_reply(monkeypatch):
    monkeypatch.setattr(
        cp, "complete_once",
        lambda *a, **k: {"content": '["核价 新乡", "天气 实况"]'})
    out = ws.supplement_queries({"chat": {}}, "新乡天气", ["旧标题"],
                                exclude={"核价 新乡"})
    assert out == ["天气 实况"]


def test_supplement_queries_falls_back_on_error(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("nope")

    monkeypatch.setattr(cp, "complete_once", boom)
    assert ws.supplement_queries({"chat": {}}, "新乡天气", []) == ["新乡天气 最新"]


def test_meeting_host_uses_research():
    src = (ROOT / "desktop_pet" / "multi_agent_ui.py").read_text(
        encoding="utf-8")
    assert "ws.research(" in src


def test_chat_worker_injects_once_per_run():
    src = (ROOT / "desktop_pet" / "chat_worker.py").read_text(encoding="utf-8")
    assert "capture_for_pet" in src
    assert "def _with_web_search" in src
    # inject 模式一次；tool 模式失败时退回一次，共两处
    assert src.count("self._with_web_search(sys_msg") == 2
    assert 'mode == "tool"' in src
    # 用户这轮明确说「联网 / 天气」时，即使桌宠开关没开也临时检索
    assert "turn_mode(" in src
    assert "force=forced" in src


def test_explicit_request_detects_web_phrases():
    assert ws.explicit_request("联网搜索一下今天河南新乡天气怎么样？") is True
    assert ws.explicit_request("帮我查一下今天的新闻") is True
    assert ws.explicit_request("现在几点") is True
    assert ws.explicit_request("今天好累，陪我聊会儿") is False
    assert ws.explicit_request("") is False


def test_turn_mode_forces_once_when_pet_switch_off(monkeypatch, tmp_path):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    target = tmp_path / "agent.json"
    cc.write_pet_web_search("cat", "a", False, target)
    cfg = cc.load_agent_config(target)
    # 桌宠显式关了常驻检索，但用户明确要求联网 → 本轮强制注入
    assert ws.turn_mode(cfg, "cat", "a", "联网查今天新乡天气") == ("inject", True)
    # 日常闲聊不触发
    assert ws.turn_mode(cfg, "cat", "a", "今天好累") == ("", False)
    # 常驻开关开着（默认就是开）时，明确请求仍固定先搜再喂
    cc.write_pet_web_search("cat", "a", True, target)
    cfg = cc.load_agent_config(target)
    assert ws.turn_mode(cfg, "cat", "a", "联网查天气") == ("inject", True)
    # 日常闲聊按常驻模式走（默认 tool，由模型决定搜不搜）
    assert ws.turn_mode(cfg, "cat", "a", "今天好累") == ("tool", False)


def test_turn_mode_requires_ready(monkeypatch, tmp_path):
    monkeypatch.delenv("BOCHA_API_KEY", raising=False)
    cfg = cc.load_agent_config(tmp_path / "agent.json")
    assert ws.turn_mode(cfg, "cat", "a", "联网查天气") == ("", False)


def test_capture_for_pet_force_bypasses_pet_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")

    def fake(url, payload, headers, timeout):
        return BOCHA_OK

    monkeypatch.setattr(ws, "_post_json", fake)
    ws.clear_cache()
    target = tmp_path / "agent.json"
    cc.write_pet_web_search("cat", "a", False, target)
    cfg = cc.load_agent_config(target)
    sink = []
    assert ws.capture_for_pet(cfg, "cat", "a", "新乡天气", sink) == ""
    block = ws.capture_for_pet(cfg, "cat", "a", "新乡天气", sink, force=True)
    assert "[联网资料]" in block
    assert len(sink) == 2


def test_meeting_searches_builds_block_once():
    src = (ROOT / "desktop_pet" / "multi_agent_ui.py").read_text(
        encoding="utf-8")
    # 两处检索：桌宠会全桌共用、专家会只补主持总结；都靠 _search_block 只建一次
    assert src.count("self._search_block = ws.research(") == 2
    assert "def _expert_search_block" in src
    assert "if self._search_block or self._stop" in src
    assert "search_query" in src
    room = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    assert "web_search=want_search or expert_search" in room
    assert "search_query=question" in room


def test_pet_space_has_local_search_toggle():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "联网检索（本地）…" in src
    assert "_toggle_web_search" in src
    assert "write_pet_web_search" in src


def test_ai_panel_has_web_search_config():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "联网搜索（可选）" in src
    assert "保存搜索配置" in src
    assert "测试搜索" in src
    assert "_WebSearchTestWorker" in src
    assert "web_search.save_settings" in src


def test_save_settings_writes_config_and_key(monkeypatch, tmp_path):
    monkeypatch.delenv("BOCHA_API_KEY", raising=False)
    monkeypatch.setattr(ws, "key_path",
                        lambda: tmp_path / "keys" / "web_search.key")
    target = tmp_path / "agent.json"

    cfg = ws.save_settings("https://api.bochaai.com/v1/web-search",
                           "MY_SEARCH_KEY", 7, "secret-value", target)
    assert cfg["web_search"]["provider"] == "bocha"
    assert cfg["web_search"]["key_env"] == "MY_SEARCH_KEY"
    assert cfg["web_search"]["max_results"] == 7

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["web_search"]["endpoint"].startswith("https://")
    key_file = Path(data["web_search"]["key_file"])
    assert key_file.read_text(encoding="utf-8").strip() == "secret-value"
    assert (key_file.stat().st_mode & 0o777) == 0o600
    # 0600 的本地文件可以被读到
    assert ws.ready(data) is True


def test_save_settings_clamps_count(monkeypatch, tmp_path):
    monkeypatch.setattr(ws, "key_path",
                        lambda: tmp_path / "keys" / "web_search.key")
    cfg = ws.save_settings("https://x/v1/web-search", "", 99, "", 
                           tmp_path / "agent.json")
    assert cfg["web_search"]["max_results"] == ws.MAX_RESULTS
    assert cfg["web_search"]["key_env"] == "BOCHA_API_KEY"


def test_example_config_documents_web_search():
    data = json.loads((ROOT / "desktop_pet" / "agent.json.example").read_text(
        encoding="utf-8"))
    assert data["chat"]["web_search"] is True
    assert data["web_search"]["provider"] == "bocha"
    assert data["web_search"]["endpoint"].startswith("<")
    assert data["web_search"]["key_env"] == "BOCHA_API_KEY"
