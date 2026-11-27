"""v0.3.6：窗口可调节——主窗最小尺寸、对话框最小尺寸 / 缩放柄 / 滚动。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _src(name: str) -> str:
    return (ROOT / "desktop_pet" / name).read_text(encoding="utf-8")


def test_v036_main_window_has_minimum_size():
    src = _src("ui_app.py")
    assert "self.setMinimumSize(860, 540)" in src


def test_v036_settings_not_fixed_width_and_scrolls():
    src = _src("ui_app.py")
    assert "dlg.setFixedWidth(420)" not in src
    assert "dlg.setMinimumSize(500, 420)" in src
    assert "dlg.setSizeGripEnabled(True)" in src
    settings = src.split("def _make_settings_dialog", 1)[1].split(
        "def _make_", 1)[0]
    assert "QScrollArea()" in settings
    assert "scroll.setWidget(inner)" in settings


def test_v036_dialogs_have_minimum_and_grip():
    src = _src("ui_app.py")
    for needle in ("self.setMinimumSize(520, 520)",
                   "self.setMinimumSize(600, 440)",
                   "self.setMinimumSize(500, 420)"):
        assert needle in src
    assert src.count("self.setSizeGripEnabled(True)") >= 3
    for name in ("action_dialog.py", "new_sku_wizard.py", "upgrade_wizard.py"):
        text = _src(name)
        assert "self.setSizeGripEnabled(True)" in text
        assert "self.setMinimumSize(" in text


def test_v036_space_and_trash_clamped_to_screen():
    src = _src("ui_app.py")
    assert "self.resize(min(1000, g.width() - 40), min(720, g.height() - 60))" in src
    assert src.count("self.setMinimumSize(640, 480)") >= 2
