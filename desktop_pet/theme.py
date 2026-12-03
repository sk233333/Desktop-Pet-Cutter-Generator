#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全局设计令牌：颜色、圆角、间距与基础样式。

所有窗口共用这一份；新控件只写 objectName，不再各自拼颜色。
只定义新增组件选择器（#primary / #ghost / #stepActive 等），
不覆盖既有窗口自己的 QSS，避免一次性改动过多布局。
"""

from __future__ import annotations

COLORS = {
    "bg": "#fbfeff",
    "panel": "#ffffff",
    "panel_soft": "#f7fbff",
    "text": "#3e4a5c",
    "text_soft": "#58708a",
    "muted": "#8d99a8",
    "line": "#e6eef9",
    "line_soft": "#eaf1fb",
    "primary": "#62cdb8",
    "primary_dark": "#2f9c88",
    "primary_soft": "#eaf9f4",
    "warm": "#ffb057",
    "warm_soft": "#fff8e6",
    "danger": "#d9534a",
    "danger_soft": "#fff7f6",
    "info": "#3b8fd4",
    "info_soft": "#eef8ff",
    "success": "#2e7d32",
    "success_soft": "#eefaf1",
}

RADIUS = {"card": 22, "button": 14, "input": 12}
SPACE = {"page": 20, "card": 16, "gap": 10}

_QSS_TEMPLATE = """
QToolTip {
    background: @panel@;
    color: @text@;
    border: 1px solid @line@;
    border-radius: 8px;
    padding: 6px 9px;
}
QMenu {
    background: @panel@;
    border: 1px solid @line_soft@;
    border-radius: 12px;
    padding: 6px;
}
QMenu::item {
    padding: 6px 18px;
    border-radius: 8px;
    color: @text@;
}
QMenu::item:selected {
    background: @primary_soft@;
    color: @primary_dark@;
}
QMenu::separator {
    height: 1px;
    background: @line_soft@;
    margin: 5px 8px;
}
QMessageBox {
    background: @panel@;
}
QMessageBox QLabel {
    color: @text@;
    font-size: 13px;
}
QDialog#appDialog {
    background: @panel@;
}
QLabel#dialogTitle {
    font-size: 20px;
    font-weight: 800;
    color: @text@;
}
QLabel#dialogSub {
    color: @muted@;
    font-size: 12px;
}
QPushButton#primary {
    background: @warm@;
    color: @panel@;
    border: 2px solid #f29a3f;
    border-radius: 16px;
    padding: 8px 18px;
    font-weight: 700;
}
QPushButton#primary:hover {
    background: #ffa445;
    border-color: #e98c2f;
}
QPushButton#primary:pressed {
    background: #f79736;
}
QPushButton#primary:disabled {
    background: #ffe2c2;
    border-color: #ffd4a8;
    color: #fffaf2;
}
QPushButton#ghost {
    background: @panel@;
    color: #4a5568;
    border: 2px solid #e3ecf9;
    border-radius: 16px;
    padding: 8px 16px;
    font-weight: 600;
}
QPushButton#ghost:hover {
    background: #f3fbff;
    border-color: #b9ddf6;
}
QPushButton#ghost:pressed {
    background: #e8f5ff;
    border-color: #a6d1ef;
}
QPushButton#ghost:disabled {
    color: #b9c2d0;
    background: #f8fafd;
    border-color: #eef2f8;
}
QPushButton#danger {
    background: @danger_soft@;
    color: @danger@;
    border: 2px solid #f8dad6;
    border-radius: 16px;
    padding: 8px 16px;
    font-weight: 700;
}
QPushButton#danger:hover {
    background: #fdecea;
    border-color: #eaada7;
}
QFrame#card {
    background: @panel@;
    border: 1px solid @line@;
    border-radius: 22px;
}
QLabel#stepIdle {
    color: @muted@;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 3px 12px;
    font-size: 12px;
}
QLabel#stepActive {
    color: @primary_dark@;
    background: @primary_soft@;
    border: 1px solid #cbece5;
    border-radius: 10px;
    padding: 3px 12px;
    font-size: 12px;
    font-weight: 700;
}
QLabel#stepDone {
    color: @primary_dark@;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 3px 12px;
    font-size: 12px;
}
QLabel#stepGap {
    color: @line@;
    font-size: 12px;
}
QLabel#emptyTitle {
    color: @text@;
    font-size: 16px;
    font-weight: 700;
}
QLabel#emptyDesc {
    color: @muted@;
    font-size: 12px;
}
"""


def qss() -> str:
    out = _QSS_TEMPLATE
    for key, value in COLORS.items():
        out = out.replace(f"@{key}@", value)
    return out


def apply(app) -> None:
    """在 QApplication 上挂一次全局样式；窗口自己的 QSS 仍然优先。"""
    if app is not None:
        app.setStyleSheet(qss())
