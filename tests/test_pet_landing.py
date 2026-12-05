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