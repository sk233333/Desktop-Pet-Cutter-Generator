"""v0.3.7：对话入口可见——桌宠空间卡片、空间头部、桌宠本体/右键。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _src(name: str) -> str:
    return (ROOT / "desktop_pet" / name).read_text(encoding="utf-8")


def test_v037_space_card_has_chat_button():
    src = _src("ui_app.py")
    assert 'QPushButton("和它说话…")' in src
    assert "def _chat_one(self" in src
    assert "pet._chat_prompt()" in src
    assert "if not getattr(pet, \"chat_enabled\", False):" in src


def test_v037_space_header_has_ai_chat_entry():
    src = _src("ui_app.py")
    assert 'QPushButton("AI 对话")' in src
    assert "self.btn_ai_chat.clicked.connect(self.owner._open_ai_panel)" in src
    assert "点「和它说话」直接聊天" in src


def test_v037_pet_window_has_menu_chat_entry():
    src = _src("pet_window.py")
    assert 'menu.addAction("AI 对话…")' in src
    assert "AI 对话…（未启用）" in src
    # 本体上的悬浮按钮已移除，只保留右键菜单入口
    assert 'QPushButton("AI 对话", self)' not in src
    assert "def _place_chat_btn" not in src
