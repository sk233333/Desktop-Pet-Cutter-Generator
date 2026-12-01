"""v0.3.10：按 SKU 绑定接口 / 多 Agent 扇出入口 / 表情中间帧入口。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_contract as cc  # noqa: E402
import chat_provider as cp  # noqa: E402


def _src(name: str) -> str:
    return (ROOT / "desktop_pet" / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 按 SKU 绑定
def test_apply_sku_chat_profile_keeps_persona_and_global(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({
        "chat": {"enabled": True, "base_url": "https://global/v1",
                 "model": "global-model", "key_env": "GLOBAL_KEY"},
        "skus": {"cat": {"name": "小灰", "persona": "话少", "style": "短"},
                 "dog": {"persona": "狗"}},
    }), encoding="utf-8")

    cc.apply_sku_chat_profile("cat", {
        "base_url": "https://cat/v1", "model": "cat-model",
        "key_env": "CAT_KEY", "provider": "p2"}, p)

    cfg = cc.load_agent_config(p)
    assert cfg["skus"]["cat"] == {
        "name": "小灰", "persona": "话少", "style": "短",
        "chat": {"base_url": "https://cat/v1", "model": "cat-model",
                 "key_env": "CAT_KEY", "provider": "p2"}}
    assert cfg["skus"]["dog"] == {"persona": "狗"}
    assert cfg["chat"]["base_url"] == "https://global/v1"
    assert cc.sku_chat_override(cfg, "cat")["model"] == "cat-model"
    assert cc.sku_chat_override(cfg, "dog") == {}

    cc.clear_sku_chat_profile("cat", p)
    cfg = cc.load_agent_config(p)
    assert "chat" not in cfg["skus"]["cat"]
    assert cfg["skus"]["cat"]["persona"] == "话少"


def test_apply_sku_chat_profile_rejects_incomplete(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text("{}", encoding="utf-8")
    try:
        cc.apply_sku_chat_profile("cat", {"base_url": "https://x/v1"}, p)
    except ValueError as exc:
        assert "base_url" in str(exc)
    else:
        raise AssertionError("缺少 model 时必须拒绝")


def test_pet_chat_profile_is_isolated_per_stem(tmp_path):
    """同一 SKU 里两只桌宠的接口绑定互不影响，清除只清自己。"""
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"chat": {"base_url": "https://g/v1",
                                      "model": "global"}}), encoding="utf-8")

    cc.apply_pet_chat_profile(
        "cat", "a", {"base_url": "https://a/v1", "model": "ma"}, p)
    cc.apply_pet_chat_profile(
        "cat", "b", {"base_url": "https://b/v1", "model": "mb"}, p)

    cfg = cc.load_agent_config(p)
    assert cc.pet_chat_override(cfg, "cat", "a")["model"] == "ma"
    assert cc.pet_chat_override(cfg, "cat", "b")["model"] == "mb"
    assert cc.pet_chat_override(cfg, "cat", "c") == {}      # 没绑就走全局

    cc.clear_pet_chat_profile("cat", "a", p)
    cfg = cc.load_agent_config(p)
    assert cc.pet_chat_override(cfg, "cat", "a") == {}
    assert cc.pet_chat_override(cfg, "cat", "b")["model"] == "mb"
    assert cfg["skus"]["cat"]["pets"]["b"]["chat"]["model"] == "mb"


def test_pet_search_merges_with_sku_binding_and_can_be_removed(tmp_path):
    """只给单只桌宠写 search 时，仍继承 SKU 级接口；关掉后覆盖消失。"""
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"chat": {"base_url": "https://g/v1",
                                      "model": "global"}}), encoding="utf-8")
    cc.apply_sku_chat_profile(
        "cat", {"base_url": "https://cat/v1", "model": "mc"}, p)

    cc.write_pet_search("cat", "a", True, p)
    cfg = cc.load_agent_config(p)
    ov = cc.pet_chat_override(cfg, "cat", "a")
    assert ov["search"] is True
    assert ov["base_url"] == "https://cat/v1" and ov["model"] == "mc"

    cc.write_pet_search("cat", "a", False, p)
    cfg = cc.load_agent_config(p)
    assert cc.pet_chat_override(cfg, "cat", "a")["search"] is False
    assert cc.pet_chat_override(cfg, "cat", "a")["model"] == "mc"


class _Resp:
    def __init__(self, lines):
        self._lines = [line.encode("utf-8") for line in lines]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._lines)


def _cfg_with_sku(**override):
    return {
        "chat": {"enabled": True, "base_url": "https://global.invalid/v1",
                 "model": "global-model", "key_env": "G_KEY",
                 "timeout_ms": 1000, "max_tokens": 8,
                 "json_mode": "object"},
        "provider": "p",
        "profiles": {"p": {"surface": "openai_chat", "stream": "delta",
                           "auth": "bearer"}},
        "skus": {"cat": {"chat": override}},
    }


def test_stream_chat_uses_sku_override(monkeypatch):
    monkeypatch.setenv("CAT_KEY", "dummy")
    captured = {}

    def fake(req, timeout=None):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp(['data: {"choices":[{"delta":{"content":"hi"}}]}',
                      "data: [DONE]"])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    cfg = _cfg_with_sku(base_url="https://cat.invalid/v1",
                        model="cat-model", key_env="CAT_KEY",
                        provider="p")
    text = "".join(cp.stream_chat(cfg, "sys", [{"role": "user", "content": "hi"}],
                                  sku="cat"))
    assert text == "hi"
    assert captured["url"].startswith("https://cat.invalid/v1")
    assert captured["body"]["model"] == "cat-model"


def test_stream_chat_global_fallback_without_sku_override(monkeypatch):
    monkeypatch.setenv("G_KEY", "dummy")
    captured = {}
    def fake(req, timeout=None):
        captured["url"] = req.full_url
        return _Resp(['data: {"choices":[{"delta":{"content":"ok"}}]}',
                      "data: [DONE]"])

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    cfg = _cfg_with_sku()
    text = "".join(cp.stream_chat(cfg, "sys", [], sku="dog"))
    assert text == "ok"
    assert captured["url"].startswith("https://global.invalid/v1")


# ---------------------------------------------------------------- 中间帧
def test_build_expr_changeset_makes_frames_and_slot():
    from expr_frames_build import build_expr_changeset

    start = np.zeros((8, 8, 4), np.uint8)
    start[..., 3] = 10
    end = np.full((8, 8, 4), 200, np.uint8)
    item = {"stem": "pet", "expr_frames": {"joy": [{"file": "old.png",
                                                    "hold_ms": 50}]}}

    cs, slot = build_expr_changeset(
        sku="custom", stem="pet", state="sad", item_index=2, item=item,
        start=start, end=end, count=3, hold_ms=99)

    assert set(cs.files) == {"pet_sad_f0.png", "pet_sad_f1.png",
                             "pet_sad_f2.png"}
    assert slot["joy"] == [{"file": "old.png", "hold_ms": 50}]
    assert [r["file"] for r in slot["sad"]] == [
        "pet_sad_f0.png", "pet_sad_f1.png", "pet_sad_f2.png"]
    assert all(r["hold_ms"] == 99 for r in slot["sad"])
    assert cs.manifest_patch == {"items/2/expr_frames": slot}
    png = cv2.imdecode(np.frombuffer(cs.files["pet_sad_f1.png"], np.uint8),
                       cv2.IMREAD_UNCHANGED)
    assert png.shape == (8, 8, 4)


def test_build_expr_changeset_respects_frame_budget():
    from expr_frames_build import build_expr_changeset

    big = np.zeros((700, 700, 4), np.uint8)   # 700*700*4 = 1.96MB > 1.5MB
    try:
        build_expr_changeset(
            sku="custom", stem="pet", state="joy", item_index=0, item={},
            start=big, end=big, count=2, hold_ms=100)
    except ValueError as exc:
        assert "预算" in str(exc)
    else:
        raise AssertionError("超过帧预算时必须拒绝")


# ---------------------------------------------------------------- 用量 / 高级参数
def test_usage_is_recorded_for_ask_pet_and_fanout():
    pet = _src("pet_window.py")
    assert "record_usage(cfg, \"chat\", question, answer)" in pet
    fan = _src("multi_agent_ui.py")
    assert 'record_usage(agent["cfg"], "multi_agent", prompt, text)' in fan


def test_advanced_ui_covers_retry_timeout_and_agent():
    app = _src("ui_app.py")
    for needle in ('self.sp_retry = QSpinBox()',
                   'self.sp_timeout = QSpinBox()',
                   'self.sp_steps = QSpinBox()',
                   'agent.pop("command", None)',
                   'def _save_advanced(self):'):
        assert needle in app
    assert 'chat["retry"]' in app
    assert 'chat["timeout_ms"]' in app


def test_fanout_has_progress_and_cancel():
    ui = _src("multi_agent_ui.py")
    assert "step = pyqtSignal(int, str)" in ui
    assert "self.step.emit(index, agent[\"name\"])" in ui
    assert "def cancel(self):" in ui
    assert "def _selected_agents(self)" in ui
    assert "def _fill_agents(self)" in ui


def test_history_has_search_and_export():
    ui = _src("chat_history_ui.py")
    assert "def _apply_filter(self):" in ui
    assert "def _export(self):" in ui
    assert 'QFileDialog.getSaveFileName(' in ui
    assert 'self.ed_search.textChanged.connect(self._apply_filter)' in ui


def test_smile_geometry_falls_back_to_joy_overlay():
    pet = _src("pet_window.py")
    assert 'if "joy" not in out and getattr(self, "_smile", None) is not None:' in pet
    assert 'out["joy"] = self._smile' in pet


# ---------------------------------------------------------------- 入口接线
def test_fanout_ui_is_wired_to_aipanel():
    app = _src("ui_app.py")
    assert '("多 Agent 扇出…", self._open_fanout)' not in app
    assert "def _open_multi_agent(self):" in app
    assert "MultiAgentDialog(self).exec()" in app
    ui = _src("multi_agent_ui.py")
    assert "class FanOutWorker(QThread)" in ui
    assert "fan_out(prompts, runner" in ui
    assert "debate_gate(reports)" in ui
    assert "def build_agents(" in ui


def test_expr_frames_entry_is_wired():
    app = _src("ui_app.py")
    assert '("表情中间帧…", self._open_expr_frames)' not in app
    assert "def _open_expr_frames(self):" in app
    assert "ExprFramesDialog(self, target).exec()" in app
    ui = _src("expr_frames_ui.py")
    assert "build_expr_changeset(" in ui
    assert "upgrade_core.commit_changes(info, changeset)" in ui
