"""会议联网：只给已知支持的主机加字段，并强制实时信息不编数值。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_provider as cp  # noqa: E402


def test_search_host_supported_known_hosts():
    assert cp.search_host_supported(
        "https://tokenhub.tencentmaas.com/v1") is True
    # LongCat 的 Chat API 没有搜索参数；阿里云百炼的 deepseek 也不接受
    assert cp.search_host_supported("https://api.longcat.chat/openai/v1") is False
    assert cp.search_host_supported(
        "https://dashscope.aliyuncs.com/compatible-mode/v1") is False
    assert cp.search_host_supported("") is False
    assert cp.search_host_supported("not a url") is False


def test_tokenhub_uses_web_search_options():
    chat = {"base_url": "https://tokenhub.tencentmaas.com/v1", "search": True}
    assert cp._search_spec(chat, {}, {}) == (
        "web_search_options", {"enable": True})
    chat = {"base_url": "https://api.longcat.chat/openai/v1", "search": True}
    assert cp._search_spec(chat, {}, {}) == ("enable_search", True)
    # profile 显式声明时仍优先
    chat = {"base_url": "https://tokenhub.tencentmaas.com/v1", "search": True}
    profile = {"search": {"field": "custom_search", "value": "force"}}
    assert cp._search_spec(chat, {}, profile) == ("custom_search", "force")


def test_thinking_disabled_for_bailian_workspace():
    """阿里云百炼工作空间端点接受 thinking:{type:disabled}，关思考后正文才出得来。"""
    assert cp._thinking_disabled(
        {}, "https://ws-x.cn-beijing.maas.aliyuncs.com/v1") is True
    assert cp._thinking_disabled(
        {}, "https://dashscope.aliyuncs.com/compatible-mode/v1") is False
    assert cp._thinking_disabled({"thinking": "disabled"}, "https://x/v1") is True


def test_meeting_room_has_search_switch_and_rule():
    src = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    assert 'QCheckBox("联网")' in src
    assert "search_host_supported(chat.get(\"base_url\"))" in src
    assert 'chat["search"] = True' in src
    assert "接口不支持已跳过" in src
    assert "没有来源就直接说不知道" in src
    assert "不要给具体数值或编造引用" in src
    # 不支持的接口不被强塞字段：只在 supported 分支里写
    assert src.count('chat["search"] = True') == 1
