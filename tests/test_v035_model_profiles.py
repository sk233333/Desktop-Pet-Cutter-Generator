"""v0.3.5：已保存模型配置的选择 / 保存 / 删除（Qt-free）。"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import model_profiles as mp                                  # noqa: E402
import secrets_store as ss                                  # noqa: E402
import chat_provider as cp                                  # noqa: E402


def test_v035_upsert_load_delete_roundtrip(tmp_path):
    p = tmp_path / "profiles.json"
    mp.upsert_profile("快模型", {
        "base_url": "https://x.invalid/v1",
        "model": "fast",
        "key_env": "FAST_KEY",
        "provider": "p1",
        "api_key": "must-not-save",
    }, p)
    rows = mp.load_profiles(p)
    assert rows["快模型"]["model"] == "fast"
    assert rows["快模型"]["key_env"] == "FAST_KEY"
    assert "api_key" not in rows["快模型"]
    mp.upsert_profile("快模型", {"model": "fast2"}, p)
    assert mp.load_profiles(p)["快模型"]["model"] == "fast2"
    mp.delete_profile("快模型", p)
    assert mp.load_profiles(p) == {}
    if os.name == "posix":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_v035_profile_key_file_roundtrip(tmp_path):
    p = tmp_path / "profiles.json"
    key_file = mp.save_key("快模型", "sk-local", p)
    assert key_file and Path(key_file).exists()
    assert Path(key_file).read_text(encoding="utf-8").strip() == "sk-local"
    if os.name == "posix":
        assert stat.S_IMODE(Path(key_file).stat().st_mode) == 0o600
    assert mp.load_key("快模型", p) == "sk-local"
    mp.upsert_profile("快模型", {
        "base_url": "https://x.invalid/v1", "model": "fast",
        "key_env": "FAST_KEY", "key_file": key_file,
    }, p)
    row = mp.load_profiles(p)["快模型"]
    assert row["key_file"] == key_file
    assert "api_key" not in row
    mp.delete_profile("快模型", p)
    assert not Path(key_file).exists()


def test_v035_pet_binding_carries_key_file(tmp_path):
    import chat_contract as cc

    p = tmp_path / "agent.json"
    cc.apply_pet_chat_profile("cat", "a", {
        "base_url": "https://x.invalid/v1", "model": "m",
        "key_env": "K", "key_file": "/tmp/local.key",
    }, p)
    cfg = cc.load_agent_config(p)
    assert cc.pet_chat_override(cfg, "cat", "a")["key_file"] == "/tmp/local.key"


def test_v035_pet_max_tokens_isolated_and_kept_on_rebind(tmp_path):
    """token 上限按桌宠独立；换接口不丢，超出范围夹到允许区间。"""
    import chat_contract as cc

    p = tmp_path / "agent.json"
    cc.apply_pet_chat_profile("cat", "a", {
        "base_url": "https://x.invalid/v1", "model": "ma"}, p)
    cc.apply_pet_chat_profile("cat", "b", {
        "base_url": "https://x.invalid/v1", "model": "mb"}, p)

    cfg = cc.write_pet_max_tokens("cat", "a", 4096, p)
    assert cc.pet_max_tokens(cfg, "cat", "a") == 4096
    assert cc.pet_max_tokens(cfg, "cat", "b") == 512      # 未设仍用全局
    assert cc.pet_chat_override(cfg, "cat", "b").get("max_tokens") is None

    cfg = cc.apply_pet_chat_profile("cat", "a", {
        "base_url": "https://y.invalid/v1", "model": "m2"}, p)
    assert cc.pet_chat_override(cfg, "cat", "a")["max_tokens"] == 4096

    cfg = cc.write_pet_max_tokens("cat", "a", 10 ** 12, p)
    assert cc.pet_max_tokens(cfg, "cat", "a") == cc.MAX_CUSTOM_TOKENS
    cfg = cc.write_pet_max_tokens("cat", "a", 0, p)
    assert cc.pet_max_tokens(cfg, "cat", "a") == cc.MIN_MAX_TOKENS


def test_v050_pet_reply_chars_default_isolated_and_clamped(tmp_path):
    """回复字数上限按桌宠独立，默认 30；换接口不丢，超范围夹到 [10, 200]。"""
    import chat_contract as cc

    p = tmp_path / "agent.json"
    cfg = cc.load_agent_config(p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == cc.MAX_TEXT

    cc.apply_pet_chat_profile("cat", "a", {
        "base_url": "https://x.invalid/v1", "model": "ma"}, p)
    cfg = cc.write_pet_reply_chars("cat", "a", 60, p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == 60
    assert cc.pet_reply_chars(cfg, "cat", "b") == cc.MAX_TEXT  # 别只桌宠不受影响

    cfg = cc.apply_pet_chat_profile("cat", "a", {
        "base_url": "https://y.invalid/v1", "model": "m2"}, p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == 60           # 换接口不丢

    cfg = cc.write_pet_reply_chars("cat", "a", cc.MAX_TEXT_CUSTOM, p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == 10000   # 上限允许 1 万字
    cfg = cc.write_pet_reply_chars("cat", "a", 99999, p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == cc.MAX_TEXT_CUSTOM
    cfg = cc.write_pet_reply_chars("cat", "a", 1, p)
    assert cc.pet_reply_chars(cfg, "cat", "a") == cc.MIN_TEXT


def test_v035_env_override_and_bad_json(tmp_path, monkeypatch):
    p = tmp_path / "profiles.json"
    p.write_text("{bad", encoding="utf-8")
    monkeypatch.setenv("DESKTOP_PET_MODEL_PROFILES", str(p))
    assert mp.load_profiles() == {}
    mp.upsert_profile("a", {"base_url": "https://x.invalid", "model": "m"})
    assert mp.load_profiles()["a"]["model"] == "m"
    assert json.loads(p.read_text(encoding="utf-8"))["version"] == 1


def test_v035_blank_name_rejected(tmp_path):
    with pytest.raises(ValueError):
        mp.upsert_profile("  ", {"model": "m"}, tmp_path / "p.json")


def test_v035_key_falls_back_to_saved_ai_motion_key(monkeypatch):
    monkeypatch.setattr(ss, "_ai_motion_key", lambda cfg: "local-key")
    cfg = {"chat": {"key_env": "DESKTOP_PET_AI_MOTION_KEY"}}
    assert ss.resolve_key(cfg) == "local-key"
    assert ss.key_source(cfg) == "ai_motion"
    rep = ss.key_source_report(cfg)
    assert rep["ai_motion_key"] is True
    assert rep["source"] == "ai_motion"


def test_v035_thinking_disabled_only_for_declared_or_longcat():
    assert cp._thinking_disabled({}, "https://api.longcat.chat/openai/v1")
    assert cp._thinking_disabled({}, "https://tokenhub.tencentmaas.com/v1")
    assert cp._thinking_disabled({"thinking": "disabled"},
                                 "https://api.openai.com/v1")
    assert not cp._thinking_disabled({}, "https://api.openai.com/v1")


def test_v035_reasoning_only_stream_is_recognized():
    """推理模型先吐 reasoning_content 时，正文为空要能被识别出来。"""
    obj = {"choices": [{"delta": {"reasoning_content": "先想一下"}}]}
    assert cp._reasoning_of(obj) == "先想一下"
    assert cp._content_of(obj) == ""
    plain = {"choices": [{"delta": {"content": "你好"}}]}
    assert cp._reasoning_of(plain) == ""
    assert cp._content_of(plain) == "你好"


def test_v035_chat_panel_has_saved_selector_and_auto_apply():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    panel = src.split("class AIPanelDialog", 1)[1].split(
        "class AIModelButton", 1)[0]
    assert "self.chat_saved = QComboBox()" in panel
    assert "def _refresh_saved_profiles" in panel
    assert "def _apply_saved_profile" in panel
    assert "已选用配置：" in panel
    assert panel.index("已选用配置：") > panel.index("def _apply_saved_profile")
    assert "保存为配置…" in panel
    assert "删除配置" in panel
    assert "def _save_as_profile" in panel
    assert "def _delete_profile" in panel


def test_v035_model_interface_has_saved_selector():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    dlg = src.split("class _AIModelDialog", 1)[1].split(
        "def _toggle_key", 1)[0]
    assert "self.cb_profiles = QComboBox()" in dlg
    assert "self._refresh_profiles()" in dlg
    assert "def _apply_profile" in dlg
    assert "def _save_profile" in dlg
    assert "保存为配置…" in dlg
    assert "删除配置" in dlg
    assert "def _delete_profile" in dlg
    assert 'key_env=getattr(self, "_profile_key_env", self._base.key_env)' in src
    assert "def _show_key_env_hint" in dlg
