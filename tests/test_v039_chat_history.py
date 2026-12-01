"""v0.3.9：聊天记录——本地按 SKU 存储 + 只读浏览窗口。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_history_store as store  # noqa: E402


def _src(name: str) -> str:
    return (ROOT / "desktop_pet" / name).read_text(encoding="utf-8")


def test_append_load_and_clear_roundtrip(tmp_path):
    assert store.append_turn("cat", "你好", "喵～", root=tmp_path, now=0)
    assert store.append_turn("cat", "在吗", "在", root=tmp_path, now=60)
    turns = store.load_turns("cat", tmp_path)
    assert [t["user"] for t in turns] == ["你好", "在吗"]
    assert [t["assistant"] for t in turns] == ["喵～", "在"]
    assert turns[0]["at"].startswith("1970-01-01")
    if os.name == "posix":
        assert (tmp_path / "cat.json").stat().st_mode & 0o777 == 0o600
    assert store.list_skus(tmp_path) == ["cat"]
    assert store.clear_history("cat", tmp_path)
    assert store.load_turns("cat", tmp_path) == []
    assert not store.clear_history("cat", tmp_path)


def test_append_keeps_recent_turns_only(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "MAX_TURNS", 3)
    for i in range(5):
        store.append_turn("cat", f"u{i}", f"a{i}", root=tmp_path)
    turns = store.load_turns("cat", tmp_path)
    assert [t["user"] for t in turns] == ["u2", "u3", "u4"]


def test_bad_input_and_bad_sku_are_noops(tmp_path):
    assert not store.append_turn("cat", "", "", root=tmp_path)
    assert not store.append_turn("../escape", "x", "y", root=tmp_path)
    p = tmp_path / "cat.json"
    p.write_text("{not json", encoding="utf-8")
    assert store.load_turns("cat", tmp_path) == []
    assert store.append_turn("cat", "u", "a", root=tmp_path)
    assert [t["user"] for t in store.load_turns("cat", tmp_path)] == ["u"]


def test_chat_worker_persists_turn():
    src = _src("chat_worker.py")
    assert "from .chat_history_store import append_turn, pet_key" in src
    assert "append_turn(pet_key(self.sku, self.stem), user" in src


def test_save_turn_uses_module_level_imports_only():
    """launch.py 平铺运行时，方法内的相对导入会抛 ImportError 导致不落盘。"""
    src = _src("chat_worker.py")
    body = src.split("def _save_turn", 1)[1].split("def run", 1)[0]
    assert "from ." not in body
    assert "from chat_history_store" not in body


def test_history_windows_are_wired():
    ui = _src("chat_history_ui.py")
    assert "class ChatHistoryWindow(QWidget)" in ui
    assert "def show_sku(self" in ui
    assert "clear_history(sku)" in ui
    assert "QListWidget()" in ui
    assert 'QPushButton("删除选中")' in ui
    assert "delete_turns(sku, picked)" in ui
    app = _src("ui_app.py")
    assert '("聊天记录…", self._open_history)' not in app
    assert "def _open_chat_history(self" in app
    pet = _src("pet_window.py")
    assert 'menu.addAction("聊天记录…")' in pet
    assert "def _open_chat_history(self)" in pet


def test_pet_card_has_corner_ai_menu():
    """每张卡片右上角 AI 按钮：已保存接口 / 人设 / 聊天记录。"""
    app = _src("ui_app.py")
    assert 'QPushButton("AI", card)' in app
    assert "def _ai_menu(self" in app
    assert 'sub = menu.addMenu("接口 / 模型")' in app
    assert "def _pick_chat_profile(self" in app
    assert "apply_pet_chat_profile(sku, stem, entry)" in app
    assert "pet_chat_override(cfg, sku, stem)" in app
    assert "clear_pet_chat_profile(sku, stem)" in app
    assert 'menu.addAction("人设…")' in app
    assert 'menu.addAction("聊天记录…")' in app
    assert "self._persona_one(out_dir, item)" in app
    assert "self.owner._open_chat_history(pet_key(sku, stem))" in app


def test_delete_turns_removes_only_selected(tmp_path):
    import chat_history_store as store

    store.append_turn("cat", "一", "1", root=tmp_path, now=100)
    store.append_turn("cat", "二", "2", root=tmp_path, now=200)
    store.append_turn("cat", "三", "3", root=tmp_path, now=300)
    assert [t["user"] for t in store.load_turns("cat", tmp_path)] == [
        "一", "二", "三"]

    assert store.delete_turns("cat", [1], tmp_path) is True
    assert [t["user"] for t in store.load_turns("cat", tmp_path)] == ["一", "三"]

    assert store.delete_turns("cat", [0, 1], tmp_path) is True
    assert store.load_turns("cat", tmp_path) == []
    assert store.history_path("cat", tmp_path).exists() is False


def test_history_and_memory_are_isolated_per_pet(tmp_path):
    import chat_history_store as store
    from memory_store import append_memory, load_memory, pet_key

    a, b = pet_key("cat", "a"), pet_key("cat", "b")
    assert a == "cat--a" and b == "cat--b" and a != b

    store.append_turn(a, "问A", "答A", root=tmp_path, now=1)
    store.append_turn(b, "问B", "答B", root=tmp_path, now=2)
    assert [t["user"] for t in store.load_turns(a, tmp_path)] == ["问A"]
    assert [t["user"] for t in store.load_turns(b, tmp_path)] == ["问B"]

    append_memory(a, "只记住A", root=tmp_path, now=1)
    append_memory(b, "只记住B", root=tmp_path, now=2)
    assert [m["text"] for m in load_memory(a, tmp_path)] == ["只记住A"]
    assert [m["text"] for m in load_memory(b, tmp_path)] == ["只记住B"]
