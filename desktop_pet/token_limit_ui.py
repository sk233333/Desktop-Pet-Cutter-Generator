#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""token 上限选择：常用档位 + 自定义，开会窗口与桌宠空间共用。

档位取主流模型常见的输出上限；自定义可填任意正整数，只做防溢出处理，
保证 UI 取到的值永远是合法整数，不会把非法值写进配置。
"""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                             QHBoxLayout, QLabel, QSpinBox, QVBoxLayout,
                             QWidget)

try:
    from .chat_contract import (MAX_CUSTOM_TOKENS, MIN_MAX_TOKENS,
                                NORMAL_MAX_TOKENS, TOKEN_PRESETS,
                                clamp_max_tokens)
except ImportError:
    from chat_contract import (MAX_CUSTOM_TOKENS, MIN_MAX_TOKENS,
                               NORMAL_MAX_TOKENS, TOKEN_PRESETS,
                               clamp_max_tokens)


class TokenLimitPicker(QWidget):
    """档位下拉 + 自定义数值；value() 永远返回合法正整数。"""

    changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.combo = QComboBox()
        for n in TOKEN_PRESETS:
            self.combo.addItem(str(n), n)
        self.combo.addItem("自定义…", 0)
        self.combo.setToolTip("常用档位；需要别的值选「自定义…」")
        self.spin = QSpinBox()
        self.spin.setRange(MIN_MAX_TOKENS, MAX_CUSTOM_TOKENS)
        self.spin.setSingleStep(1024)
        self.spin.setValue(NORMAL_MAX_TOKENS)
        self.spin.setToolTip("可填任意正整数；越大越慢、越贵，实际以模型支持为准")
        self.spin.setVisible(False)
        lay.addWidget(self.combo)
        lay.addWidget(self.spin)
        self.combo.currentIndexChanged.connect(self._sync)
        self.spin.valueChanged.connect(self._emit)
        self.set_value(NORMAL_MAX_TOKENS)

    def _emit(self):
        self.changed.emit(self.value())

    def _sync(self, _index=0):
        self.spin.setVisible(self.combo.currentData() == 0)
        self._emit()

    def value(self) -> int:
        preset = self.combo.currentData()
        if preset:
            return int(preset)
        return clamp_max_tokens(self.spin.value())

    def set_value(self, value):
        value = clamp_max_tokens(value)
        if value in TOKEN_PRESETS:
            self.combo.setCurrentIndex(TOKEN_PRESETS.index(value))
        else:
            self.combo.setCurrentIndex(self.combo.count() - 1)
            self.spin.setValue(value)
        self._sync()


class TokenLimitDialog(QDialog):
    """带档位 + 自定义的 token 上限弹窗。"""

    def __init__(self, parent=None, title: str = "限制 Token",
                 current: int = NORMAL_MAX_TOKENS, hint: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        if hint:
            tip = QLabel(hint)
            tip.setWordWrap(True)
            lay.addWidget(tip)
        row = QHBoxLayout()
        row.addWidget(QLabel("单次上限"))
        self.picker = TokenLimitPicker(self)
        row.addWidget(self.picker, 1)
        lay.addLayout(row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.picker.set_value(current)

    def value(self) -> int:
        return self.picker.value()

    @classmethod
    def ask(cls, parent, title: str, current: int, hint: str = ""):
        """返回 (value, ok)；取消时 ok=False，调用方不要写配置。"""
        dlg = cls(parent, title, current, hint)
        ok = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.value(), ok
