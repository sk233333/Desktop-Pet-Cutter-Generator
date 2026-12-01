"""v0.5.0 GUI：记忆窗口新增只读「关系」页。离屏跑，不写用户目录。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

import memory_ui  # noqa: E402
import persona_editor_ui  # noqa: E402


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


def test_memory_window_has_relation_tab(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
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
