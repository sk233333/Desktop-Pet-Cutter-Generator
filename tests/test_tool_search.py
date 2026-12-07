"""工具调用式联网：tool_calls 解析、模式开关与接线守卫（不联网）。"""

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


def test_search_tool_schema():
    tool = cp.SEARCH_TOOL
    assert tool["type"] == "function"
    fn = tool["function"]
    assert fn["name"] == "web_search"
    assert fn["parameters"]["required"] == ["query"]


def test_tool_calls_parse_arguments_string():
    obj = {"choices": [{"message": {"content": "", "tool_calls": [
        {"id": "call_1", "type": "function",
         "function": {"name": "web_search",
                      "arguments": '{"query": "今天 新乡 天气"}'}},
    ]}}]}
    calls = cp._tool_calls_of(obj)
    assert calls == [{"id": "call_1", "name": "web_search",
                      "arguments": {"query": "今天 新乡 天气"}}]


def test_tool_calls_tolerate_bad_arguments():
    obj = {"choices": [{"message": {"tool_calls": [
        {"id": "x", "function": {"name": "web_search", "arguments": "not json"}},
    ]}}]}
    assert cp._tool_calls_of(obj)[0]["arguments"] == {}
    assert cp._tool_calls_of({}) == []


def test_search_mode_defaults_to_tool(monkeypatch, tmp_path):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    target = tmp_path / "agent.json"
    cfg = cc.load_agent_config(target)
    assert cc._DEFAULT_CHAT["search_mode"] == "tool"

    cc.write_pet_web_search("cat", "a", True, target)
    cfg = cc.load_agent_config(target)
    assert ws.mode_for_pet(cfg, "cat", "a") == "tool"

    cc.write_pet_search_mode("cat", "a", "inject", target)
    cfg = cc.load_agent_config(target)
    assert ws.mode_for_pet(cfg, "cat", "a") == "inject"
    # 默认开的桌宠也有模式；显式关掉后没有模式
    assert ws.mode_for_pet(cfg, "cat", "b") == "tool"
    cc.write_pet_web_search("cat", "b", False, target)
    cfg = cc.load_agent_config(target)
    assert ws.mode_for_pet(cfg, "cat", "b") == ""
    # 非法值回落 inject（显式选择才写 inject）
    cc.write_pet_search_mode("cat", "a", "weird", target)
    cfg = cc.load_agent_config(target)
    assert cfg["skus"]["cat"]["pets"]["a"]["chat"]["search_mode"] == "inject"


def test_worker_uses_tool_round_and_falls_back():
    src = (ROOT / "desktop_pet" / "chat_worker.py").read_text(encoding="utf-8")
    assert "turn_mode" in src
    assert "complete_once(" in src
    assert "def _tool_round" in src
    assert '"role": "tool"' in src
    # 上限 20 次；一轮内的多个调用并行执行，不再只取第一个
    assert "MAX_TOOL_SEARCHES = 20" in src
    assert "while used < MAX_TOOL_SEARCHES" in src
    assert "ThreadPoolExecutor" in src
    assert "calls[:MAX_TOOL_SEARCHES - used]" in src
    # 回答缺链接时用实际检索结果补来源脚注
    assert "attach_sources" in src
    # 接口不支持时退回先搜再喂
    assert "self._with_web_search(sys_msg)" in src


def test_ui_exposes_search_mode():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "联网模式：" in src
    assert "_choose_search_mode" in src
    assert "write_pet_search_mode" in src


def test_example_documents_search_mode():
    data = json.loads((ROOT / "desktop_pet" / "agent.json.example").read_text(
        encoding="utf-8"))
    assert data["chat"]["search_mode"] == "tool"
