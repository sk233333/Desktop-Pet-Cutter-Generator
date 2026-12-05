"""关闭落地回弹后必须原地停住：松手不再遗留任何窗口位移。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytest.importorskip(
    "PyQt6",
    reason="本文件需要 QApplication；CI 五包按设计不装 PyQt6，整体 skip",
)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop_pet"))

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import pet_window  # noqa: E402


class _FakeWin:
    """只提供 _step_physics / mouseReleaseEvent 会碰到的属性。"""

    def __init__(self):
        self.drag = None
        self._wayland = False
        self.land_enabled = False
        self.vel = [520.0, 380.0]
        self._press_moved = True
        self._sys_moving = False
        self._press_global = None
        self._last_global = None
        self.moves = []

    def move(self, x, y):
        self.moves.append((x, y))

    def x(self):
        return 100

    def y(self):
        return 80

    def width(self):
        return 120

    def height(self):
        return 160

    def _ground(self, _g):
        return 1000

    def update(self):
        pass


class _ReleaseEvent:
    def button(self):
        return Qt.MouseButton.LeftButton


def test_landing_off_drops_residual_velocity():
    """落地回弹关闭时，物理步进必须清零速度且不移动窗口。"""
    _ = QApplication.instance() or QApplication([])
    w = _FakeWin()
    pet_window.PetWindow._step_physics(w, 1 / 60)
    assert w.vel == [0.0, 0.0]
    assert w.moves == []


def test_release_with_landing_off_clears_velocity():
    """松手即停：关闭落地回弹后不再走甩动惯性。"""
    _ = QApplication.instance() or QApplication([])
    w = _FakeWin()
    pet_window.PetWindow.mouseReleaseEvent(w, _ReleaseEvent())
    assert w.vel == [0.0, 0.0]


def test_release_with_landing_on_keeps_inertia():
    """开启落地回弹时仍保留甩动速度，只是限幅。"""
    _ = QApplication.instance() or QApplication([])
    w = _FakeWin()
    w.land_enabled = True
    w.vel = [2400.0, -2000.0]
    pet_window.PetWindow.mouseReleaseEvent(w, _ReleaseEvent())
    assert w.vel == [1600.0, -1600.0]


class _FakeApp:
    """替身 QApplication：只提供置顶检查会用到的两个入口。"""

    @staticmethod
    def instance():
        return _FakeApp()

    def activePopupWidget(self):
        return None

    def activeModalWidget(self):
        return None


class _TopHelper:
    def __init__(self, visible=True):
        self.visible = visible
        self.raised = 0

    def isVisible(self):
        return self.visible

    def raise_(self):
        self.raised += 1


class _TopStub:
    """只提供 _assert_topmost 会碰到的属性。"""

    def __init__(self, visible=True, minimized=False):
        self.visible = visible
        self.minimized = minimized
        self.raised = 0
        self._bubble_lbl = _TopHelper()
        self._token_lbl = _TopHelper()
        self._composer = _TopHelper(visible=False)

    def isVisible(self):
        return self.visible

    def isMinimized(self):
        return self.minimized

    def winId(self):
        return 0

    def raise_(self):
        self.raised += 1


def test_topmost_guard_reraises_pet_and_visible_popups(monkeypatch):
    """被普通窗口盖住时把宠物抬回最上层，自己的气泡跟着抬，隐藏的输入框不抬。"""
    monkeypatch.setattr(pet_window, "QApplication", _FakeApp)
    monkeypatch.setattr(pet_window.sys, "platform", "linux")
    w = _TopStub()
    pet_window.PetWindow._assert_topmost(w)
    assert w.raised == 1
    assert w._bubble_lbl.raised == 1
    assert w._token_lbl.raised == 1
    assert w._composer.raised == 0


def test_topmost_guard_skips_hidden_or_minimized(monkeypatch):
    monkeypatch.setattr(pet_window, "QApplication", _FakeApp)
    monkeypatch.setattr(pet_window.sys, "platform", "linux")
    for w in (_TopStub(visible=False), _TopStub(minimized=True)):
        pet_window.PetWindow._assert_topmost(w)
        assert w.raised == 0
        assert w._bubble_lbl.raised == 0


def test_topmost_guard_respects_open_popup(monkeypatch):
    """右键菜单 / 下拉框打开时不抢层级，别把正在点的菜单盖住。"""

    class _AppWithPopup(_FakeApp):
        @staticmethod
        def instance():
            return _AppWithPopup()

        def activePopupWidget(self):
            return object()

    monkeypatch.setattr(pet_window, "QApplication", _AppWithPopup)
    monkeypatch.setattr(pet_window.sys, "platform", "linux")
    w = _TopStub()
    pet_window.PetWindow._assert_topmost(w)
    assert w.raised == 0
    assert w._bubble_lbl.raised == 0


def test_win32_keep_topmost_noop_off_windows(monkeypatch):
    monkeypatch.setattr(pet_window.sys, "platform", "linux")
    assert pet_window.win32_keep_topmost(12345) is False