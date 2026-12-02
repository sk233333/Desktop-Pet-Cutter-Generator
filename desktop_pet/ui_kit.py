#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""少量共用控件：按钮、步骤条、对话窗基类。

样式全部来自 ``theme.qss()`` 的 objectName 规则；这里不写颜色。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

try:
    from . import theme  # noqa: F401  （只为了确保包内导入时不缺模块）
except ImportError:
    import theme  # noqa: F401


class _NamedButton(QPushButton):
    _name = "primary"

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName(self._name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(32)


class PrimaryButton(_NamedButton):
    _name = "primary"


class GhostButton(_NamedButton):
    _name = "ghost"


class DangerButton(_NamedButton):
    _name = "danger"


class StepBar(QWidget):
    """三段步骤条：已完成为 ``done``，当前为 ``active``，未到为 ``idle``。"""

    def __init__(self, steps=("选图", "框主体", "生成"), parent=None):
        super().__init__(parent)
        self._labels: list[QLabel] = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        names = tuple(steps) or ("选图", "框主体", "生成")
        for i, name in enumerate(names):
            lab = QLabel(f"{i + 1}  {name}")
            lab.setObjectName("stepIdle")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._labels.append(lab)
            lay.addWidget(lab)
            if i < len(names) - 1:
                gap = QLabel("—")
                gap.setObjectName("stepGap")
                lay.addWidget(gap)
        lay.addStretch(1)
        self._current = 0
        self.set_step(0)

    @property
    def current(self) -> int:
        return self._current

    def set_step(self, index: int) -> None:
        value = max(0, min(len(self._labels), int(index)))
        self._current = value
        for i, lab in enumerate(self._labels):
            if i < value:
                state = "stepDone"
            elif i == value:
                state = "stepActive"
            else:
                state = "stepIdle"
            lab.setObjectName(state)
            lab.style().unpolish(lab)
            lab.style().polish(lab)


class AppDialog(QDialog):
    """统一留白与标题的对话框；正文和按钮由调用侧往里放。"""

    def __init__(self, parent=None, title: str = "", subtitle: str = "",
                 width: int = 560):
        super().__init__(parent)
        self.setObjectName("appDialog")
        self.setModal(True)
        self.setMinimumWidth(max(360, min(int(width), 760)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        if title:
            head = QLabel(title)
            head.setObjectName("dialogTitle")
            lay.addWidget(head)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("dialogSub")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        lay.addLayout(self.body, 1)
        self.buttons = QHBoxLayout()
        self.buttons.addStretch(1)
        lay.addLayout(self.buttons)

    def add_widget(self, widget) -> None:
        self.body.addWidget(widget)

    def add_button(self, button: QPushButton, default: bool = False):
        self.buttons.addWidget(button)
        if default:
            button.setDefault(True)
            button.clicked.connect(self.accept)
        return button
