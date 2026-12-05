"""v0.5.0 GUI：记忆窗口新增只读「关系」页。离屏跑，不写用户目录。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402

import memory_ui  # noqa: E402
import chat_contract  # noqa: E402
import persona_editor_ui  # noqa: E402


def _no_user_config(monkeypatch):
    """开关读写只碰内存，不动真实 agent.json。"""
    cfg = {}

    def save(data):
        cfg.clear()
        cfg.update(data)
        return True

    monkeypatch.setattr(chat_contract, "load_agent_config", lambda: dict(cfg))
    monkeypatch.setattr(chat_contract, "save_agent_config", save)
    return cfg


def test_persona_editor_payloads(tmp_path, monkeypatch):
    monkeypatch.setattr(persona_editor_ui, "load_persona",
                        lambda *a, **k: {})
    layers = [
        {"trigger": "被追问", "expression": "更短", "break_condition": "被替答"},
        {"trigger": "被夸", "expression": "别过脸", "break_condition": "被抱住"},
    ]
    assert persona_editor_ui.save_layers(
        "demo", "idle", layers, root=tmp_path / "persona") is True
    data = (tmp_path / "persona" / "demo__idle.json").read_text(
        encoding="utf-8")
    assert "被追问" in data
    assert persona_editor_ui.save_layers(
        "demo", "idle", layers[:1], root=tmp_path / "persona") is False
    entries = [{"id": "rain", "trigger": ["雨"], "min_hearts": 2,
                "min_familiarity": 1, "fact": "怕雨", "sayable": "别淋雨",
                "unsayable": "旧事", "source": "observed"},
               {"id": "bad", "trigger": [], "fact": "非法"}]
    assert persona_editor_ui.save_lore_entries(
        "demo", "idle", entries, root=tmp_path / "lore") is True
    lore = (tmp_path / "lore" / "demo__idle.json").read_text(
        encoding="utf-8")
    assert "别淋雨" in lore and "非法" not in lore


def test_chat_worker_persists_remember(monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import chat_worker

    calls = []
    monkeypatch.setattr(chat_worker, "append_memory",
                        lambda key, text: calls.append((key, text)))
    # 三个 v0.5.0 开关全关也应落盘：这是模型显式给出的「记住…」
    worker = chat_worker.ChatWorker(
        {}, {}, {}, [{"role": "user", "content": "记住我喜欢毛线"}],
        sku="demo", stem="idle")
    worker._after_turn({"text": "记住啦", "remember": " 喜欢毛线 "})
    assert calls == [("demo--idle", "喜欢毛线")]
    worker._after_turn({"text": "嗯"})
    assert calls == [("demo--idle", "喜欢毛线")]


def test_memory_window_has_relation_tab(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files",
                        lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: {
        "hearts": {"owner": 2, "other::x": 0},
        "familiarity": {"owner": 3},
        "sources": {"owner": "code", "other::x": "user_explicit"},
        "known_lore": ["rain"],
    })
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"])
    try:
        assert win.tabs.count() == 2
        assert win.tabs.tabText(0) == "记忆"
        assert win.tabs.tabText(1) == "关系"
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 owner：2 心" in text
        assert "user_explicit" in text
        assert "已知对方故事 1 条" in text
    finally:
        win.close()


def test_memory_window_aggregates_episodes(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [
        {"text": "主人怕黑", "at": "2025-01-01T10:00:00"}])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [
        ("owner", "", tmp_path / "demo__idle__owner.json")])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [
        {"text": "主人喜欢猫", "at": "2025-01-02T10:00:00",
         "source": "observed"}])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        assert win.list_items.count() == 2
        texts = [win.list_items.item(i).text()
                 for i in range(win.list_items.count())]
        assert any("[长期]" in t and "主人怕黑" in t for t in texts)
        assert any("[摘要]" in t and "主人喜欢猫" in t for t in texts)
        # 搜索只保留命中项
        win.ed_search.setText("猫")
        assert win.list_items.count() == 1
        win.ed_search.clear()
        assert "长期 1" in win.status.text()
        assert "摘要 1" in win.status.text()
    finally:
        win.close()


def test_memory_window_switches_write_config(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    cfg = _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        win.chk_memory.setChecked(True)
        assert cfg["memory_autowrite"]["enabled"] is True
        win.spin_every.setValue(8)
        assert cfg["memory_autowrite"]["distill_every"] == 8
        win.chk_relation.setChecked(True)
        assert cfg["relation"]["enabled"] is True
        win.chk_persona.setChecked(True)
        assert cfg["persona_v5"]["enabled"] is True
    finally:
        win.close()


def test_memory_window_relation_is_read_only(tmp_path, monkeypatch):
    """关系页只能看，心数只能靠聊天涨；不提供任何手动改入口。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    data = {"hearts": {"owner": 2}, "familiarity": {"owner": 0},
            "sources": {"owner": "code"}, "known_lore": []}
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: data)
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        # 手动心数相关的控件与方法都不该再存在
        assert not hasattr(win, "spin_hearts")
        assert not hasattr(win, "cb_rel_target")
        assert not hasattr(win, "_fix_hearts")
        assert not hasattr(win, "_init_relations")
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 owner：2 心" in text
        btn_texts = [b.text() for b in win.findChildren(QPushButton)]
        assert "校正心数" not in btn_texts
        assert "初始化关系" not in btn_texts
    finally:
        win.close()


def test_memory_window_raw_rows_carry_affinity_badge(tmp_path, monkeypatch):
    """对话原文把每轮好感变化交给右侧徽标，不再塞进正文。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    monkeypatch.setattr(memory_ui, "raw_records", lambda *a, **k: [
        {"at": "2025-01-01T10:00:00", "user": "嗨", "reply": "嗯",
         "affinity": 1},
        {"at": "2025-01-01T10:01:00", "user": "哼", "reply": "……",
         "affinity": -1},
        {"at": "2025-01-01T10:02:00", "user": "旧", "reply": "记录"},
    ])
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        rows = [win.list_items.item(i) for i in range(3)]
        assert rows[0].data(memory_ui.DELTA_ROLE) == 1
        assert rows[1].data(memory_ui.DELTA_ROLE) == -1
        assert rows[2].data(memory_ui.DELTA_ROLE) == 0
        assert "好感" not in rows[0].text()
    finally:
        win.close()


def test_memory_window_reset_wipes_bottom_layer(tmp_path, monkeypatch):
    """重置要真的删到底层：记忆、原文、摘要、待蒸馏、关系、纪元、聊天记录。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "raw_records", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    rel = tmp_path / "demo__idle.json"
    rel.write_text("{}", encoding="utf-8")
    tier = tmp_path / "demo__idle.tier"
    tier.write_text('{"epoch": 3}', encoding="utf-8")
    monkeypatch.setattr(memory_ui, "relation_path", lambda *a, **k: rel)
    monkeypatch.setattr(memory_ui, "epoch_path", lambda *a, **k: tier)
    calls = {}

    def save_pending(rest, *a, **k):
        calls["pending"] = rest
        return True

    monkeypatch.setattr(memory_ui, "clear_memory",
                        lambda key: calls.setdefault("memory", key) or True)
    monkeypatch.setattr(memory_ui, "clear_episodes",
                        lambda sku, stem: calls.setdefault(
                            "episodes", (sku, stem)) and 0)
    monkeypatch.setattr(memory_ui, "clear_raw",
                        lambda scope: calls.setdefault("raw", scope) and 0)
    monkeypatch.setattr(memory_ui, "load_pending", lambda *a, **k: [
        {"scope": "demo__idle", "text": "x"}, {"scope": "other", "text": "y"}])
    monkeypatch.setattr(memory_ui, "rewrite_pending", save_pending)
    monkeypatch.setattr(memory_ui, "clear_history",
                        lambda key: calls.setdefault("history", key) or True)

    class _MB:
        StandardButton = memory_ui.QMessageBox.StandardButton

        @staticmethod
        def warning(*a, **k):
            return _MB.StandardButton.Yes

    monkeypatch.setattr(memory_ui, "QMessageBox", _MB)
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        win._reset()
        assert calls["memory"] == "demo--idle"
        assert calls["episodes"] == ("demo", "idle")
        assert calls["raw"] == "demo__idle"
        assert calls["history"] == "demo--idle"
        assert calls["pending"] == [{"scope": "other", "text": "y"}]
        assert not rel.exists()
        assert not tier.exists()
        assert "已重置" in win.status.text()
        assert "无法找回" in win.status.text()
    finally:
        win.close()
