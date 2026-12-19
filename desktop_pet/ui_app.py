#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PyQt6 单窗口操作界面：选图 -> 框取 -> 选点 -> 预览 -> 多边形眼眶 -> 多边形发缕 -> 生成 -> 桌宠。

所有交互都在一个窗口里完成（图片缩放/拖动、拖框、左右键标点、四联预览切换），
不再弹 matplotlib 窗口。

单独运行：
    python3 desktop_pet/ui_app.py
从 launch.py 进入：
    python3 desktop_pet/launch.py --ui
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")  # UI 不用 pyplot，避免抢 Tk 后端

import cv2
import numpy as np
from PIL import Image

from PyQt6.QtCore import (QEvent, QEventLoop, QLineF, QPointF, QRectF, QSize,
                          QSettings, Qt, QThread, QTimer, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QFont, QIcon, QImage, QKeySequence,
                         QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                         QPolygonF, QShortcut, QTextCursor)
from PyQt6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication,
                             QCheckBox,
                             QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                             QFrame, QGridLayout, QGraphicsItem, QGraphicsScene,
                             QGraphicsSimpleTextItem, QGraphicsView, QGroupBox,
                             QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit,
                             QProgressBar, QPushButton,
                             QScrollArea, QMenu,
                             QSizePolicy, QSlider, QSpinBox, QStackedWidget, QStyle,
                             QStyleOptionButton, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch  # noqa: E402  （复用掩膜估计、manifest、眼睛标注等函数）
from cutout_to_pet import (DEFAULT_CANON, DEFAULT_OUT, build_one,  # noqa: E402
                           boxes_from_eye_masks,
                           eye_highlight_mask, fallback_alpha,
                           save_eye_masks, sharpen_cut_edges)
from anim import (Eye, HairField, HairWisp, blink_group_counts,  # noqa: E402
                  blink_phases, blinks_from_plan, build_expr_bank,
                  build_gaze_geos,
                  checkerboard, eye_group_bbox, gaze_frame, group_eyes,
                  load_eye_masks, make_blink_frames, sway_axis)
from anim import PetAsset  # noqa: E402
from expr_state import ExprState  # noqa: E402
from manifest_io import SWAY_RANGES, read_manifest  # noqa: E402
from pet_window import PetPack, PetWindow, prefer_xcb  # noqa: E402
import theme  # noqa: E402
import ui_kit  # noqa: E402
import pet_share  # noqa: E402
import win_defender  # noqa: E402

SKIP = object()

# 可拖入的图片后缀：主窗口和画布共用
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

# 眼睛处理档位：当前档位下拉框与时间轴单元格共用这套取值
EYE_LEVELS = (
    ("自动判定（按眼睛层级）", "auto"),
    ("L2 · 只移虹膜（有眼白/瞳孔）", "L2"),
    ("L1 · 整块微移（无眼白）", "L1"),
    ("L0 · 整块 1.2px（单色块）", "L0"),
)
# 时间轴单元格按「档位-眼号」写，如 L1-1、L0-2
EYE_LEVEL_SHORT = {"auto": "自动", "L2": "L2", "L1": "L1", "L0": "L0"}

# 右侧面板样式：卡通圆角卡片 + 胶囊分段控件；描边用虚线断开留呼吸感
_UI_ASSETS = Path(__file__).resolve().parent / "ui_assets"
PANEL_QSS = """
QGroupBox {
    background: #ffffff;
    border: 2px dashed #dfeaf8;
    border-radius: 22px;
    margin-top: 20px;
    padding: 18px 14px 14px 14px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 14px;
    padding: 3px 14px;
    background: #fff1d6;
    border-radius: 12px;
    color: #9b6a1c;
    font-weight: 700;
}
QPushButton {
    background: #ffffff;
    border: 2px solid #e3ecf9;
    border-radius: 16px;
    padding: 7px 14px;
    color: #4a5568;
    font-weight: 600;
}
QPushButton:hover { background: #f3fbff; border-color: #b9ddf6; }
QPushButton:pressed { background: #e8f5ff; border-color: #a6d1ef; }
QPushButton:disabled {
    color: #b9c2d0; background: #f8fafd; border-color: #eef2f8;
}
QPushButton#primary {
    background: #ffb057; color: #ffffff; border: 2px solid #f29a3f;
    font-weight: 700;
}
QPushButton#primary:hover { background: #ffa445; border-color: #e98c2f; }
QPushButton#primary:pressed { background: #f79736; }
QPushButton#primary:disabled {
    background: #ffe2c2; border-color: #ffd4a8; color: #fffaf2;
}
QFrame#tabShell {
    background: #f0f9ff;
    border: 2px solid #dbeeff;
    border-radius: 24px;
}
QPushButton#tabPill {
    border-radius: 19px;
    padding: 4px 18px;
    font-weight: 700;
    font-size: 14px;
    color: #58708a;
    background: transparent;
    border: 2px solid transparent;
}
QPushButton#tabPill:hover { background: #e3f4ff; }
QPushButton#tabPill:checked {
    background: #62cdb8;
    color: #ffffff;
    border: 2px solid #56bda8;
}
QPushButton#tabPill:checked:hover { background: #58c1ab; }
QFrame#sideRail {
    background: #ffffff;
    border: 2px solid #eaf1fb;
    border-radius: 28px;
}
QPushButton#railBtn {
    background: transparent;
    border: 2px solid transparent;
    border-radius: 22px;
    padding: 0px;
}
QPushButton#railBtn:hover { background: #f1f9ff; border-color: #d7ecfb; }
QPushButton#railBtn:pressed { background: #e6f5ff; }
QPushButton#railBtn:checked {
    background: #e6f9f4;
    border-color: #9adccd;
}
QPushButton#railBtn:disabled { background: transparent; border-color: transparent; }
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background: #ffffff;
    border: 2px solid #e6eef9;
    border-radius: 14px;
    padding: 4px 10px;
    min-height: 22px;
    color: #4a5568;
}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {
    border-color: #cbe4f6;
}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {
    border-color: #62cdb8;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    width: 0; border: none; background: transparent;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url(@CHEVRON@);
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 2px solid #e6eef9;
    border-radius: 14px;
    padding: 4px;
    selection-background-color: #e4f7f1;
    selection-color: #2f6e64;
    outline: none;
}
QSlider::groove:horizontal {
    height: 8px;
    background: #e8f2fb;
    border-radius: 4px;
}
QSlider::sub-page:horizontal {
    background: #9adccd;
    border-radius: 4px;
}
QSlider::handle:horizontal {
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
    background: #ffffff;
    border: 2px solid #56bda8;
}
QSlider::handle:horizontal:hover { background: #eafaf6; border-color: #3fa894; }
QSlider::handle:horizontal:pressed { background: #d8f4ed; }
QTableWidget {
    background: #ffffff;
    alternate-background-color: #f7fcff;
    border: 2px solid #e6f0fa;
    border-radius: 16px;
    gridline-color: #eff6fc;
    selection-background-color: #e4f7f1;
    selection-color: #2f6e64;
}
QHeaderView::section {
    background: #f3faff;
    border: none;
    border-bottom: 1px dashed #d8e9f6;
    padding: 6px 4px;
    font-weight: 700;
    font-size: 12px;
    color: #58708a;
}
QTableCornerButton::section { background: #f3faff; border: none; }
QProgressBar {
    background: #eaf3fb;
    border: none;
    border-radius: 5px;
    height: 10px;
}
QProgressBar::chunk {
    background: #62cdb8;
    border-radius: 5px;
}
QCheckBox { color: #4a5568; spacing: 8px; }
QCheckBox::indicator {
    width: 18px; height: 18px;
    border-radius: 9px;
    border: 2px solid #dde9f7;
    background: #ffffff;
}
QCheckBox::indicator:hover { border-color: #9fdcce; }
QCheckBox::indicator:checked {
    background: #62cdb8;
    border-color: #56bda8;
}
QLabel { color: #4a5568; }
QPlainTextEdit {
    background: #fbfeff;
    border: 2px dashed #e2edf9;
    border-radius: 16px;
    padding: 6px;
    color: #5b6778;
}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent; width: 10px; margin: 3px;
}
QScrollBar::handle:vertical {
    background: #d5e9f7; border-radius: 5px; min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: #bfdcee; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
""".replace("@CHEVRON@", (_UI_ASSETS / "chevron_down.png").as_posix())

# 桌宠空间 / 回收箱共用的样式
SPACE_QSS = PANEL_QSS + """
QWidget#petSpaceWin, QWidget#petTrashWin { background: transparent; }
QFrame#spaceCard { background: #ffffff; border: 2px solid #eaf1fb; border-radius: 24px; }
QPushButton#spaceThumb { border: 2px dashed #dbe9f7; border-radius: 20px; background: #fbfeff; }
QPushButton#spaceThumb:hover { border: 2px solid #93dccb; background: #f5fdfa; }
QPushButton#spaceThumb:checked { border: 2px solid #56bda8; background: #eaf9f4; }
QPushButton#spaceBatch:checked {
    background: #e6f9f4; border-color: #9adccd; color: #2f9c88;
}
QPushButton#spaceTrashBtn {
    background: #fff8e6; border-color: #ffe4b6; color: #9b6a1c;
}
QPushButton#spaceTrashBtn:hover { background: #fff2d2; border-color: #f7d595; }
QPushButton#spaceDel { color: #e2645b; border: 2px solid #f8dad6; background: #fff8f7; padding: 3px 12px; border-radius: 12px; }
QPushButton#spaceDel:hover { background: #fdeeec; border-color: #eaada7; }
QPushButton#spaceRename { color: #4a7fa5; border: 2px solid #d9e6f5; background: #f7fbff; padding: 3px 10px; border-radius: 12px; }
QPushButton#spaceRename:hover { background: #eef7ff; border-color: #b9d6ef; }
QPushButton#spaceChat {
    color: #2f9c88; border: 2px solid #cbece5; background: #f4fdfa;
    padding: 5px 12px; border-radius: 14px; font-weight: 700;
}
QPushButton#spaceChat:hover { background: #e6f9f4; border-color: #9adccd; }
QPushButton#spaceChat:disabled { color: #a8b6bf; border-color: #e8eef4; background: #fafcfe; }
QPushButton#spaceShare {
    color: #9b6a1c; border: 2px solid #ffe4b6; background: #fff8e6;
    border-radius: 12px; font-weight: 700; font-size: 11px; padding: 0px;
}
QPushButton#spaceShare:hover { background: #fff2d2; border-color: #f7d595; }
QPushButton#spaceAdd {
    border: 2px dashed #b9ddf6; border-radius: 20px; background: #f8fcff;
    color: #6aa6cc; font-size: 46px; font-weight: 300;
}
QPushButton#spaceAdd:hover { border-color: #62cdb8; background: #f2fbf8; color: #2f9c88; }
QPushButton#spaceAI {
    color: #3b8fd4; border: 2px solid #cfe6f8; background: rgba(255,255,255,235);
    border-radius: 13px; font-weight: 800; font-size: 11px; padding: 0px;
}
QPushButton#spaceAI:hover { background: #eef8ff; border-color: #a9d4f2; }
QPushButton#trashRestore { color: #2f9c88; border: 2px solid #cbece5; background: #f4fdfa; padding: 3px 12px; border-radius: 12px; }
QPushButton#trashRestore:hover { background: #e6f9f4; border-color: #9adccd; }
QPushButton#trashClear { color: #d9534a; border: 2px solid #f6d3cf; background: #fff7f6; padding: 5px 14px; border-radius: 16px; font-weight: 700; }
QPushButton#trashClear:hover { background: #fdecea; border-color: #eaada7; }
QLabel#spaceTitle { font-size: 22px; font-weight: 800; color: #3e4a5c; }
QLabel#spaceSub { color: #8d99a8; }
QWidget#petPurgeDlg { background: #ffffff; }
QLabel#purgeWarn {
    color: #d9534a; background: #fff7f6; border: 1px solid #f6d3cf;
    border-radius: 10px; padding: 8px 10px;
}
QLabel#purgeName { color: #3e4a5c; font-weight: 700; }
QLabel#purgeSub { color: #8d99a8; font-size: 11px; }
QPushButton#purgeGo {
    color: #ffffff; background: #e05252; border: 2px solid #cf4444;
    padding: 6px 20px; border-radius: 14px; font-weight: 800;
}
QPushButton#purgeGo:hover { background: #d94848; }
"""

# 卡通插画底：奶油天空 + 云朵/山丘 + 马卡龙色斑 + 断点圆环 + 小星星爪印
SKY_TOP = QColor("#e9f7ff")
SKY_MID = QColor("#fffaf3")
SKY_BOT = QColor("#ffefdd")


def _star_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.42
        x, y = cx + rr * math.cos(ang), cy + rr * math.sin(ang)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def _draw_paw(p: QPainter, cx: float, cy: float, s: float, color: QColor):
    """小爪印：一个肉垫 + 四颗脚趾，作为背景里的低对比装饰。"""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QPointF(cx, cy + s * 0.35), s * 0.62, s * 0.50)
    for dx, dy in ((-0.82, -0.28), (-0.32, -0.70), (0.32, -0.70), (0.82, -0.28)):
        p.drawEllipse(QPointF(cx + dx * s, cy + dy * s), s * 0.28, s * 0.33)


def _rail_icon(kind: str, color: str, size: int = 48) -> QIcon:
    """右侧竖条的线性小图标：tune 动作参数 / crop 框取 / eye 眼睛 / sway 摆动 / spark 生成 / folder 目录。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 3.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    k = size / 48.0
    p.scale(k, k)
    if kind == "tune":
        # 三根滑杆：对应「动作参数」里的飘动 / 回弹 / 摇摆
        for y, dx in ((13, 8), (24, -6), (35, 4)):
            p.drawLine(QPointF(8, y), QPointF(40, y))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(24 + dx, y), 3.8, 3.8)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "sway":
        # 飘动：两条同向流动的曲线，头发与衣摆共用这一个入口
        for y in (19, 30):
            path = QPainterPath(QPointF(8, y))
            path.cubicTo(QPointF(18, y - 9), QPointF(30, y + 9),
                         QPointF(40, y - 1))
            p.drawPath(path)
    elif kind == "crop":
        p.drawLine(QPointF(17, 7), QPointF(17, 31))
        p.drawLine(QPointF(17, 31), QPointF(41, 31))
        p.drawLine(QPointF(7, 17), QPointF(31, 17))
        p.drawLine(QPointF(31, 17), QPointF(31, 41))
    elif kind == "eye":
        path = QPainterPath(QPointF(6, 24))
        path.quadTo(QPointF(24, 7), QPointF(42, 24))
        path.quadTo(QPointF(24, 41), QPointF(6, 24))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(24, 24), 5.4, 5.4)
    elif kind == "table":
        # 小桌子 + 向下的箭头：桌子模式（重力）
        top = QPainterPath()
        top.addRoundedRect(QRectF(6, 18, 36, 6), 3, 3)
        p.drawPath(top)
        p.drawLine(QPointF(14, 24), QPointF(14, 39))
        p.drawLine(QPointF(34, 24), QPointF(34, 39))
        p.drawLine(QPointF(24, 5), QPointF(24, 13))
        p.drawLine(QPointF(20, 9), QPointF(24, 13))
        p.drawLine(QPointF(28, 9), QPointF(24, 13))
    elif kind == "save":
        # 常用软盘保存图标：生成并保存素材
        body = QPainterPath(QPointF(9, 8))
        body.lineTo(31, 8)
        body.lineTo(39, 16)
        body.lineTo(39, 40)
        body.lineTo(9, 40)
        body.closeSubpath()
        p.drawPath(body)
        p.drawRect(QRectF(17, 8, 13, 8))
        p.drawRect(QRectF(16, 27, 16, 13))
    elif kind == "spark":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(_star_path(23, 26, 15))
        p.setBrush(QColor(color).lighter(135))
        p.drawEllipse(QPointF(38, 11), 3.4, 3.4)
    elif kind == "folder":
        p.drawLine(QPointF(7, 14), QPointF(19, 14))
        p.drawLine(QPointF(19, 14), QPointF(23, 18))
        path = QPainterPath()
        path.addRoundedRect(QRectF(7, 18, 34, 21), 4, 4)
        p.drawPath(path)
    elif kind == "house":
        # 小房子：屋顶 + 墙体 + 门，代表「桌宠空间」
        roof = QPainterPath(QPointF(6, 23))
        roof.lineTo(24, 7)
        roof.lineTo(42, 23)
        p.drawPath(roof)
        p.drawLine(QPointF(13, 20), QPointF(13, 41))
        p.drawLine(QPointF(35, 20), QPointF(35, 41))
        p.drawLine(QPointF(13, 41), QPointF(35, 41))
        p.drawRect(QRectF(21, 31, 7, 10))
    elif kind == "trash":
        # 红色垃圾桶：桶盖 + 提手 + 桶身 + 两道竖线，代表「永久删除」
        p.drawLine(QPointF(9, 15), QPointF(39, 15))
        p.drawLine(QPointF(20, 10), QPointF(28, 10))
        p.drawLine(QPointF(12, 15), QPointF(14, 41))
        p.drawLine(QPointF(36, 15), QPointF(34, 41))
        p.drawLine(QPointF(14, 41), QPointF(34, 41))
        p.drawLine(QPointF(20, 22), QPointF(21, 35))
        p.drawLine(QPointF(28, 22), QPointF(27, 35))
    p.end()
    icon = QIcon(pm)
    # 禁用态自动变淡，和按钮的其他灰态一致
    dim = QPixmap(pm.size())
    dim.fill(Qt.GlobalColor.transparent)
    dp = QPainter(dim)
    dp.setOpacity(0.32)
    dp.drawPixmap(0, 0, pm)
    dp.end()
    icon.addPixmap(dim, QIcon.Mode.Disabled)
    return icon


def _save_icon(color: str = "#4a7fa5", size: int = 40) -> QIcon:
    """常用的「保存」软盘图标：给预览工具条的保存按钮用。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 2.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.scale(size / 32.0, size / 32.0)
    body = QPainterPath(QPointF(6, 5))
    body.lineTo(21, 5)
    body.lineTo(27, 11)
    body.lineTo(27, 27)
    body.lineTo(6, 27)
    body.closeSubpath()
    p.drawPath(body)
    p.drawRect(QRectF(11, 5, 7, 6))      # 上方滑盖
    p.drawRect(QRectF(10, 17, 13, 10))   # 下方标签
    p.end()
    return QIcon(pm)


def paint_cute_backdrop(p: QPainter, rect, accented: bool = True):
    """给整窗铺一层卡通插画底。

    元素都压在 15%~40% 透明度，只负责「蓬松感」，不抢卡片里的信息；
    圆环用 RoundCap + 大间隔的虚线，对应「描边不画满、留呼吸感」。
    """
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.save()
    grad = QLinearGradient(QPointF(rect.left(), rect.top()),
                           QPointF(rect.left(), rect.bottom()))
    grad.setColorAt(0.0, SKY_TOP)
    grad.setColorAt(0.55, SKY_MID)
    grad.setColorAt(1.0, SKY_BOT)
    p.fillRect(rect, grad)
    w, h = max(1, rect.width()), max(1, rect.height())
    base = float(min(w, h))
    p.setPen(Qt.PenStyle.NoPen)

    # 大块柔和色斑（马卡龙蓝 / 奶油黄 / 樱花粉 / 薄荷）
    for cx, cy, rr, col in (
        (0.12, 0.10, 0.30, QColor(126, 200, 242, 40)),
        (0.90, 0.16, 0.22, QColor(255, 209, 102, 34)),
        (0.05, 0.90, 0.26, QColor(255, 160, 176, 28)),
        (0.94, 0.86, 0.20, QColor(98, 205, 184, 30)),
    ):
        p.setBrush(col)
        p.drawEllipse(QPointF(rect.left() + w * cx, rect.top() + h * cy),
                      base * rr, base * rr * 0.86)

    # 云朵
    p.setBrush(QColor(255, 255, 255, 128))
    for cx, cy, s in ((0.10, 0.14, 0.10), (0.72, 0.07, 0.075), (0.42, 0.94, 0.085)):
        x, y = rect.left() + w * cx, rect.top() + h * cy
        for dx, dy, rs in ((-1.1, 0.15, 0.62), (0.0, -0.10, 0.85), (1.1, 0.15, 0.60)):
            p.drawEllipse(QPointF(x + dx * base * s, y + dy * base * s),
                          base * s * rs, base * s * rs * 0.8)

    # 底部圆润山丘
    p.setBrush(QColor(146, 219, 173, 40))
    p.drawEllipse(QPointF(rect.left() + w * 0.16, rect.bottom() + base * 0.12),
                  w * 0.52, base * 0.26)
    p.setBrush(QColor(126, 200, 242, 32))
    p.drawEllipse(QPointF(rect.left() + w * 0.86, rect.bottom() + base * 0.14),
                  w * 0.48, base * 0.24)

    if accented:
        # 断点圆环：粗圆线 + 大间隔虚线，给角落留白而不是一圈实线
        ring = QPen(QColor(255, 255, 255, 170), max(5.0, base * 0.012))
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        ring.setDashPattern([3.6, 3.0])
        p.setPen(ring)
        p.setBrush(Qt.BrushStyle.NoBrush)
        rr = base * 0.16
        p.drawArc(QRectF(rect.left() + w * 0.72 - rr, rect.top() + h * 0.16 - rr,
                         rr * 2, rr * 2), 40 * 16, 250 * 16)
        rr2 = base * 0.11
        p.drawArc(QRectF(rect.left() + w * 0.16 - rr2,
                         rect.bottom() - h * 0.14 - rr2, rr2 * 2, rr2 * 2),
                  200 * 16, 220 * 16)

        # 星星与圆点
        p.setPen(Qt.PenStyle.NoPen)
        for cx, cy, s, col in (
            (0.06, 0.28, 0.030, QColor(255, 209, 102, 150)),
            (0.93, 0.42, 0.021, QColor(255, 158, 173, 130)),
            (0.28, 0.86, 0.023, QColor(126, 200, 242, 140)),
            (0.66, 0.90, 0.030, QColor(146, 219, 173, 140)),
            (0.84, 0.70, 0.017, QColor(255, 209, 102, 160)),
        ):
            p.setBrush(col)
            r = base * s
            x, y = rect.left() + w * cx, rect.top() + h * cy
            if s >= 0.028:
                p.drawPath(_star_path(x, y, r))
            else:
                p.drawEllipse(QPointF(x, y), r, r)

        # 小爪印（点题：桌宠）
        _draw_paw(p, rect.left() + w * 0.20, rect.bottom() - h * 0.16,
                  base * 0.030, QColor(255, 255, 255, 150))
        _draw_paw(p, rect.left() + w * 0.82, rect.bottom() - h * 0.30,
                  base * 0.024, QColor(255, 255, 255, 150))
    p.restore()


def cute_dot_tile(size: int = 176, scale: float = 2.0) -> QPixmap:
    """画布底纹：淡蓝底 + 稀疏的马卡龙小圆点，生成一次后交给 QBrush 平铺。

    画布在桌宠预览时是逐帧重绘的，平铺一张预渲染贴图比每帧现画几十个
    圆点便宜得多；圆点位置写死，避免每次启动图案都不一样。
    """
    k = int(size * scale)
    pm = QPixmap(k, k)
    pm.fill(QColor("#f7fbff"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    pink = QColor(255, 209, 222, 235)
    sky = QColor(199, 230, 251, 235)
    mint = QColor(196, 238, 222, 230)
    cream = QColor(255, 231, 188, 235)
    lilac = QColor(218, 211, 250, 220)
    dots = (
        (0.10, 0.12, 3.2, pink), (0.36, 0.07, 2.0, sky),
        (0.62, 0.18, 4.2, mint), (0.86, 0.09, 2.6, cream),
        (0.18, 0.33, 2.6, lilac), (0.48, 0.30, 3.4, cream),
        (0.78, 0.40, 2.2, sky), (0.07, 0.55, 4.0, mint),
        (0.33, 0.60, 2.8, pink), (0.60, 0.55, 2.2, lilac),
        (0.93, 0.66, 3.0, pink), (0.22, 0.80, 3.4, cream),
        (0.52, 0.84, 2.4, sky), (0.72, 0.74, 4.0, mint),
        (0.90, 0.92, 2.6, lilac), (0.40, 0.94, 3.0, pink),
    )
    for fx, fy, r, col in dots:
        p.setBrush(col)
        p.drawEllipse(QPointF(fx * k, fy * k), r * scale, r * scale)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def paint_mascot(p: QPainter, rect):
    """空状态插画：一只圆滚滚的小猫（纯矢量，不依赖图片素材）。"""
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(min(rect.width(), rect.height()))
    cx = rect.center().x()
    by = rect.bottom() - s * 0.04
    outline = QPen(QColor("#f0b25c"), max(2.0, s * 0.012))
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    # 地面阴影
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(88, 122, 148, 34))
    p.drawEllipse(QPointF(cx, by), s * 0.30, s * 0.055)

    # 尾巴
    tail = QPen(QColor("#f0b25c"), max(6.0, s * 0.055))
    tail.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(tail)
    path = QPainterPath(QPointF(cx + s * 0.16, by - s * 0.16))
    path.cubicTo(QPointF(cx + s * 0.40, by - s * 0.18),
                 QPointF(cx + s * 0.40, by - s * 0.40),
                 QPointF(cx + s * 0.26, by - s * 0.44))
    p.drawPath(path)

    # 耳朵（先画，压在头后面）
    p.setPen(outline)
    p.setBrush(QColor("#ffcf90"))
    for sx in (-1, 1):
        ear = QPolygonF([QPointF(cx + sx * s * 0.15, by - s * 0.58),
                         QPointF(cx + sx * s * 0.22, by - s * 0.74),
                         QPointF(cx + sx * s * 0.05, by - s * 0.62)])
        p.drawPolygon(ear)
        p.setBrush(QColor("#ffb9c6"))
        inner = QPolygonF([QPointF(cx + sx * s * 0.15, by - s * 0.60),
                           QPointF(cx + sx * s * 0.19, by - s * 0.69),
                           QPointF(cx + sx * s * 0.09, by - s * 0.62)])
        p.drawPolygon(inner)
        p.setBrush(QColor("#ffcf90"))

    # 身体 + 肚皮
    p.setPen(outline)
    p.setBrush(QColor("#ffd79b"))
    p.drawRoundedRect(QRectF(cx - s * 0.18, by - s * 0.34,
                             s * 0.36, s * 0.31), s * 0.14, s * 0.14)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#fff0d8"))
    p.drawEllipse(QRectF(cx - s * 0.12, by - s * 0.28, s * 0.24, s * 0.21))

    # 头
    p.setPen(outline)
    p.setBrush(QColor("#ffd79b"))
    p.drawEllipse(QRectF(cx - s * 0.22, by - s * 0.63,
                         s * 0.44, s * 0.39))

    # 眼睛 + 高光
    ey = by - s * 0.455
    p.setPen(Qt.PenStyle.NoPen)
    for sx in (-1, 1):
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(cx + sx * s * 0.088, ey), s * 0.053, s * 0.060)
        p.setBrush(QColor("#3e4a5c"))
        p.drawEllipse(QPointF(cx + sx * s * 0.088 + s * 0.008, ey + s * 0.006),
                      s * 0.031, s * 0.037)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(cx + sx * s * 0.088 + s * 0.017, ey - s * 0.008),
                      s * 0.010, s * 0.010)

    # 腮红
    p.setBrush(QColor(255, 160, 176, 120))
    for sx in (-1, 1):
        p.drawEllipse(QPointF(cx + sx * s * 0.140, ey + s * 0.070),
                      s * 0.036, s * 0.023)

    # 鼻子 + 微笑
    p.setBrush(QColor("#ff9f8a"))
    p.drawEllipse(QPointF(cx, ey + s * 0.043), s * 0.015, s * 0.011)
    smile = QPen(QColor("#e88f5c"), max(1.5, s * 0.009))
    smile.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(smile)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(cx - s * 0.055, ey + s * 0.045, s * 0.11, s * 0.055),
              200 * 16, 140 * 16)

    # 头顶呆毛
    sprout = QPen(QColor("#f0b25c"), max(2.0, s * 0.012))
    sprout.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(sprout)
    p.drawArc(QRectF(cx - s * 0.035, by - s * 0.72, s * 0.07, s * 0.06),
              90 * 16, -220 * 16)


class MascotArt(QWidget):
    """空状态里的小猫插画（固定尺寸，纯 paint 绘制）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(240, 172)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_mascot(p, self.rect())


class CuteCheckBox(QCheckBox):
    """勾选时在绿色圆点里补一个白色对号：只靠底色变化区分度不够。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        box = self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        if box.isEmpty():
            return
        pen = QPen(QColor("#ffffff"))
        pen.setWidthF(max(2.0, box.width() * 0.15))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        w, h = box.width(), box.height()
        tick = QPainterPath()
        tick.moveTo(box.left() + w * 0.25, box.top() + h * 0.52)
        tick.lineTo(box.left() + w * 0.42, box.top() + h * 0.71)
        tick.lineTo(box.left() + w * 0.76, box.top() + h * 0.30)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(pen)
        p.drawPath(tick)
        p.end()


class ClickOnlyMixin:
    """滚轮不修改取值：滚过时只让外层面板滚动，值只能点选或键入。

    QComboBox / QSpinBox 默认滚轮直接改值，在可滚动的右侧面板里手一滑就会把
    「当前档位」从 L2 滚成 L1、把边长滚小，所以这里把滚轮事件交回给父级。
    """

    def wheelEvent(self, event):
        event.ignore()


class ClickComboBox(ClickOnlyMixin, QComboBox):
    pass


class ClickSpinBox(ClickOnlyMixin, QSpinBox):
    pass


class ClickDoubleSpinBox(ClickOnlyMixin, QDoubleSpinBox):
    pass


class ClickSlider(ClickOnlyMixin, QSlider):
    """拖动条同样不响应滚轮：面板滚动时不会顺手改掉幅度。"""


class AnimSlider(QWidget):
    """动作参数：0~3.0× 拖动条 + 可手输的数字框（手输可以超过 3.0，例如 5.0×）。

    滑杆只覆盖常用区间（0 = 停止，3.0 = 上限）；数字框仍可键入更大的值，
    这时滑杆停在最右端，实际取值一律以数字框为准。
    """

    valueChanged = pyqtSignal(float)

    def __init__(self, lo: float = 0.0, hi: float = 3.0, value: float = 1.0,
                 step: float = 0.1, suffix: str = " ×", decimals: int = 2,
                 log: bool = False, parent=None):
        super().__init__(parent)
        self._lo = float(lo)
        self._hi = float(hi)
        # log=True：滑杆按对数分布，跨越几十倍的范围也好拖（平台宽度要 10%~2000%）
        self._log = bool(log) and self._lo > 0 and self._hi > self._lo
        self._raw_max = (1000 if self._log
                         else max(1, int(round((self._hi - self._lo) * 100))))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self._raw_max)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(max(1, int(round(
            self._raw_max / 20.0 if self._log else step * 100 * 2))))
        self.slider.setMinimumWidth(110)
        self.spin = ClickDoubleSpinBox()
        self.spin.setRange(self._lo, max(99.0, self._hi))   # 手输不设 3.0 的上限
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(92)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin, 0)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.setValue(value)

    def _raw_of(self, v: float) -> int:
        v = min(self._hi, max(self._lo, float(v)))
        if self._log:
            return int(round(math.log(v / self._lo) / math.log(self._hi / self._lo)
                             * self._raw_max))
        return int(round((v - self._lo) * 100))

    def _value_of(self, raw: int) -> float:
        if self._log:
            return round(self._lo * (self._hi / self._lo) ** (raw / float(self._raw_max)), 2)
        return round(self._lo + raw / 100.0, 2)

    def _from_slider(self, raw: int):
        v = self._value_of(raw)
        if abs(v - self.spin.value()) > 1e-6:
            self.spin.setValue(v)          # 触发 _from_spin -> valueChanged
        else:
            self.valueChanged.emit(float(v))

    def _from_spin(self, v: float):
        raw = self._raw_of(v)
        if self.slider.value() != raw:
            self.slider.blockSignals(True)
            self.slider.setValue(raw)
            self.slider.blockSignals(False)
        self.valueChanged.emit(float(v))

    def value(self) -> float:
        return float(self.spin.value())

    def setValue(self, v: float):
        v = float(v)
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        raw = self._raw_of(v)
        self.slider.blockSignals(True)
        self.slider.setValue(raw)
        self.slider.blockSignals(False)


class RoundIconButton(QPushButton):
    """36px 圆形图标按钮：白底浅边、悬停变薄荷绿（齿轮 / 房子共用）。"""

    def __init__(self, tip: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(36, 36)
        self.setObjectName("roundIcon")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(tip)
        self.setStyleSheet(
            "QPushButton#roundIcon{background:#ffffff;border:2px solid #e3ecf9;"
            "border-radius:18px;}"
            "QPushButton#roundIcon:hover{background:#f3fbff;border-color:#9fdcce;}"
            "QPushButton#roundIcon:pressed{background:#e8f5ff;}")

    def _glyph(self, p: QPainter, c: QPointF, r: float):
        raise NotImplementedError

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QRectF(self.rect()).center()
        r = min(self.width(), self.height()) * 0.5
        p.setPen(QPen(QColor("#3f9c8b") if self.underMouse()
                      else QColor("#58708a")))
        self._glyph(p, c, r)
        p.end()


class GearButton(RoundIconButton):
    """齿轮：打开「设置」弹窗（输出参数都收在里面）。"""

    def __init__(self, parent=None):
        super().__init__(
            "设置：SKU / 素材名 / 素材边长 / 显示高度 / 引擎 / 设备", parent)

    def _glyph(self, p: QPainter, c: QPointF, r: float):
        # 8 颗实心方齿绕一圈 + 粗齿环 + 中心孔：经典齿轮造型。
        # 早前的「八根辐条」看着像太阳，小尺寸下还容易糊成一朵花
        x, y = c.x(), c.y()
        col = p.pen().color()
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        for i in range(8):
            a = math.radians(i * 45.0)
            p.save()
            p.translate(x + math.cos(a) * r * 0.60, y + math.sin(a) * r * 0.60)
            p.rotate(i * 45.0)
            p.drawRoundedRect(
                QRectF(-r * 0.17, -r * 0.13, r * 0.34, r * 0.26),
                r * 0.07, r * 0.07)
            p.restore()
        p.restore()
        pen = QPen(col)
        pen.setWidthF(max(2.6, r * 0.26))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, r * 0.42, r * 0.42)


def _routing_tail(cfg) -> str:
    """面板状态行里的路由摘要；默认关时只显示「路由：关」。"""
    try:
        from model_router import route_receipt
    except ImportError:
        from .model_router import route_receipt
    routing = cfg.get("routing") if isinstance(cfg, dict) else None
    if not (isinstance(routing, dict) and routing.get("enabled") is True):
        return " · 路由：关"
    parts = []
    for task in ("chat", "vision", "reasoning"):
        item = route_receipt(cfg, task)
        if item.get("routed"):
            parts.append(f"{task}={item.get('model') or item.get('provider') or '?'}")
    if not parts:
        return " · 路由：开（全部回退）"
    return " · 路由：开（" + "，".join(parts) + "）"


class AIPanelDialog(QDialog):
    """AI 图标入口：对话、模型接口、开关与工具集中在一个面板。

    默认全关；只有用户勾选并填好模型接口后才会发起网络请求。
    """

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self._worker = None
        self._history: list[dict] = []
        self._pending_user = ""
        self.setWindowTitle("AI 助手")
        self.resize(640, 780)
        self.setMinimumSize(520, 520)
        self.setSizeGripEnabled(True)
        self.setStyleSheet(PANEL_QSS)

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)
        scroll.setWidget(inner)
        shell.addWidget(scroll)

        title = QLabel("AI 助手")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #3f4d5f;")
        root.addWidget(title)
        sub = QLabel("对话、模型接口、开关和工具都在这里；默认全关，"
                     "不会自动联网。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #7b8798;")
        root.addWidget(sub)

        root.addWidget(self._build_chat(), 1)
        root.addWidget(self._build_web_search())
        root.addWidget(self._build_switches())
        root.addWidget(self._build_tools())
        self._refresh_status()

    # ---------------------------------------------------------------- 对话
    def _build_chat(self) -> QGroupBox:
        box = QGroupBox("对话")
        lay = QVBoxLayout(box)
        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setMinimumHeight(180)
        self.transcript.setPlaceholderText(
            "对话默认关。打开下面的「对话」开关并填好模型接口后，"
            "就可以在这里和桌宠说话。")
        lay.addWidget(self.transcript, 1)

        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("和桌宠说一句话…")
        self.input.returnPressed.connect(self._send)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.input, 1)
        row.addWidget(self.send_btn)
        lay.addLayout(row)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #7b8798;")
        lay.addWidget(self.status)

        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        cfg_chat = load_agent_config()
        chat = (cfg_chat.get("chat") or {})
        hint = QLabel("对话模型：地址 / 模型 ID / 环境变量名；key 可选存本地 0600，"
                      "配置里只记路径。")
        hint.setStyleSheet("color: #7b8798;")
        lay.addWidget(hint)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self.chat_base = QLineEdit(str(chat.get("base_url") or ""))
        self.chat_base.setPlaceholderText("https://…/v1")
        self.chat_model = QLineEdit(str(chat.get("model") or ""))
        self.chat_model.setPlaceholderText("模型 ID")
        self.chat_keyenv = QLineEdit(
            str(chat.get("key_env") or "DESKTOP_PET_API_KEY"))
        self.chat_keyenv.setPlaceholderText("DESKTOP_PET_API_KEY")
        self.chat_provider = QLineEdit(str(cfg_chat.get("provider") or ""))
        self.chat_provider.setPlaceholderText("profile（可空）")
        self.chat_key = QLineEdit()
        self.chat_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.chat_key.setPlaceholderText("可选：API Key（存本地 0600 密钥文件）")
        self.chat_key.setToolTip(
            "填了会写到 ~/.config/desktop_pet/keys/…（0600），配置只记路径；"
            "留空则按环境变量 / 已绑定配置的密钥文件读取")
        self.chat_keyring_sync = QCheckBox("同时写入系统钥匙串（chat.keyring）")
        self.chat_keyring_sync.setChecked(chat.get("keyring") is True)
        self.chat_keyring_sync.setToolTip(
            "保存模型时把 key 写入系统钥匙串；未安装 keyring 或写入失败时"
            "保留本地 0600 文件并回退读取，不静默失败。")
        self._profile_name = ""
        self._profile_key_file = ""
        grid.addWidget(self.chat_base, 0, 0, 1, 2)
        grid.addWidget(self.chat_model, 1, 0)
        grid.addWidget(self.chat_keyenv, 1, 1)
        grid.addWidget(self.chat_provider, 2, 0)
        save_model = QPushButton("保存对话模型")
        save_model.clicked.connect(self._save_chat_model)
        grid.addWidget(save_model, 2, 1)
        grid.addWidget(self.chat_key, 3, 0, 1, 2)
        grid.addWidget(self.chat_keyring_sync, 4, 0, 1, 2)
        ring_row = QHBoxLayout()
        btn_ring_migrate = QPushButton("迁移已存密钥到钥匙串")
        btn_ring_migrate.clicked.connect(self._migrate_key_to_keyring)
        btn_ring_del = QPushButton("删除钥匙串密钥")
        btn_ring_del.clicked.connect(self._delete_keyring_key)
        ring_row.addWidget(btn_ring_migrate)
        ring_row.addWidget(btn_ring_del)
        ring_row.addStretch(1)
        grid.addLayout(ring_row, 5, 0, 1, 2)
        lay.addLayout(grid)

        saved_row = QHBoxLayout()
        saved_row.addWidget(QLabel("已保存配置"))
        self.chat_saved = QComboBox()
        self.chat_saved.setToolTip("选择后只填入下方字段；点「保存对话模型」才生效")
        self.chat_saved.currentIndexChanged.connect(self._apply_saved_profile)
        saved_row.addWidget(self.chat_saved, 1)
        btn_profile_save = QPushButton("保存为配置…")
        btn_profile_save.clicked.connect(self._save_as_profile)
        saved_row.addWidget(btn_profile_save)
        btn_profile_del = QPushButton("删除配置")
        btn_profile_del.clicked.connect(self._delete_profile)
        saved_row.addWidget(btn_profile_del)
        lay.addLayout(saved_row)
        self._build_advanced(lay, cfg_chat)
        self._refresh_saved_profiles()
        return box

    def _build_web_search(self) -> QGroupBox:
        """联网搜索接口：地址 / 环境变量 / key / 条数 + 测试，和对话模型同一套写法。"""
        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        try:
            from . import web_search
        except ImportError:
            import web_search
        conf = web_search.config(load_agent_config())
        box = QGroupBox("联网搜索（可选）")
        lay = QVBoxLayout(box)
        hint = QLabel("给桌宠和会议提供网页检索；所有接口共用同一份，"
                      "默认让模型自己决定搜不搜。配置好这里后，桌宠默认开启，"
                      "可在「AI → 联网检索（本地）」里逐只关掉。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #7b8798;")
        lay.addWidget(hint)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self.web_endpoint = QLineEdit(str(conf.get("endpoint") or ""))
        self.web_endpoint.setPlaceholderText("https://…/v1/web-search")
        self.web_keyenv = QLineEdit(str(conf.get("key_env") or "BOCHA_API_KEY"))
        self.web_count = QSpinBox()
        self.web_count.setRange(1, web_search.MAX_RESULTS)
        self.web_count.setValue(int(conf.get("max_results") or 5))
        self.web_count.setSuffix(" 条")
        self.web_key = QLineEdit()
        self.web_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.web_key.setPlaceholderText("可选：API Key（存本地 0600 密钥文件）")
        grid.addWidget(self.web_endpoint, 0, 0, 1, 3)
        grid.addWidget(self.web_keyenv, 1, 0)
        grid.addWidget(self.web_count, 1, 1)
        grid.addWidget(self.web_key, 2, 0, 1, 3)
        lay.addLayout(grid)
        row = QHBoxLayout()
        btn_save = QPushButton("保存搜索配置")
        btn_save.clicked.connect(self._save_web_search)
        row.addWidget(btn_save)
        btn_test = QPushButton("测试搜索")
        btn_test.clicked.connect(self._test_web_search)
        row.addWidget(btn_test)
        self.web_status = QLabel("")
        self.web_status.setWordWrap(True)
        self.web_status.setStyleSheet("color: #7b8798;")
        row.addWidget(self.web_status, 1)
        lay.addLayout(row)
        env = str(conf.get("key_env") or "BOCHA_API_KEY")
        key_file = str(conf.get("key_file") or "")
        if os.environ.get(env, "").strip():
            self.web_status.setText(f"环境变量 {env} 已设置，优先于本地密钥文件")
        elif key_file:
            self.web_status.setText("已保存本地密钥；留空不改")
        self._web_worker = None
        return box

    def _save_web_search(self, silent: bool = False) -> bool:
        try:
            from . import web_search
        except ImportError:
            import web_search
        endpoint = self.web_endpoint.text().strip()
        if not endpoint:
            if not silent:
                QMessageBox.warning(self, "联网搜索", "请先填搜索接口地址。")
            return False
        try:
            web_search.save_settings(
                endpoint, self.web_keyenv.text().strip(),
                self.web_count.value(), self.web_key.text().strip())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "联网搜索", f"保存失败：{exc}")
            return False
        self.web_key.clear()
        self.web_status.setText(
            "正在测试…" if silent
            else "已保存；密钥按环境变量 → 本地 0600 文件读取。")
        return True

    def _test_web_search(self):
        if self._web_worker is not None:
            return
        if not self._save_web_search(silent=True):
            return
        try:
            from .chat_contract import load_agent_config
            from . import web_search
        except ImportError:
            from chat_contract import load_agent_config
            import web_search
        cfg = load_agent_config()
        if not web_search.ready(cfg):
            self.web_status.setText("还没有可用的 key：填到上面或设置环境变量")
            return
        web_search.clear_cache()
        self._web_worker = _WebSearchTestWorker(cfg, "今天 新闻", self)
        self._web_worker.ok.connect(self._on_web_ok)
        self._web_worker.failed.connect(self._on_web_fail)
        self._web_worker.finished.connect(self._web_done)
        self._web_worker.start()

    def _on_web_ok(self, msg: str):
        self.web_status.setText(msg)

    def _on_web_fail(self, msg: str):
        self.web_status.setText(f"测试失败：{msg}")

    def _web_done(self):
        worker, self._web_worker = self._web_worker, None
        if worker is not None:
            worker.deleteLater()

    def _build_advanced(self, lay, cfg: dict):
        """重试 / 超时 / 本地 Agent 参数；不写 key。"""
        chat = cfg.get("chat") or {}
        agent = cfg.get("agent") or {}
        box = QGroupBox("高级参数")
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("失败重试"), 0, 0)
        self.sp_retry = QSpinBox()
        self.sp_retry.setRange(0, 5)
        self.sp_retry.setValue(int(chat.get("retry") or 0))
        self.sp_retry.setToolTip("0 = 不重试；已吐字后不会重试")
        grid.addWidget(self.sp_retry, 0, 1)
        grid.addWidget(QLabel("请求超时"), 0, 2)
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(1000, 120000)
        self.sp_timeout.setSingleStep(1000)
        self.sp_timeout.setSuffix(" ms")
        self.sp_timeout.setValue(int(chat.get("timeout_ms") or 8000))
        grid.addWidget(self.sp_timeout, 0, 3)
        grid.addWidget(QLabel("Agent 步数"), 1, 0)
        self.sp_steps = QSpinBox()
        self.sp_steps.setRange(1, 8)
        self.sp_steps.setValue(int(agent.get("max_steps") or 4))
        grid.addWidget(self.sp_steps, 1, 1)
        grid.addWidget(QLabel("Agent 命令"), 2, 0)
        self.ed_agent_cmd = QLineEdit(str(agent.get("command") or ""))
        self.ed_agent_cmd.setPlaceholderText("可空；只在本机执行")
        grid.addWidget(self.ed_agent_cmd, 2, 1, 1, 3)
        btn = QPushButton("保存高级参数")
        btn.clicked.connect(self._save_advanced)
        grid.addWidget(btn, 3, 3)
        lay.addWidget(box)

    def _save_advanced(self):
        try:
            from .chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        chat = cfg.setdefault("chat", {})
        chat["retry"] = int(self.sp_retry.value())
        chat["timeout_ms"] = int(self.sp_timeout.value())
        agent = cfg.setdefault("agent", {})
        agent["max_steps"] = int(self.sp_steps.value())
        cmd = self.ed_agent_cmd.text().strip()
        if cmd:
            agent["command"] = cmd
        else:
            agent.pop("command", None)
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "高级参数", f"写入失败：{exc}")
            return
        self.status.setText("高级参数已保存。")

    def _refresh_saved_profiles(self, select: str = ""):
        try:
            from .model_profiles import load_profiles
        except ImportError:
            from model_profiles import load_profiles
        profiles = load_profiles()
        self.chat_saved.blockSignals(True)
        self.chat_saved.clear()
        self.chat_saved.addItem("（未保存）", "")
        for name in sorted(profiles):
            self.chat_saved.addItem(name, name)
        if select:
            index = self.chat_saved.findData(select)
            if index >= 0:
                self.chat_saved.setCurrentIndex(index)
        self.chat_saved.blockSignals(False)

    def _apply_saved_profile(self, index: int):
        name = self.chat_saved.itemData(index)
        if not name:
            self._profile_name = ""
            self._profile_key_file = ""
            self.chat_key.clear()
            return
        try:
            from .model_profiles import load_key, load_profiles
        except ImportError:
            from model_profiles import load_key, load_profiles
        entry = load_profiles().get(str(name))
        if not entry:
            return
        self._profile_name = str(name)
        self._profile_key_file = str(entry.get("key_file") or "")
        self.chat_base.setText(str(entry.get("base_url") or ""))
        self.chat_model.setText(str(entry.get("model") or ""))
        self.chat_keyenv.setText(
            str(entry.get("key_env") or "DESKTOP_PET_API_KEY"))
        self.chat_provider.setText(str(entry.get("provider") or ""))
        self.chat_key.setText(load_key(str(name)))
        self._save_chat_model()
        self.status.setText(f"已选用配置：{name}；对话将使用它。")

    def _save_as_profile(self):
        name, ok = QInputDialog.getText(self, "保存为配置", "配置名：")
        name = str(name or "").strip()
        if not ok or not name:
            return
        entry = {
            "base_url": self.chat_base.text().strip(),
            "model": self.chat_model.text().strip(),
            "key_env": (self.chat_keyenv.text().strip()
                        or "DESKTOP_PET_API_KEY"),
            "provider": self.chat_provider.text().strip(),
        }
        try:
            from .model_profiles import (load_key, save_key,
                                         upsert_profile)
        except ImportError:
            from model_profiles import load_key, save_key, upsert_profile
        key_text = self.chat_key.text().strip()
        if not key_text and self._profile_name:
            key_text = load_key(self._profile_name)
        try:
            key_file = save_key(name, key_text) if key_text else ""
        except OSError as exc:
            QMessageBox.warning(self, "保存为配置", f"密钥写入失败：{exc}")
            return
        if key_file:
            entry["key_file"] = key_file
        try:
            upsert_profile(name, entry)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "保存为配置", f"保存失败：{exc}")
            return
        self._profile_name = name
        self._profile_key_file = key_file
        self._refresh_saved_profiles(name)
        self.status.setText(f"配置「{name}」已保存；可在对话里直接选择。")

    def _delete_profile(self):
        name = str(self.chat_saved.currentData() or "")
        if not name:
            return
        ans = QMessageBox.question(
            self, "删除配置", f"删除已保存配置「{name}」？")
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            from .model_profiles import delete_profile
        except ImportError:
            from model_profiles import delete_profile
        try:
            delete_profile(name)
        except OSError as exc:
            QMessageBox.warning(self, "删除配置", f"删除失败：{exc}")
            return
        if name == self._profile_name:
            self._profile_name = ""
            self._profile_key_file = ""
            self.chat_key.clear()
        self._refresh_saved_profiles()
        self.status.setText(f"配置「{name}」已删除。")

    def _save_chat_model(self):
        try:
            from .chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        chat = cfg.setdefault("chat", {})
        chat["base_url"] = self.chat_base.text().strip()
        chat["model"] = self.chat_model.text().strip()
        chat["key_env"] = (self.chat_keyenv.text().strip()
                           or "DESKTOP_PET_API_KEY")
        provider = self.chat_provider.text().strip()
        if provider:
            cfg["provider"] = provider
        try:
            from .model_profiles import save_key
        except ImportError:
            from model_profiles import save_key
        key_text = self.chat_key.text().strip()
        if key_text:
            try:
                self._profile_key_file = save_key(
                    self._profile_name or "_global", key_text)
            except OSError as exc:
                QMessageBox.warning(self, "对话模型", f"密钥写入失败：{exc}")
                return
        if self._profile_key_file:
            chat["key_file"] = self._profile_key_file
        else:
            chat.pop("key_file", None)
        sync_ring = self.chat_keyring_sync.isChecked()
        chat["keyring"] = sync_ring
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "对话模型", f"写入 agent.json 失败：{exc}")
            return
        note = ""
        if sync_ring and key_text:
            res = self._secrets_store().save_keyring_key(cfg, key_text)
            if res.get("ok"):
                note = "；已写入系统钥匙串"
            elif res.get("reason") == "unavailable":
                note = "；系统钥匙串不可用（未安装 keyring），已回退本地 0600 文件"
            else:
                note = "；钥匙串写入失败，已回退本地 0600 文件"
        self.status.setText("对话模型已保存；密钥按环境变量 → 本地密钥文件读取。"
                            + note)
        self._refresh_status()

    @staticmethod
    def _secrets_store():
        try:
            from . import secrets_store
        except ImportError:
            import secrets_store
        return secrets_store

    def _migrate_key_to_keyring(self):
        try:
            from .chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        chat = cfg.setdefault("chat", {})
        if not chat.get("key_file") and self._profile_key_file:
            chat["key_file"] = self._profile_key_file
        if self.chat_keyring_sync.isChecked():
            chat["keyring"] = True
        res = self._secrets_store().migrate_file_key(cfg)
        text = {
            "ok": "已迁移到系统钥匙串（本地 0600 文件保留）",
            "disabled": "请先勾选「同时写入系统钥匙串」再迁移",
            "unavailable": "未安装 keyring，已回退本地 0600 文件",
            "no_file": "没有可迁移的 0600 密钥文件",
            "insecure": "本地密钥文件权限不是 0600，拒绝迁移",
            "unreadable": "本地密钥文件读取失败",
            "empty": "本地密钥文件为空",
        }.get(str(res.get("reason")), "迁移失败")
        if res.get("ok") and self.chat_keyring_sync.isChecked():
            try:
                save_agent_config(cfg)
            except OSError:
                text += "；开关未能写入 agent.json"
        self.status.setText(text)

    def _delete_keyring_key(self):
        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        cfg = load_agent_config()
        ans = QMessageBox.question(
            self, "删除钥匙串密钥",
            "从系统钥匙串删除当前环境变量的 key？本地 0600 文件不受影响。")
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = self._secrets_store().delete_keyring_key(cfg)
        text = {
            "ok": "已从系统钥匙串删除",
            "missing": "钥匙串里没有该条目",
            "unavailable": "未安装 keyring，无需删除",
        }.get(str(res.get("reason")), "删除失败")
        self.status.setText(text)

    def _sku(self) -> str:
        try:
            target = self.owner._ai_motion_target()
        except Exception:
            target = None
        return str(target[0]) if target else ""

    def _allowed(self) -> dict:
        try:
            from .chat_contract import derive_allowed
            from .expr_state import STATES
        except ImportError:
            from chat_contract import derive_allowed
            from expr_state import STATES
        return derive_allowed("", STATES, {}, None)

    def _send(self):
        text = self.input.text().strip()
        if not text or self._worker is not None:
            return
        try:
            from .chat_contract import (chat_enabled, load_agent_config,
                                        model_history)
            from .chat_worker import ChatWorker
        except ImportError:
            from chat_contract import chat_enabled, load_agent_config, model_history
            from chat_worker import ChatWorker
        cfg = load_agent_config()
        if not chat_enabled(cfg):
            self._append("系统：对话默认关。请勾选下方「对话」，"
                         "并在「模型接口」里填好地址、模型和 key。")
            return

        sku = self._sku()
        persona = (cfg.get("skus") or {}).get(sku) or {}
        if not persona:
            persona = {"name": "桌宠",
                       "persona": "你是一只陪用户做图的小桌宠，回答简短、友好。"}
        chat = cfg.get("chat") or {}
        try:
            keep = max(0, int(chat.get("history") or 10)) * 2
        except (TypeError, ValueError):
            keep = 20
        history = self._history[-keep:] if keep else []
        messages = model_history(history) + [{"role": "user", "content": text}]

        self._append(f"你：{text}")
        self.input.clear()
        self._pending_user = text
        self.send_btn.setEnabled(False)
        self.status.setText("思考中…")

        worker = ChatWorker(cfg, persona, self._allowed(), messages,
                            parent=self, sku=sku)
        worker.chunk.connect(self._on_chunk)
        worker.done.connect(self._on_done)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _append(self, text: str):
        self.transcript.appendPlainText(text)
        self.transcript.verticalScrollBar().setValue(
            self.transcript.verticalScrollBar().maximum())

    def _on_chunk(self, token: str):
        if token:
            self.status.setText("正在输入…")

    def _on_done(self, reply: dict):
        r = reply if isinstance(reply, dict) else {}
        text = str(r.get("text") or "").strip()
        if text:
            self._append(f"桌宠：{text}")
            self._history.extend([
                {"role": "user", "content": self._pending_user},
                {"role": "assistant", "content": text},
            ])
            self._history = self._history[-20:]
        self._pending_user = ""
        emotion = str(r.get("emotion") or "")
        self.status.setText(f"就绪{(' · ' + emotion) if emotion else ''}")

    def _on_failed(self, reason: str = ""):
        why = f"（{reason}）" if reason else ""
        self._append(f"系统：请求失败{why}。检查「模型接口」、key 环境变量和网络。")
        self.status.setText("失败")

    def _on_finished(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        self.send_btn.setEnabled(True)

    # ---------------------------------------------------------------- 开关
    @staticmethod
    def _get(cfg: dict, path: tuple):
        node = cfg
        for key in path:
            if not isinstance(node, dict):
                return None
            node = node.get(key)
        return node

    def _build_switches(self) -> QGroupBox:
        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        cfg = load_agent_config()
        box = QGroupBox("AI 开关")
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        items = [
            ("对话", ("chat", "enabled"),
             "允许和桌宠对话；仍需模型接口填 base_url / model / key。"),
            ("语音回复", ("chat", "voice"),
             "AI 回复用 Qwen3-TTS 朗读；需先在桌宠空间选好音色，默认关。"),
            ("用量记录", ("chat", "usage_log"),
             "只累计类别与估算 token；不含正文、URL、key、图名。"),
            ("本地 Agent 循环", ("agent", "enabled"),
             "多步工具循环；默认关，失败回 idle。"),
            ("多 Agent 配置期", ("multi_agent", "enabled"),
             "配置期扇出出报告；不进运行时。"),
            ("人设两层", ("persona_v5", "enabled"),
             "性格形式层 + 故事层按需注入；默认开，可在这里关闭。"),
            ("自动记忆", ("memory_autowrite", "enabled"),
             "每轮把对话原文写入 .raw（0 次调用），每 N 轮蒸馏成 episodes。"),
            ("关系", ("relation", "enabled"),
             "开启双向 0–5 心关系、口吻与冲突判定；默认关。"),
        ]
        for index, (label, path, tip) in enumerate(items):
            cb = QCheckBox(label)
            cb.setToolTip(tip)
            cb.setChecked(self._get(cfg, path) is True)
            cb.toggled.connect(
                lambda on, p=tuple(path): self._set_switch(p, bool(on)))
            grid.addWidget(cb, index // 2, index % 2)
        return box

    def _set_switch(self, path: tuple, on: bool):
        try:
            from .chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        node = cfg
        for key in path[:-1]:
            if not isinstance(node.get(key), dict):
                node[key] = {}
            node = node[key]
        node[path[-1]] = bool(on)
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "AI 开关", f"写入 agent.json 失败：{exc}")
        self._refresh_status()

    def _refresh_status(self):
        try:
            from .chat_contract import chat_enabled, load_agent_config
        except ImportError:
            from chat_contract import chat_enabled, load_agent_config
        cfg = load_agent_config()
        chat = cfg.get("chat") or {}
        model = str(chat.get("model") or "").strip()
        state = "对话已开" if chat_enabled(cfg) else "对话默认关"
        self.status.setText(f"{state} · 模型：{model or '未填'}"
                            + _routing_tail(cfg))

    # ---------------------------------------------------------------- 工具
    def _build_tools(self) -> QGroupBox:
        box = QGroupBox("AI 功能")
        grid = QGridLayout(box)
        specs = [
            ("办公桌开会…", self._open_meeting_room),
            ("办公专家开会…", self.owner._open_expert_meeting),
            ("娱乐讨论（语音）…", self.owner._open_entertainment_room),
            ("人设 / 记忆 skill…", self._open_skills),
            ("多模型路由…", self._open_routing),
        ]
        for index, (label, slot) in enumerate(specs):
            btn = QPushButton(label)
            btn.clicked.connect(slot)
            grid.addWidget(btn, index // 2, index % 2)
        return box

    def _open_meeting_room(self):
        self.owner._open_meeting_room()

    def _open_skills(self):
        self._show_child_dialog("_skills_dlg", SkillsDialog)

    def _open_routing(self):
        self._show_child_dialog("_routing_dlg", RoutingDialog)

    def _show_child_dialog(self, attr: str, factory):
        """非模态打开 skill / 路由窗，主窗口 X 与 Ctrl+Q 始终可用。

        ``exec()`` 是应用级模态：只要这个窗没关，launch.py 主窗口的关闭按钮
        就点不动，程序只能靠杀进程退出。
        """
        old = getattr(self, attr, None)
        if old is not None and old.isVisible():
            old.raise_()
            old.activateWindow()
            return
        dlg = factory(self)
        setattr(self, attr, dlg)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.destroyed.connect(lambda *_: setattr(self, attr, None))
        dlg.finished.connect(lambda _r: self._refresh_status())
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def closeEvent(self, event):
        worker = self._worker
        if worker is not None:
            worker.requestInterruption()
            worker.wait(1500)
            self._worker = None
        super().closeEvent(event)


class RoutingDialog(QDialog):
    """多模型路由：按任务写 ``routing.tasks.<task>`` 的 profile / model。"""

    TASKS = (
        ("chat", "对话", "留空回退 chat 顶层配置。"),
        ("vision", "视觉", "只换 AI 标注模型名；地址与密钥仍来自 ai_motion.json。"),
        ("reasoning", "推理", "AI 标注的整理步骤；沿用 agent.json 的接口与密钥。"),
    )

    def __init__(self, owner=None):
        super().__init__(owner)
        self.setWindowTitle("多模型路由")
        self.resize(660, 340)
        self.setStyleSheet(PANEL_QSS)
        try:
            from chat_contract import load_agent_config
        except ImportError:
            from .chat_contract import load_agent_config
        cfg = load_agent_config()
        routing = cfg.get("routing") if isinstance(cfg.get("routing"), dict) else {}
        tasks = routing.get("tasks") if isinstance(routing.get("tasks"), dict) else {}
        profiles = sorted((cfg.get("profiles") or {}).keys())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        hint = QLabel("按任务选 profile / 模型；留空即回退。默认关，不联网。")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.chk_enabled = QCheckBox("启用多模型路由（routing.enabled）")
        self.chk_enabled.setChecked(routing.get("enabled") is True)
        lay.addWidget(self.chk_enabled)

        grid = QGridLayout()
        grid.addWidget(QLabel("任务"), 0, 0)
        grid.addWidget(QLabel("profile / provider"), 0, 1)
        grid.addWidget(QLabel("model"), 0, 2)
        self._rows = {}
        for row, (key, label, tip) in enumerate(self.TASKS, start=1):
            entry = tasks.get(key) if isinstance(tasks.get(key), dict) else {}
            prov = QComboBox()
            prov.setEditable(True)
            prov.addItem("")
            for name in profiles:
                prov.addItem(name)
            prov.setCurrentText(str(entry.get("provider") or ""))
            prov.setToolTip(tip)
            model = QLineEdit(str(entry.get("model") or ""))
            model.setPlaceholderText("留空 = 回退")
            model.setToolTip(tip)
            tip_label = QLabel(tip)
            tip_label.setWordWrap(True)
            tip_label.setStyleSheet("color: #7b8798;")
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(prov, row, 1)
            grid.addWidget(model, row, 2)
            grid.addWidget(tip_label, row, 3)
            self._rows[key] = (prov, model)
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)

    def _save(self):
        try:
            from chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from .chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        routing = cfg.get("routing")
        routing = dict(routing) if isinstance(routing, dict) else {}
        routing["enabled"] = self.chk_enabled.isChecked()
        tasks = routing.get("tasks")
        tasks = dict(tasks) if isinstance(tasks, dict) else {}
        for key, _label, _tip in self.TASKS:
            entry = tasks.get(key)
            entry = dict(entry) if isinstance(entry, dict) else {}
            prov, model = self._rows[key]
            entry["provider"] = prov.currentText().strip()
            entry["model"] = model.text().strip()
            tasks[key] = entry
        routing["tasks"] = tasks
        cfg["routing"] = routing
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "多模型路由", f"写入 agent.json 失败：{exc}")
            return
        self.accept()


class SkillsDialog(QDialog):
    """人设 / 记忆 skill：选择、从文件安装、删除。只读声明式 JSON，不执行代码。"""

    def __init__(self, owner=None):
        super().__init__(owner)
        self.setWindowTitle("人设 / 记忆 skill")
        self.resize(660, 460)
        self.setStyleSheet(PANEL_QSS)
        try:
            from . import skills
            from .chat_contract import load_agent_config
        except ImportError:
            import skills                       # noqa: F401
            from chat_contract import load_agent_config
        self._skills = skills
        cfg = load_agent_config()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        hint = QLabel("skill 是声明式 JSON，只影响 prompt 与蒸馏节奏；"
                      "不执行任何代码。默认人设 persona_form、"
                      "记忆 memory_default；选「不启用 / 默认」可关闭。")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        grid = QGridLayout()
        grid.addWidget(QLabel("人设 skill"), 0, 0)
        self.persona = QComboBox()
        grid.addWidget(self.persona, 0, 1)
        grid.addWidget(QLabel("记忆 skill"), 1, 0)
        self.memory = QComboBox()
        grid.addWidget(self.memory, 1, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        self.listing = QListWidget()
        lay.addWidget(self.listing, 1)
        btns = QHBoxLayout()
        install = QPushButton("从文件安装…")
        install.clicked.connect(self._install)
        remove = QPushButton("删除选中")
        remove.clicked.connect(self._remove)
        btns.addWidget(install)
        btns.addWidget(remove)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        self._refresh(self._skills.selected_name(cfg, "persona"),
                      self._skills.selected_name(cfg, "memory"))

    def _refresh(self, persona=None, memory=None):
        if persona is None:
            persona = self.persona.currentData() or ""
        if memory is None:
            memory = self.memory.currentData() or ""
        for combo, kind, empty in ((self.persona, "persona", "（不启用）"),
                                   (self.memory, "memory", "（默认）")):
            combo.clear()
            combo.addItem(empty, "")
            for skill in self._skills.list_skills(kind):
                combo.addItem(skill.get("name") or "", skill.get("name"))
        self.persona.setCurrentIndex(max(0, self.persona.findData(persona)))
        self.memory.setCurrentIndex(max(0, self.memory.findData(memory)))
        self.listing.clear()
        for skill in self._skills.list_skills():
            tag = "内置" if skill.get("builtin") else "已安装"
            item = QListWidgetItem(
                f"{skill['kind']} · {skill['name']} — "
                f"{skill.get('title') or ''}（{tag}）")
            item.setData(Qt.ItemDataRole.UserRole,
                         (skill["kind"], skill["name"],
                          bool(skill.get("builtin"))))
            self.listing.addItem(item)

    def _install(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 skill JSON", "", "JSON (*.json)")
        if not path:
            return
        ok, info = self._skills.install_skill(path)
        if not ok:
            QMessageBox.warning(self, "安装 skill", info)
            return
        self._refresh()
        QMessageBox.information(self, "安装 skill", f"已安装：{info}")

    def _remove(self):
        item = self.listing.currentItem()
        if item is None:
            return
        kind, name, builtin = item.data(Qt.ItemDataRole.UserRole)
        if builtin:
            QMessageBox.information(self, "删除 skill", "内置 skill 不能删除。")
            return
        answer = QMessageBox.question(
            self, "删除 skill", f"删除已安装的 {kind}/{name}？")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._skills.uninstall_skill(kind, name)
        self._refresh()

    def _save(self):
        try:
            from .chat_contract import load_agent_config, save_agent_config
        except ImportError:
            from chat_contract import load_agent_config, save_agent_config
        cfg = load_agent_config()
        cfg["skills"] = {"persona": self.persona.currentData() or "",
                         "memory": self.memory.currentData() or ""}
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "保存 skill", f"写入 agent.json 失败：{exc}")
            return
        self.accept()


class AIModelButton(RoundIconButton):
    """AI：打开「AI 助手」面板（对话 / 模型接口 / 开关 / 工具）。"""

    def __init__(self, parent=None):
        super().__init__(
            "模型接口：API 地址 / 模型 ID / 密钥（保存在本地 ai_motion.json）",
            parent)

    def _glyph(self, p: QPainter, c: QPointF, r: float):
        f = QFont("Arial")
        f.setPixelSize(max(10, int(r * 0.82)))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r),
                   Qt.AlignmentFlag.AlignCenter, "AI")


class ToolsButton(RoundIconButton):
    """下载配置：一键检测本机工具，勾选后再下载。"""

    def __init__(self, parent=None):
        super().__init__(
            "下载配置：一键检测并勾选下载语音合成 / 音频转换等可选工具",
            parent)

    def _glyph(self, p: QPainter, c: QPointF, r: float):
        # 向下箭头 + 底部托盘：下载图标的通用造型
        pen = QPen(p.pen().color())
        pen.setWidthF(max(2.0, r * 0.15))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        x, y = c.x(), c.y()
        p.drawLine(QPointF(x, y - r * 0.44), QPointF(x, y + r * 0.10))
        p.drawLine(QPointF(x - r * 0.25, y - r * 0.16),
                   QPointF(x, y + r * 0.11))
        p.drawLine(QPointF(x + r * 0.25, y - r * 0.16),
                   QPointF(x, y + r * 0.11))
        p.drawLine(QPointF(x - r * 0.40, y + r * 0.34),
                   QPointF(x + r * 0.40, y + r * 0.34))


# 下载配置里的工具条目：(键, 名称, 未安装时的说明)
_TOOL_ITEMS = (
    ("runtime", "语音运行时与依赖",
     "Python venv + PyTorch + qwen-tts（约 1–1.5 GB）"),
    ("gpu", "GPU 加速（CUDA）",
     "CUDA 版 PyTorch，需 NVIDIA 显卡与驱动（约 2.5 GB）"),
    ("custom", "内置音色模型",
     "CustomVoice，9 个内置音色（约 1–2 GB）"),
    ("base", "音色克隆模型",
     "Base，用参考音频克隆音色（约 1–2 GB）"),
    ("ffmpeg", "ffmpeg 音频转换",
     "把非 WAV 参考音频转成 24k 单声道（约 40–90 MB）"),
)


class _ToolRow(QFrame):
    """一行工具：勾选框 + ✓/✗ + 名称与说明。"""

    def __init__(self, key: str, title: str, hint: str, parent=None,
                 default_on: bool = True):
        super().__init__(parent)
        self.key = key
        self.hint = hint
        self.default_on = default_on
        self.setObjectName("toolRow")
        self.check = QCheckBox()
        self.check.setToolTip("勾选后点「下载所选」")
        self.icon = QLabel("…")
        self.icon.setFixedWidth(24)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon.setStyleSheet(
            "font-size:16px;font-weight:700;color:#b9c2d0;")
        name = QLabel(title)
        name.setStyleSheet("color:#3e4a5c;font-weight:700;")
        self.detail = QLabel(hint)
        self.detail.setStyleSheet("color:#8d99a8;")
        self.detail.setWordWrap(True)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(name)
        text.addWidget(self.detail)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(8)
        lay.addWidget(self.check)
        lay.addWidget(self.icon)
        lay.addLayout(text, 1)
        self.set_state(False)

    def set_state(self, ready: bool):
        self.icon.setText("✓" if ready else "✗")
        self.icon.setStyleSheet(
            "font-size:16px;font-weight:700;"
            + ("color:#2e9e83;" if ready else "color:#d0645a;"))
        self.detail.setText("已安装，可直接使用" if ready else self.hint)
        self.check.setEnabled(not ready)
        self.check.setChecked(not ready and self.default_on)
        self.setStyleSheet(
            "QFrame#toolRow{background:#f7fdfb;border:2px solid #d9f0e9;"
            "border-radius:16px;}"
            if ready else
            "QFrame#toolRow{background:#fbfeff;border:2px solid #eaf3fb;"
            "border-radius:16px;}")


    def set_unavailable(self, hint: str):
        """硬件不满足：显示 ✗ 且禁止勾选。"""
        self.icon.setText("✗")
        self.icon.setStyleSheet(
            "font-size:16px;font-weight:700;color:#d0645a;")
        self.detail.setText(hint)
        self.check.setEnabled(False)
        self.check.setChecked(False)
        self.setStyleSheet(
            "QFrame#toolRow{background:#fbfeff;border:2px solid #eaf3fb;"
            "border-radius:16px;}")


class _ToolsWorker(QThread):
    """后台下载勾选的工具，日志逐行回传界面线程。"""

    log = pyqtSignal(str)
    done = pyqtSignal(bool, str)       # (成功, 给用户看的结果)

    def __init__(self, parts, parent=None):
        super().__init__(parent)
        self.parts = list(parts)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            try:
                from . import ffmpeg_install, tts_install
            except ImportError:        # 平铺 sys.path
                import ffmpeg_install
                import tts_install
            tts_parts = [p for p in self.parts
                         if p in ("runtime", "base", "custom", "gpu")]
            if tts_parts:
                tts_install.install_selected(
                    tts_parts, self.log.emit, lambda: self._cancel)
            if "ffmpeg" in self.parts:
                ffmpeg_install.install(self.log.emit, lambda: self._cancel)
        except Exception as exc:       # noqa: BLE001 —— 后台线程不能抛
            if self._cancel:
                self.done.emit(False, "已取消下载。")
            else:
                self.done.emit(False, f"{type(exc).__name__}: {exc}")
            return
        self.done.emit(True, "所选工具已安装完成。")


class ToolsDialog(QDialog):
    """下载配置：一键检测，每项显示 ✓/✗，勾选后只下载所需工具。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("下载配置")
        self.resize(680, 580)
        self.setMinimumSize(560, 460)
        self.setSizeGripEnabled(True)
        self.setStyleSheet(PANEL_QSS)
        self._worker = None
        self._ok = False

        tip = QLabel(
            "点「一键检测」查看本机缺哪些工具；勾选后点「下载所选」，"
            "只会下载选中的部分。模型依赖语音运行时，缺了会自动补齐。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#7b8798;")

        self.rows: dict[str, _ToolRow] = {}
        rows_box = QVBoxLayout()
        rows_box.setSpacing(8)
        for key, title, hint in _TOOL_ITEMS:
            row = _ToolRow(key, title, hint, default_on=(key != "gpu"))
            if key == "gpu":
                row.setVisible(sys.platform == "win32")   # CUDA 版只在 Windows 提供
            row.check.toggled.connect(self._sync_start)
            self.rows[key] = row
            rows_box.addWidget(row)

        self.btn_detect = QPushButton("一键检测")
        self.btn_detect.clicked.connect(lambda *_: self._detect())
        self.btn_defender = QPushButton("Defender 排除项")
        self.btn_defender.setToolTip(
            "把数据目录（语音运行时、模型、工具）和程序目录加入 "
            "Windows Defender 白名单，减少首次加载时的实时扫描。"
            "没有管理员权限时会弹 UAC。")
        self.btn_defender.setVisible(sys.platform == "win32")
        self.btn_defender.clicked.connect(self._add_defender)
        self._checks = 0
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#7b8798;")
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(2000)
        self.view.setPlaceholderText("下载进度会显示在这里…")
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)   # 不确定进度：只表示正在忙
        self.progress.setVisible(False)
        self.btn_start = QPushButton("下载所选")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._on_start)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self._on_close)

        top = QHBoxLayout()
        top.addWidget(tip, 1)
        top.addWidget(self.btn_defender)
        top.addWidget(self.btn_detect)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.btn_start)
        bottom.addWidget(self.btn_close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        lay.addLayout(top)
        lay.addLayout(rows_box)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.progress)
        lay.addLayout(bottom)
        self._detect()

    def _detect(self, report: bool = True):
        try:
            try:
                from . import ffmpeg_install, tts_install
            except ImportError:        # 平铺 sys.path
                import ffmpeg_install
                import tts_install
            state = dict(tts_install.probe_parts())
            state["gpu"] = tts_install.gpu_ready()
            state["ffmpeg"] = ffmpeg_install.ffmpeg_ready()
        except Exception as exc:       # noqa: BLE001 —— 检测失败也要给提示
            if report:
                self.status.setText(f"检测失败：{type(exc).__name__}: {exc}")
                self.status.setStyleSheet("color:#c0392b;")
            return
        for key, row in self.rows.items():
            row.set_state(bool(state.get(key)))
        if sys.platform == "win32":
            gpu = self.rows.get("gpu")
            if gpu is not None and not state.get("gpu"):
                if tts_install.gpu_available():
                    gpu.set_state(False)
                    gpu.detail.setText(
                        "当前为 CPU 版 torch，勾选后可换成 CUDA 版"
                        "（约 2.5 GB）")
                else:
                    gpu.set_unavailable(
                        "未检测到 NVIDIA 显卡或驱动，无法下载 GPU 加速")
        else:
            state.pop("gpu", None)   # 非 Windows 不参与缺失统计
        if report:
            stamp = time.strftime("%H:%M:%S")
            self._checks += 1
            missing = [key for key, ok in state.items() if not ok]
            self.status.setStyleSheet(
                "color:#2e7d32;" if not missing else "color:#7b8798;")
            head = f"检测完成（{stamp} · 第 {self._checks} 次）："
            if not missing:
                self.status.setText(head + "全部就绪。")
            else:
                picked = len(self._selected())
                tail = (f"已勾选可下载的 {picked} 项。" if picked
                        else "但当前都无法下载，请先按提示处理。")
                self.status.setText(head + f"{len(missing)} 项缺失，{tail}")
        self._sync_start()

    def _add_defender(self):
        """把数据目录加入 Defender 白名单；未提权时由系统弹 UAC。"""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, message = win_defender.apply()
        finally:
            QApplication.restoreOverrideCursor()
        self.status.setText(f"Defender 排除项：{message}")
        self.status.setStyleSheet(
            "color:#2e7d32;" if ok else "color:#c0392b;")
        if not ok:
            self.view.appendPlainText(
                "可手动以管理员身份运行 PowerShell：\n"
                + win_defender.script())

    def _selected(self) -> list[str]:
        return [key for key, row in self.rows.items()
                if row.check.isEnabled() and row.check.isChecked()]

    def _sync_start(self, *_):
        if self._worker is None:
            self.btn_start.setEnabled(bool(self._selected()))

    def _on_start(self):
        if self._worker is not None:
            self._worker.cancel()
            self.btn_start.setEnabled(False)
            self.btn_start.setText("取消中…")
            self.status.setText("正在停止下载…")
            return
        parts = self._selected()
        if not parts:
            self.status.setText("请先勾选要下载的工具。")
            self.status.setStyleSheet("color:#c0392b;")
            return
        self.view.clear()
        self._ok = False
        self.progress.setVisible(True)
        self.btn_detect.setEnabled(False)
        self.btn_defender.setEnabled(False)
        self.btn_close.setEnabled(False)
        for row in self.rows.values():
            row.check.setEnabled(False)
        self.btn_start.setText("取消下载")
        self.status.setText("下载中，请保持网络连接…")
        self.status.setStyleSheet("color:#7b8798;")
        worker = _ToolsWorker(parts, self)
        worker.log.connect(self.view.appendPlainText)
        worker.done.connect(self._on_done)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_done(self, ok: bool, message: str):
        self._ok = bool(ok)
        self.status.setText(message)
        self.status.setStyleSheet(
            "color:#2e7d32;" if ok else "color:#c0392b;")

    def _on_finished(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        self.progress.setVisible(False)
        self.btn_detect.setEnabled(True)
        self.btn_defender.setEnabled(True)
        self.btn_close.setEnabled(True)
        self.btn_start.setText("下载所选")
        if self._ok:
            self._detect()
            self.status.setText("所选工具已安装完成。")
            self.status.setStyleSheet("color:#2e7d32;")
        else:
            self._detect(report=False)  # 保留失败 / 取消原因

    def _on_close(self):
        if self._worker is not None:
            self.status.setText("下载尚未结束，请先取消。")
            return
        self.accept()

    def reject(self):
        if self._worker is not None:
            self.status.setText("下载尚未结束，请先取消。")
            return
        super().reject()

    def closeEvent(self, event):
        if self._worker is not None:
            self.status.setText("下载尚未结束，请先取消。")
            event.ignore()
            return
        super().closeEvent(event)


def make_empty_state(text: str, hint: str = "") -> QWidget:
    """空状态引导：小猫插画 + 一行说明，别堆元素抢信息。"""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 18, 0, 18)
    lay.setSpacing(2)
    lay.addStretch(1)
    lay.addWidget(MascotArt(), 0, Qt.AlignmentFlag.AlignHCenter)
    lbl = QLabel(text)
    lbl.setObjectName("spaceSub")
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setWordWrap(True)
    lay.addWidget(lbl)
    if hint:
        sub = QLabel(hint)
        sub.setObjectName("spaceSub")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        lay.addWidget(sub)
    lay.addStretch(1)
    return box


class Cancelled(Exception):
    """用户在交互中按了 ESC。"""


class _AIMotionWorker(QThread):
    """把一次 AI 动作参数请求放到后台线程，UI 事件循环继续转。"""

    ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, provider, request, config, parent=None):
        super().__init__(parent)
        self._provider = provider
        self._request = request
        self._config = config

    def run(self):
        from ai_motion_contract import AIGenError, propose_motion
        try:
            proposal = propose_motion(self._provider, self._request, self._config)
        except AIGenError as exc:
            self.failed.emit(str(exc))
            return
        except Exception:                        # noqa: BLE001
            self.failed.emit("AI 动作生成异常，已回退为手动")
            return
        self.ready.emit(proposal)


def _receipt_lines(receipts) -> list[str]:
    """把按任务回执排成人类可读的行；缺失或坏项跳过。"""
    labels = {"vision": "视觉", "refine": "推理整理"}
    states = {"ok": "已用", "skipped": "未配置，已跳过", "failed": "失败"}
    rows = []
    for item in receipts or []:
        if not isinstance(item, dict):
            continue
        step = str(item.get("step") or item.get("task") or "")
        name = labels.get(step, step or "任务")
        model = str(item.get("model") or "未填")
        provider = str(item.get("provider") or "回退顶层")
        state = states.get(str(item.get("status") or ""), "记录")
        line = f"任务 {name}：{provider} / {model}（{state}）"
        if item.get("error"):
            line += f"：{item['error']}"
        rows.append(line)
    return rows


class _AnnotateWorker(QThread):
    """W3：只读标注报告，后台线程，不写 manifest。

    视觉任务出候选；``routing.tasks.reasoning`` 显式配置时再让推理模型
    整理同一 schema 的草案。两条任务的回执随报告一起返回。
    """

    ready = pyqtSignal(object, object)
    failed = pyqtSignal(str)

    def __init__(self, image_bytes, instruction="", parent=None):
        super().__init__(parent)
        self._image = image_bytes
        self._instruction = instruction

    def run(self):
        from ai_annotate import (build_report, refine_report, routed_config,
                                 vision_receipt)
        from ai_motion_contract import AIGenError, load_config
        from chat_contract import load_agent_config
        try:
            agent_cfg = load_agent_config()
            config = routed_config(load_config(), agent_cfg)
            report = build_report(self._image, config,
                                  instruction=self._instruction)
            receipts = [vision_receipt(config, agent_cfg)]
            report, refined = refine_report(report, agent_cfg)
            receipts.append(refined)
        except AIGenError as exc:
            self.failed.emit(str(exc))
            return
        except Exception:                        # noqa: BLE001
            self.failed.emit("AI 标注报告失败；未写入任何文件")
            return
        self.ready.emit(report, receipts)


class _AIPingWorker(QThread):
    """模型接口「测试连接」：后台发一条极短请求，不冻结弹窗。"""

    ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config

    def run(self):
        from ai_motion_contract import AIGenError
        from ai_motion_provider import HttpMotionProvider
        try:
            HttpMotionProvider().ping(self._config)
        except AIGenError as exc:
            self.failed.emit(str(exc))
            return
        except Exception:                        # noqa: BLE001
            self.failed.emit("连通性测试异常")
            return
        self.ok.emit("连接成功")


class _AISearchProbeWorker(QThread):
    """联网搜索开关：后台发一条 1-token 最小请求，确认接口是否接受搜索字段。"""

    ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, config, sku: str, stem: str, parent=None):
        super().__init__(parent)
        self._config, self._sku, self._stem = config, sku, stem

    def run(self):
        try:
            from .chat_provider import probe_search
        except ImportError:
            from chat_provider import probe_search
        try:
            ok, msg = probe_search(self._config, self._sku, self._stem)
        except Exception as exc:                 # noqa: BLE001
            self.failed.emit(f"测试异常：{exc}")
            return
        (self.ok if ok else self.failed).emit(msg)


class _WebSearchTestWorker(QThread):
    """联网搜索配置：后台真搜一次，验证 key 与接口是否可用。"""

    ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, cfg, query: str, parent=None):
        super().__init__(parent)
        self._cfg, self._query = cfg, query

    def run(self):
        try:
            from . import web_search
        except ImportError:
            import web_search
        try:
            rows = web_search.search(self._cfg, self._query)
        except Exception as exc:                 # noqa: BLE001
            self.failed.emit(str(exc)[:120] or "搜索失败")
            return
        if not rows:
            self.failed.emit("接口可用，但没有返回结果")
            return
        title = str(rows[0].get("title") or "（无标题）")[:24]
        self.ok.emit(f"成功：{len(rows)} 条；首条「{title}」")


def _fmt_num(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return str(v)


class _AIMotionDialog(QDialog):
    """逐项勾选 AI 建议：未勾选的字段保持 manifest 原值。"""

    def __init__(self, parent, item: dict, proposal):
        super().__init__(parent)
        from ai_motion_contract import ANIM_RANGES

        self.setWindowTitle("AI 生成动作参数")
        self.resize(720, 540)
        self.setMinimumSize(600, 440)
        self.setSizeGripEnabled(True)
        self.selected: list[str] = []
        lay = QVBoxLayout(self)
        tip = QLabel("AI 只给参数，不发明状态；默认全不选，勾选才会写入，"
                     "未勾选的保持原值。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8d99a8;")
        lay.addWidget(tip)

        area = QScrollArea(self)
        area.setWidgetResizable(True)
        body = QWidget()
        grid = QGridLayout(body)
        row = 0
        cur_anim = item.get("anim") if isinstance(item.get("anim"), dict) else {}
        grid.addWidget(QLabel("<b>动作参数</b>"), row, 0)
        row += 1
        for key in ANIM_RANGES:
            cb = QCheckBox(f"{key}: {_fmt_num(cur_anim.get(key))} → "
                           f"{_fmt_num(proposal.anim.get(key))}")
            cb.setChecked(False)
            cb.setProperty("sel", f"anim/{key}")
            grid.addWidget(cb, row, 0)
            row += 1
        for kind, label in (("hair", "头发"), ("cloth", "衣物")):
            ws = item.get(kind) or []
            if not ws:
                continue
            grid.addWidget(QLabel(f"<b>逐区域摆动 · {label}</b>"), row, 0)
            row += 1
            for i, w in enumerate(ws):
                p = proposal.sway.get(kind) or []
                p = p[i] if i < len(p) else {}
                cb = QCheckBox(
                    f"{label} {i + 1}: amp {_fmt_num(w.get('amp'))} → "
                    f"{_fmt_num(p.get('amp'))}；dir {_fmt_num(w.get('dir'))} → "
                    f"{_fmt_num(p.get('dir'))}；bias {_fmt_num(w.get('bias'))} → "
                    f"{_fmt_num(p.get('bias'))}")
                cb.setChecked(False)
                cb.setProperty("sel", f"sway/{kind}/{i}")
                grid.addWidget(cb, row, 0)
                row += 1
        if proposal.expressions:
            grid.addWidget(QLabel("<b>表情覆盖层（joy / sleepy / angry / sad / shy）</b>"), row, 0)
            row += 1
            for state, params in proposal.expressions.items():
                text = ", ".join(f"{k}={_fmt_num(v)}" for k, v in params.items())
                cb = QCheckBox(f"{state}: {text}")
                cb.setChecked(False)
                cb.setProperty("sel", f"expr/{state}")
                grid.addWidget(cb, row, 0)
                row += 1
        grid.setRowStretch(row, 1)
        area.setWidget(body)
        lay.addWidget(area, 1)

        for warning in proposal.warnings:
            lb = QLabel("提示：" + warning)
            lb.setWordWrap(True)
            lb.setStyleSheet("color:#8d99a8;")
            lay.addWidget(lb)

        btns = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("应用选中项")
        ok.setObjectName("primary")
        ok.clicked.connect(self._accept)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)
        self.resize(720, 540)

    def _accept(self):
        self.selected = [cb.property("sel") for cb in self.findChildren(QCheckBox)
                         if cb.isChecked() and cb.property("sel")]
        if not self.selected:
            QMessageBox.information(self, "AI 生成参数", "至少勾选一项")
            return
        self.accept()


class _AIModelDialog(QDialog):
    """模型接口：地址 / 模型 ID / 密钥 + 连通性测试，写到本地 ai_motion.json。"""

    def __init__(self, parent, cfg):
        super().__init__(parent)
        from dataclasses import replace

        self._base = cfg
        self._replace = replace
        self.result_cfg = None
        self._worker = None

        self.setWindowTitle("模型接口")
        self.resize(560, 520)
        self.setMinimumSize(500, 420)
        self.setSizeGripEnabled(True)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel("模型接口")
        f = QFont()
        f.setPointSize(13)
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        sub = QLabel("「AI 生成参数…」使用的 OpenAI Chat Completions 兼容服务；"
                     "密钥只保存在本地 ai_motion.json（已 gitignore）。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#8d99a8;")
        lay.addWidget(sub)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        r = 0
        grid.addWidget(QLabel("API 格式"), r, 0)
        fmt = QComboBox()
        fmt.addItem("OpenAI Chat Completions 格式")
        fmt.setEnabled(False)
        grid.addWidget(fmt, r, 1)
        r += 1

        grid.addWidget(QLabel("请求地址 *"), r, 0)
        self.ed_url = QLineEdit(cfg.base_url)
        self.ed_url.setPlaceholderText("例如 https://api.openai.com/v1")
        grid.addWidget(self.ed_url, r, 1)
        r += 1
        tip = QLabel("/chat/completions 会自动补到地址末尾")
        tip.setStyleSheet("color:#8d99a8;font-size:11px;")
        grid.addWidget(tip, r, 1)
        r += 1

        grid.addWidget(QLabel("模型 ID *"), r, 0)
        self.ed_model = QLineEdit(cfg.model)
        self.ed_model.setPlaceholderText("例如 gpt-4o-mini / qwen-vl-plus")
        grid.addWidget(self.ed_model, r, 1)
        r += 1
        tip_model = QLabel("AI 识别抠图需要该模型支持图片输入；纯文本模型只能用于生成动作参数")
        tip_model.setWordWrap(True)
        tip_model.setStyleSheet("color:#8d99a8;font-size:11px;")
        grid.addWidget(tip_model, r, 1)
        r += 1

        grid.addWidget(QLabel("输出上限"), r, 0)
        self.sp_max = QSpinBox()
        self.sp_max.setRange(64, 8192)
        self.sp_max.setSingleStep(64)
        self.sp_max.setValue(max(64, int(cfg.max_tokens)))
        self.sp_max.setToolTip(
            "推理模型会先输出思考内容；只拿到思考内容时把它调大（如 2048）")
        grid.addWidget(self.sp_max, r, 1)
        r += 1

        grid.addWidget(QLabel("API 密钥 *"), r, 0)
        row = QHBoxLayout()
        self.ed_key = QLineEdit(cfg.api_key)
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("输入 API Key")
        row.addWidget(self.ed_key, 1)
        self.btn_eye = QPushButton("显示")
        self.btn_eye.setFixedWidth(56)
        self.btn_eye.setCheckable(True)
        self.btn_eye.toggled.connect(self._toggle_key)
        row.addWidget(self.btn_eye)
        grid.addLayout(row, r, 1)
        lay.addLayout(grid)

        prof_row = QHBoxLayout()
        prof_row.addWidget(QLabel("已保存配置"))
        self.cb_profiles = QComboBox()
        self.cb_profiles.setToolTip("选择后填入地址 / 模型；密钥仍按环境变量或下方输入")
        self.cb_profiles.currentIndexChanged.connect(self._apply_profile)
        prof_row.addWidget(self.cb_profiles, 1)
        btn_prof = QPushButton("保存为配置…")
        btn_prof.clicked.connect(self._save_profile)
        prof_row.addWidget(btn_prof)
        btn_prof_del = QPushButton("删除配置")
        btn_prof_del.setToolTip("删除已保存的地址 / 模型 / 环境变量名（不涉及已绑定的桌宠）")
        btn_prof_del.clicked.connect(self._delete_profile)
        prof_row.addWidget(btn_prof_del)
        lay.addLayout(prof_row)
        prof_tip = QLabel("配置只存地址 / 模型 / 环境变量名 / 密钥文件路径，不存 key；"
                          "密钥写在本地 keys/（0600）。")
        prof_tip.setWordWrap(True)
        prof_tip.setStyleSheet("color:#8d99a8;font-size:11px;")
        lay.addWidget(prof_tip)
        self._refresh_profiles()

        key_env = cfg.key_env or "DESKTOP_PET_AI_MOTION_KEY"
        if os.environ.get(key_env, "").strip():
            env_hint = f"环境变量 {key_env} 已设置，将优先于这里填写的密钥"
        else:
            env_hint = f"也可以不改这里，改用环境变量 {key_env}"
        lb_env = QLabel(env_hint)
        lb_env.setWordWrap(True)
        lb_env.setStyleSheet("color:#8d99a8;font-size:11px;")
        self.lb_env = lb_env
        lay.addWidget(lb_env)

        self.lb_status = QLabel("")
        self.lb_status.setWordWrap(True)
        lay.addWidget(self.lb_status)

        btns = QHBoxLayout()
        self.btn_test = QPushButton("测试连接")
        self.btn_test.clicked.connect(self._test)
        btns.addWidget(self.btn_test)
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_save = QPushButton("保存")
        self.btn_save.setObjectName("primary")
        self.btn_save.clicked.connect(self._save)
        btns.addWidget(self.btn_save)
        lay.addLayout(btns)
        self.resize(560, 460)

    def _refresh_profiles(self, select: str = ""):
        try:
            from .model_profiles import load_profiles
        except ImportError:
            from model_profiles import load_profiles
        profiles = load_profiles()
        self.cb_profiles.blockSignals(True)
        self.cb_profiles.clear()
        self.cb_profiles.addItem("（未保存）", "")
        for name in sorted(profiles):
            self.cb_profiles.addItem(name, name)
        if select:
            index = self.cb_profiles.findData(select)
            if index >= 0:
                self.cb_profiles.setCurrentIndex(index)
        self.cb_profiles.blockSignals(False)

    def _apply_profile(self, index: int):
        name = self.cb_profiles.itemData(index)
        if not name:
            self._profile_key_env = self._base.key_env
            self._show_key_env_hint()
            return
        try:
            from .model_profiles import load_profiles
        except ImportError:
            from model_profiles import load_profiles
        entry = load_profiles().get(str(name))
        if not entry:
            return
        self.ed_url.setText(str(entry.get("base_url") or ""))
        self.ed_model.setText(str(entry.get("model") or ""))
        try:
            from .model_profiles import load_key
        except ImportError:
            from model_profiles import load_key
        self.ed_key.setText(load_key(name))
        self._profile_key_file = str(entry.get("key_file") or "")
        self._profile_key_env = str(entry.get("key_env") or self._base.key_env)
        self._show_key_env_hint()
        self.lb_status.setText(f"已载入配置：{name}")

    def _show_key_env_hint(self):
        """把当前配置实际使用的环境变量名同步到提示行。"""
        label = getattr(self, "lb_env", None)
        if label is None:
            return
        env = getattr(self, "_profile_key_env", self._base.key_env)
        if os.environ.get(env, "").strip():
            text = f"环境变量 {env} 已设置，将优先于这里填写的密钥"
        else:
            text = f"也可以不改这里，改用环境变量 {env}"
        label.setText(text)

    def _delete_profile(self):
        name = str(self.cb_profiles.currentData() or "")
        if not name:
            self.lb_status.setText("先在下拉里选一个已保存配置。")
            return
        if QMessageBox.question(
                self, "删除配置", f"删除已保存配置「{name}」？") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            from .model_profiles import delete_profile
        except ImportError:
            from model_profiles import delete_profile
        try:
            delete_profile(name)
        except OSError as exc:
            self.lb_status.setText(f"删除失败：{exc}")
            return
        self._profile_key_env = self._base.key_env
        self._profile_key_file = ""
        self.ed_key.clear()
        self._refresh_profiles()
        self._show_key_env_hint()
        self.lb_status.setText(f"配置「{name}」已删除。")

    def _save_profile(self):
        name, ok = QInputDialog.getText(self, "保存为配置", "配置名：")
        name = str(name or "").strip()
        if not ok or not name:
            return
        entry = {
            "base_url": self.ed_url.text().strip(),
            "model": self.ed_model.text().strip(),
            "key_env": getattr(self, "_profile_key_env", self._base.key_env),
        }
        try:
            from .model_profiles import load_profiles, save_key, upsert_profile
        except ImportError:
            from model_profiles import load_profiles, save_key, upsert_profile
        key_text = self.ed_key.text().strip()
        key_file = ""
        if key_text:
            try:
                key_file = save_key(name, key_text)
            except OSError as exc:
                self.lb_status.setText(f"密钥写入失败：{exc}")
                return
        else:
            key_file = str((load_profiles().get(name) or {}).get("key_file") or "")
        if key_file:
            entry["key_file"] = key_file
        try:
            upsert_profile(name, entry)
        except (OSError, ValueError) as exc:
            self.lb_status.setText(f"保存配置失败：{exc}")
            return
        self._profile_key_file = key_file
        self._refresh_profiles(name)
        self.lb_status.setText(f"配置「{name}」已保存，可在对话面板直接选择。")

    def _toggle_key(self, shown: bool):
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Normal if shown
                                else QLineEdit.EchoMode.Password)
        self.btn_eye.setText("隐藏" if shown else "显示")

    def _current_cfg(self):
        return self._replace(
            self._base,
            base_url=self.ed_url.text().strip(),
            model=self.ed_model.text().strip(),
            api_key=self.ed_key.text().strip(),
            key_env=getattr(self, "_profile_key_env", self._base.key_env),
            max_tokens=int(self.sp_max.value()))

    def _set_busy(self, busy: bool):
        for w in (self.btn_test, self.btn_save, self.ed_url, self.ed_model,
                  self.ed_key, self.sp_max):
            w.setEnabled(not busy)

    def _test(self):
        from ai_motion_contract import validate_config

        cfg = self._current_cfg()
        issues = validate_config(cfg)
        if issues:
            self.lb_status.setText("；".join(issues))
            return
        self._set_busy(True)
        self.lb_status.setText("正在测试连接…")
        self._worker = _AIPingWorker(cfg, self)
        self._worker.ok.connect(self._on_ping_ok)
        self._worker.failed.connect(self._on_ping_failed)
        self._worker.start()

    def _on_ping_ok(self, msg: str):
        self._set_busy(False)
        self.lb_status.setStyleSheet("color:#3f9c8b;")
        self.lb_status.setText(msg)

    def _on_ping_failed(self, msg: str):
        self._set_busy(False)
        self.lb_status.setStyleSheet("color:#c0504d;")
        self.lb_status.setText(f"连接失败：{msg}")

    def _save(self):
        from ai_motion_contract import validate_config

        cfg = self._current_cfg()
        issues = validate_config(cfg)
        if issues:
            QMessageBox.information(self, "模型接口", "；".join(issues))
            return
        self.result_cfg = cfg
        self.accept()


# ------------------------------------------------------------------
# 小工具
# ------------------------------------------------------------------
def qimage(arr: np.ndarray) -> QImage:
    """numpy -> QImage（灰度或 RGB8）。"""
    arr = np.ascontiguousarray(arr)
    if arr.ndim == 2:
        h, w = arr.shape
        fmt, bpl = QImage.Format.Format_Grayscale8, arr.strides[0]
    else:
        h, w = arr.shape[:2]
        fmt, bpl = QImage.Format.Format_RGB888, arr.strides[0]
    return QImage(arr.data, w, h, bpl, fmt).copy()


def qimage_rgba(arr: np.ndarray) -> QImage:
    """numpy RGBA -> QImage（透明通道不丢）。"""
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, arr.strides[0],
                  QImage.Format.Format_RGBA8888).copy()


def point_arrays(points):
    pts = np.array([[p[0], p[1]] for p in points], np.float32)
    labels = np.array([p[2] for p in points], np.int32)
    return pts, labels


class LogWriter:
    def __init__(self, edit: QPlainTextEdit):
        self.edit = edit

    def write(self, text: str) -> int:
        text = text.rstrip("\n")
        if text:
            self.edit.appendPlainText(text)
            self.edit.moveCursor(QTextCursor.MoveOperation.End)
        return len(text)

    def flush(self):
        pass


class PreviewBoard(QWidget):
    """右侧白底预览：把当前抠图结果合成到白底上。

    滚轮放大（以鼠标为中心）、左键拖动平移、双击复位，方便检查边缘。
    """

    MAX_ZOOM = 32.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix: QPixmap | None = None
        self._zoom = 1.0
        self._off = QPointF(0, 0)
        self._drag = None
        self.setMinimumSize(220, 220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("滚轮放大 / 缩小，拖动平移，双击复位")

    def set_rgba(self, rgba: np.ndarray | None):
        if rgba is None:
            self.clear()
            return
        rgb = rgba[..., :3].astype(np.float32)
        a = rgba[..., 3:4].astype(np.float32) / 255.0
        out = np.clip(rgb * a + 255.0 * (1.0 - a), 0, 255).astype(np.uint8)
        self._pix = QPixmap.fromImage(qimage(out))
        self._zoom = 1.0
        self._off = QPointF(0, 0)
        self.update()

    def clear(self):
        self._pix = None
        self._zoom = 1.0
        self._off = QPointF(0, 0)
        self.update()

    def _board_rect(self):
        return self.rect().adjusted(1, 1, -1, -1)

    def _fit_scale(self, r):
        if self._pix is None or self._pix.isNull():
            return 0.0
        return min(r.width() / self._pix.width(),
                   r.height() / self._pix.height(), 1.0)

    def _geom(self, r):
        """返回 (缩放比, 左上角 x, y, 宽, 高)：先适应窗口，再叠加用户缩放。"""
        k_fit = self._fit_scale(r)
        k = k_fit * self._zoom
        w = self._pix.width() * k
        h = self._pix.height() * k
        x = r.x() + (r.width() - w) / 2.0 + self._off.x()
        y = r.y() + (r.height() - h) / 2.0 + self._off.y()
        return k, x, y, w, h

    def wheelEvent(self, event):
        if self._pix is None or self._pix.isNull():
            return
        dy = event.angleDelta().y() or event.pixelDelta().y()
        if not dy:
            return
        factor = 1.25 if dy > 0 else 0.8
        new_zoom = min(self.MAX_ZOOM, max(1.0, self._zoom * factor))
        if abs(new_zoom - self._zoom) < 1e-6:
            return
        r = self._board_rect()
        k, x, y, _w, _h = self._geom(r)
        m = event.position()
        ix, iy = (m.x() - x) / k, (m.y() - y) / k   # 鼠标下的图片坐标
        self._zoom = new_zoom
        k2, cx, cy, _, _ = self._geom(r)
        self._off = QPointF(self._off.x() + (m.x() - ix * k2 - cx),
                            self._off.y() + (m.y() - iy * k2 - cy))
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        if (event.button() in (Qt.MouseButton.LeftButton,
                               Qt.MouseButton.RightButton)
                and self._zoom > 1.001):
            self._drag = (event.position(), QPointF(self._off))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        p0, off0 = self._drag
        self._off = QPointF(off0.x() + event.position().x() - p0.x(),
                            off0.y() + event.position().y() - p0.y())
        self.update()

    def mouseReleaseEvent(self, _event):
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseDoubleClickEvent(self, _event):
        self._zoom = 1.0
        self._off = QPointF(0, 0)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self._board_rect()
        p.fillRect(r, QColor("#fffdf9"))
        p.setPen(QPen(QColor("#e2edf9"), 2, Qt.PenStyle.DashLine))
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 18, 18)
        if self._pix is None or self._pix.isNull():
            p.setPen(QColor("#aab0c0"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "白底预览\n（抠图后显示）")
            return
        _k, x, y, w, h = self._geom(r)
        if self._zoom > 1.001:
            p.setClipRect(r)
        p.drawPixmap(QRectF(x, y, w, h), self._pix, QRectF(self._pix.rect()))
        if self._zoom > 1.001:
            p.setClipping(False)
            p.setPen(QColor("#8f96a8"))
            p.drawText(r.adjusted(6, 4, -6, -4),
                       Qt.AlignmentFlag.AlignRight
                       | Qt.AlignmentFlag.AlignTop,
                       f"{int(self._zoom * 100)}%")



# ------------------------------------------------------------------
# 画布：显示图片 + 框取/标点/预览
# ------------------------------------------------------------------
class AreaGlowItem(QGraphicsItem):
    """在选区上盖一层循环流动的绿光（点击表格行时标出这只眼 / 这缕头发）。

    形状用 mask 的轮廓多边形，填充一条斜向渐变亮带；相位每帧前移，
    亮带就沿固定方向扫过选区。压在桌宠 pixmap 下面当子项，跟着摇摆一起转。
    """

    def __init__(self, path: QPainterPath):
        super().__init__()
        self._path = path
        self._rect = path.boundingRect().adjusted(-1.5, -1.5, 1.5, 1.5)
        self._phase = 0.0

    def boundingRect(self) -> QRectF:
        return self._rect

    def step(self, delta: float = 0.035):
        self._phase = (self._phase + delta) % 1.0
        self.update()

    def paint(self, p: QPainter, _opt, _widget=None):
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self._rect
        if r.width() < 1 or r.height() < 1:
            return
        # 斜向亮带：起点随相位从左侧扫到右侧，宽度约占选区 80%
        band = r.width() * 0.8
        x = r.left() - band + self._phase * (r.width() + band * 2)
        g = QLinearGradient(QPointF(x, r.top()),
                            QPointF(x + band, r.top() + r.height() * 0.55))
        g.setColorAt(0.0, QColor(60, 230, 145, 45))
        g.setColorAt(0.40, QColor(105, 255, 180, 135))
        g.setColorAt(0.52, QColor(220, 255, 238, 215))
        g.setColorAt(0.64, QColor(105, 255, 180, 135))
        g.setColorAt(1.0, QColor(60, 230, 145, 45))
        p.setPen(Qt.PenStyle.NoPen)
        p.save()
        p.setClipPath(self._path)
        p.fillRect(r, QBrush(g))
        p.restore()
        pen = QPen(QColor(130, 255, 195, 170))
        pen.setWidthF(max(1.0, min(r.width(), r.height()) * 0.02))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._path)


class PetPreview:
    """编辑器里那只桌宠：目光跟随鼠标 + 按时间轴眨眼 + 头发随风摆动。

    和桌面上的桌宠共用 anim 里的同一套逻辑，只是把结果直接画在画布上。
    每调一次 frame() 前进一帧：先取当前视线方向的底图（按 2px 量化缓存），
    再把闭眼补丁贴回眼框，最后过一遍发缕位移场。
    """

    def __init__(self, rgba, eyes, sockets, levels, wisps, blinks, cycle,
                 gaze_on: bool = True, hair_speed: float = 1.0,
                 hair_amp: float = 1.0, hair_stiff: float = 1.0,
                 hair_damp: float = 1.0, cloth_wisps=None):
        self.rgba = rgba
        self.eyes = eyes
        self.cycle = max(0.2, float(cycle))
        self.blinks = list(blinks)
        self.groups = group_eyes(eyes, blink_group_counts(blinks) or None)
        self.geos = []
        if gaze_on and eyes:
            try:
                self.geos = build_gaze_geos(rgba, eyes, sockets=sockets,
                                            levels=levels)
            except Exception as exc:  # 几何失败就只做眨眼与飘发
                print(f"[桌宠] 视线几何构建失败：{exc}")
        # 每个眼组的半闭 / 全闭补丁只渲一次（转灰度找肤色挺贵）
        self.patches = {}
        h, w = rgba.shape[:2]
        for gi, group in enumerate(self.groups):
            gx0, gy0, gx1, gy1 = eye_group_bbox(group)
            gx0, gy0 = max(0, int(gx0)), max(0, int(gy0))
            gx1, gy1 = min(w, int(gx1) + 1), min(h, int(gy1) + 1)
            for cover in (0.55, 1.0):
                one = make_blink_frames(rgba, group, covers=(cover,))[0]
                self.patches[(gi, cover)] = (gx0, gy0, one[gy0:gy1, gx0:gx1])
        self.hair = (HairField(wisps, rgba, w, h, wind_speed=hair_speed,
                               amp=hair_amp, stiffness=hair_stiff,
                               damping=hair_damp) if wisps else None)
        self.cloth = (HairField(cloth_wisps, rgba, w, h, wind_speed=hair_speed,
                                amp=hair_amp, stiffness=hair_stiff,
                                damping=hair_damp) if cloth_wisps else None)
        self._gaze_cache: dict[tuple[int, int], np.ndarray] = {}
        self._gaze_order: list[tuple[int, int]] = []
        # 表情状态机：半眼 / 惊讶 / 单侧眨眼偶尔来一下，和桌面版同一个池子
        self.expr = None
        self.expr_bank = None
        self._expr_cache: dict[str, np.ndarray] = {}
        try:
            if self.geos:
                self.expr_bank = build_expr_bank(rgba, self.geos)
            if self.expr_bank is not None:
                self.expr = ExprState(idle_pool=('half', 'wink_l', 'wink_r'),
                                      idle_ms=(3500, 9000), hold_ms=1500)
        except Exception as exc:
            print(f"[桌宠] 表情贴片构建失败：{exc}")
        self._nx = self._ny = 0.0
        self._t = 0.0

    def look(self, nx: float, ny: float):
        """鼠标在画布里的归一化位置：(-1, -1) 左上，(1, 1) 右下。"""
        self._nx, self._ny = float(nx), float(ny)

    def _gaze_base(self) -> np.ndarray:
        if not self.geos:
            return self.rgba
        dx = int(round(self._nx * 6.0 / 2)) * 2
        dy = int(round(self._ny * 6.0 / 2)) * 2
        key = (dx, dy)
        base = self._gaze_cache.get(key)
        if base is None:
            base = gaze_frame(self.rgba, self.eyes, dx, dy, geos=self.geos)
            self._gaze_cache[key] = base
            self._gaze_order.append(key)
            if len(self._gaze_order) > 9:
                self._gaze_cache.pop(self._gaze_order.pop(0), None)
        return base

    def set_sway_params(self, hair_params, cloth_params):
        """逐区域幅度 / 方向 / 偏置就地生效（不重建位移场，拖动不卡）。

        `apply_params` 只吃 (amp, dir)；bias 直接改已建状态上的浮点数，
        因此三个参数都能在不重建引擎实例的前提下即时预览。
        """
        for field, params in ((self.hair, hair_params),
                              (self.cloth, cloth_params)):
            if field is None:
                continue
            params = params or []
            field.apply_params([(p[0], p[1]) for p in params])
            for s in field.items:
                i = s.src_index
                if not (0 <= i < len(params)):
                    continue
                p = params[i]
                b = p[2] if len(p) > 2 else 0.0
                try:
                    lo, hi = SWAY_RANGES["bias"]
                    s.bias = min(hi, max(lo, float(b)))
                except (TypeError, ValueError):
                    s.bias = 0.0

    def frame(self, dt: float = 0.05) -> np.ndarray:
        """前进一帧，返回这一帧的 RGBA。"""
        if self.expr is not None:
            self.expr.tick()
        t = self._t
        if self.blinks:
            self._t = (self._t + dt) % self.cycle
        out = None
        # 相位统一走 blink_phases()（同一套 timeline_phase 切分），预览不再自算
        phases = blink_phases(self.blinks, self.cycle, t) if self.blinks else {}
        half_groups = {b.group_no for b in self.blinks if b.half}
        half_img = None
        if 0 in phases.values() and self.expr_bank is not None:
            half_img = self.expr_bank.apply(self.rgba, 'half')
        for gi, ph in phases.items():
            if gi > len(self.groups):
                continue
            if out is None:
                out = self._gaze_base().copy()
            gx0, gy0, ref = self.patches[(gi - 1, 1.0)]
            if ph == 0 and gi in half_groups and half_img is not None:
                ph_h, pw = ref.shape[:2]
                piece = half_img[gy0:gy0 + ph_h, gx0:gx0 + pw]
            else:
                _, _, piece = self.patches[(gi - 1, 0.55 if ph == 0 else 1.0)]
            ph_h, pw = piece.shape[:2]
            out[gy0:gy0 + ph_h, gx0:gx0 + pw] = piece
        if out is None:
            st = self.expr.state if self.expr is not None else 'normal'
            if st != 'normal':
                out = self._expr_frame(st)     # 整块盖住眼睛，不再叠视线
            else:
                out = self._gaze_base()
        for f in (self.hair, self.cloth):
            if f is not None:
                f.step(dt, 0.0, 0.0)
                out = f.swing(out)
        return out

    def _expr_frame(self, state: str) -> np.ndarray:
        """某个表情状态的整帧（按状态缓存，normal 不走这里）。"""
        if state not in self._expr_cache:
            self._expr_cache[state] = self.expr_bank.apply(self.rgba, state)
        return self._expr_cache[state]


class ImageCanvas(QGraphicsView):
    # 画布拦下了 Qt 的拖放事件，不转发的话主窗口收不到「拖图进来」
    image_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.accept_image_drop = False   # 只有主界面打开，避免影响其它用画布的地方
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        # 缩放锚点由 zoom_by 自己算（见那里注释），这里关掉 QGraphicsView 的
        # AnchorUnderMouse，免得它用内部记录的鼠标位置把画面再挪一次
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setRenderHints(QPainter.RenderHint.Antialiasing
                            | QPainter.RenderHint.SmoothPixmapTransform)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setBackgroundBrush(QColor("#2b2b2b"))

        self.pix_item = None
        self._base_pixmap: QPixmap | None = None
        self.done = None          # 由外部赋值的回调（value -> None）
        self.mode = "view"
        self._auto_fit = True      # 桌宠预览自动居中；用户手动放大后不再被 resize 拽回去
        self.allow_skip = False
        self.full_key = True
        self.box_color = "lime"

        self._box: tuple | None = None
        self._corners: list[list[int]] = []
        self._points: list[list[int]] = []
        self._overlays: list = []
        self._eye_boxes: list = []      # 已确认的眼睛框（旧拖框模式，保留兼容）
        self._eye_masks: list[np.ndarray] = []   # 已确认的眼眶 mask（整幅图坐标）
        self._eye_levels: list[str] = []         # 与 mask 一一对应的处理档位
        self.eye_level = "auto"                  # 当前选择：新画的眼用哪一档
        self._eye_pts: list[list[int]] = []      # 当前眼眶多边形的顶点 [x, y]
        self._drag_start = None
        self._drag_rect = None
        self._panning = False
        self._pan_pos = QPointF()
        self._pan_moved = 0.0    # 本次拖动累计位移，用来区分「右键拖动」和「右键单击」

        # 小桌子模式：左手光标抓起桌宠，像桌面桌宠一样拖着走
        self._hand_drag = False
        self._hand_dx = 0.0
        self._hand_dy = 0.0      # 按下时鼠标与桌宠的偏移，拖动不跳一下
        self._hand_vy = 0.0
        self._hand_prev_y = 0.0
        self._hand_prev_t = 0.0

        # 多边形发缕：mask + 发根（旋转中心）+ 发梢
        self._hair_polys: list[dict] = []
        self._hair_pts: list[list[int]] = []

        # 效果预览：多帧循环播放，u = 回退、s = 完成
        self._frames: list[QPixmap] = []
        self._frame_i = 0
        self._preview_live = None     # 可选：按鼠标实时渲染帧 (idx, nx, ny) -> QPixmap
        self._preview_n = 0
        self._gaze_nx = 0.0
        self._gaze_ny = 0.0
        self._ptimer = QTimer(self)
        self._ptimer.timeout.connect(self._next_frame)

        # 桌宠原尺寸预览：mode == "pet" 时按身体摇摆角度旋转
        self._pet_rots: list[float] = []   # 非空 = 正在摇摆（只当开关用）
        self._pet_i = 0
        # 摇摆按真实时间取值：固定 30fps 出场，慢速时每帧只挪一点，不会一格一格跳
        self._sway_amp = 0.0
        self._sway_period = 5.6
        self._sway_t0 = 0.0
        # 小桌子 + 重力：只在托盘模式下生效，桌宠从上方落到桌面上
        self._table_on = False
        self._table_items: list = []
        self._fall = 1.0                 # 下落系数：越大掉得越快，0 = 悬空不落
        self._bounce = 0.45              # 回弹系数：落到桌面反弹多少，0 = 不弹
        self._plat = 0.6                 # 桌长：当前窗口显示宽度的 60%（100% = 铺满窗口）
        self._grav_y = 0.0               # 相对落点的竖直偏移（负数 = 还在空中）
        self._grav_vy = 0.0
        self._grav_landed = False
        self._grav_x = 0.0               # 在平台上的横向偏移（0 = 平台正中心）
        self._grav_vx = 0.0              # 横向速度：甩一下会顺着平台滑行（和桌面版一样）
        self._plat_w = 0.0               # 平台宽度（场景坐标）
        # 选区高亮：点表格行时在桌宠上盖一层流动绿光
        self._glow_item: AreaGlowItem | None = None
        self._glow_timer = QTimer(self)
        self._glow_timer.timeout.connect(self._tick_glow)
        # 桌宠逐帧渲染：目光 / 眨眼 / 头发飘动，和摇摆定时器分开
        self._pet_live = None
        self._pet_h = 0
        self._ftimer = QTimer(self)
        self._ftimer.timeout.connect(self._next_pet_frame)
        # 画布底色：淡天空蓝 + 稀疏彩色小圆点，桌宠居中时四周柔和又不单调
        self.setBackgroundBrush(QBrush(cute_dot_tile()))
        # 空状态：没选图时给一个看得懂的入口
        self.empty_hint = QLabel(
            "<div style='font-size:16px;font-weight:700;color:#3e4a5c'>"
            "把白底图拖到这里</div>"
            "<div style='color:#8d99a8;margin-top:6px'>"
            "或点左上角「选择图片」开始</div>",
            self.viewport())
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.empty_hint.setStyleSheet(
            "background: rgba(255,255,255,215);"
            "border: 2px dashed #cfe3f5; border-radius: 18px; padding: 18px;")
        self.empty_hint.show()

        # 小桌子打开时，画布右下角浮一条「桌长」滑杆；最右 = 整个窗口宽度
        self.plat_changed = None
        self.plat_bar = QWidget(self.viewport())
        self.plat_bar.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True)
        self.plat_bar.setStyleSheet(
            "QWidget { background: rgba(255,255,255,235);"
            " border: 2px solid #e3ecf9; border-radius: 14px; }"
            "QLabel { color: #58708a; font-weight: 600;"
            " background: transparent; }"
            "QSlider::groove:horizontal { height: 6px; background: #e8f2fb;"
            " border-radius: 3px; }"
            "QSlider::sub-page:horizontal { background: #62cdb8;"
            " border-radius: 3px; }"
            "QSlider::handle:horizontal { width: 14px; height: 14px;"
            " margin: -5px 0; border-radius: 7px; background: #ffffff;"
            " border: 2px solid #56bda8; }")
        pl_lay = QHBoxLayout(self.plat_bar)
        pl_lay.setContentsMargins(12, 5, 12, 5)
        pl_lay.setSpacing(10)
        pl_cap = QLabel("桌长")
        self.plat_slider = QSlider(Qt.Orientation.Horizontal)
        self.plat_slider.setRange(10, 100)
        self.plat_slider.setSingleStep(5)
        self.plat_slider.setPageStep(10)
        self.plat_slider.setFixedWidth(150)
        self.plat_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plat_slider.setToolTip("拖动调整小桌子平台长度；最右 = 整个窗口宽度")
        self.plat_pct = QLabel("60%")
        self.plat_pct.setFixedWidth(46)
        self.plat_pct.setAlignment(Qt.AlignmentFlag.AlignRight
                                   | Qt.AlignmentFlag.AlignVCenter)
        pl_lay.addWidget(pl_cap)
        pl_lay.addWidget(self.plat_slider)
        pl_lay.addWidget(self.plat_pct)
        self.plat_slider.valueChanged.connect(self._on_plat_slider)
        self.plat_bar.hide()

    # ---------- 选区高亮 ----------
    def show_highlight(self, mask: np.ndarray | None):
        """在桌宠预览上高亮一块选区（mask 与素材同尺寸，裁切图坐标）。

        只在 mode == "pet" 时生效：标注界面里画的是裁切原图，坐标尺度不同。
        """
        self.clear_highlight()
        if mask is None or self.pix_item is None or self.mode != "pet":
            return
        base = self._base_pixmap
        if base is None or base.isNull() or mask.shape[1] == 0:
            return
        m = np.ascontiguousarray(mask.astype(np.uint8))
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return
        k = base.width() / float(mask.shape[1])
        path = QPainterPath()
        for c in contours:
            if len(c) < 3:
                continue
            poly = QPolygonF([QPointF(float(pt[0][0]) * k,
                                      float(pt[0][1]) * k) for pt in c])
            path.addPolygon(poly)
            path.closeSubpath()
        if path.isEmpty():
            return
        item = AreaGlowItem(path)
        item.setParentItem(self.pix_item)
        self._glow_item = item
        self._glow_timer.start(45)

    def clear_highlight(self):
        self._glow_timer.stop()
        if self._glow_item is not None:
            if self._glow_item.scene() is not None:
                self._scene.removeItem(self._glow_item)
            self._glow_item = None

    def _tick_glow(self):
        if self._glow_item is None:
            self._glow_timer.stop()
            return
        self._glow_item.step()

    # ---------- 图片 ----------
    def set_image(self, rgb: np.ndarray):
        self.stop_preview()
        self.clear_highlight()
        self._pet_rots = []
        self._ptimer.stop()
        self._table_on = False
        self._table_items = []
        self._grav_y = self._grav_vy = 0.0
        self._grav_landed = False
        self._grav_x = 0.0
        self._plat_w = 0.0
        self._hand_drag = False
        self.mode = "view"
        self._base_pixmap = QPixmap.fromImage(qimage(rgb))
        self._scene.clear()
        if hasattr(self, "empty_hint"):
            self.empty_hint.hide()
        self._overlays = []
        self.pix_item = self._scene.addPixmap(self._base_pixmap)
        h, w = rgb.shape[:2]
        self._scene.setSceneRect(0, 0, w, h)
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self._sync_table_cursor()
        self._show_plat_bar(False)
        self.setFocus()
        self._zoom_notify()

    def fit(self):
        if self.pix_item is not None:
            pm = self._base_pixmap
            r = (QRectF(0, 0, pm.width(), pm.height()) if pm is not None
                 and not pm.isNull() else self._scene.sceneRect())
            self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)
            self._auto_fit = True
            self._zoom_notify()
            self._resize_plat_for_zoom()

    def _zoom_notify(self):
        hook = getattr(self, "zoom_hook", None)
        if callable(hook):
            hook(int(round(self.transform().m11() * 100)))

    def _resize_plat_for_zoom(self):
        """缩放 / 视口变了：按新窗口重算桌板世界宽度，保持「桌长」的屏幕比例。"""
        if not self._table_on or self._base_pixmap is None:
            return
        self._plat_w = 0.0
        self._build_table(center=False)

    def zoom_by(self, factor: float, anchor: QPointF | None = None):
        """放大/缩小，anchor 是视口坐标（默认视口中心），最小缩到 5%。

        QGraphicsView 自带的 AnchorUnderMouse 依赖它内部记录的鼠标位置，
        滚轮缩放时经常失效（内容刚比视口小、滚动条没有行程时尤其明显），
        表现就是放大后图片一直往一个角落跑。这里自己算锚点：缩放前后把
        锚点下的场景坐标挪回同一屏幕位置。
        """
        cur = self.transform().m11()
        if cur * factor < 0.05:
            return
        vp = self.viewport()
        if anchor is None:
            anchor = QPointF(vp.width() / 2.0, vp.height() / 2.0)
        old = self.mapToScene(anchor.toPoint())
        self.scale(factor, factor)
        # 滚动条行程/视口尺寸都是缩放后才更新的（滚动条一出现视口还会变窄），
        # 一遍常常对不齐，重复几遍把锚点下的场景坐标挪回原来的屏幕位置
        for _ in range(3):
            k = self.transform().m11()
            cur = self.mapToScene(anchor.toPoint())
            dx, dy = cur.x() - old.x(), cur.y() - old.y()
            if abs(dx) < 0.5 and abs(dy) < 0.5:
                break
            self.horizontalScrollBar().setValue(int(round(
                self.horizontalScrollBar().value() - dx * k)))
            self.verticalScrollBar().setValue(int(round(
                self.verticalScrollBar().value() - dy * k)))
        self._auto_fit = False
        self._zoom_notify()
        self._resize_plat_for_zoom()   # 桌长按窗口比例，缩放后要按新镜头重算

    def wheelEvent(self, event):
        """滚轮缩放（以鼠标位置为锚点）；触控板没有 angleDelta 时用 pixelDelta。"""
        dy = event.angleDelta().y() or event.pixelDelta().y()
        if dy == 0:
            return
        self.zoom_by(1.15 if dy > 0 else 1 / 1.15, anchor=event.position())
        event.accept()

    # ---------- 阶段 ----------
    def enter_mode(self, mode: str, box=None, points=None,
                   allow_skip=False, full_key=True, color="lime", on_done=None,
                   band=24, boxes=None, masks=None, levels=None, hair=None):
        """清空旧标注，进入指定交互模式。on_done(value) 在确认/取消/跳过时调用。

        boxes：已确认的眼睛框列表（旧拖框模式）。
        masks：已确认的眼眶 mask 列表；levels 与之一一对应的处理档位。
        """
        self.mode = mode
        self.clear_highlight()
        self.allow_skip = allow_skip
        self.full_key = full_key
        self.box_color = color
        self.band = int(band)
        self.done = on_done
        self._corners = []
        self._points = [list(p) for p in points] if points else []
        self._eye_boxes = boxes if boxes is not None else []
        self._eye_masks = list(masks) if masks else []
        self._eye_levels = ([str(v) for v in levels] if levels
                            else ["auto"] * len(self._eye_masks))
        self._eye_pts = []
        self._hair_polys = list(hair) if hair else []
        self._hair_pts = []
        self._drag_start = None
        self._drag_rect = None
        self._clear_overlays()
        if self._base_pixmap is not None:
            self.pix_item.setPixmap(self._base_pixmap)
        if box:
            self._box = tuple(int(v) for v in box)
            self._draw_box(self._box)
        else:
            self._box = None
        if mode == "points":
            for i, p in enumerate(self._points, 1):
                self._draw_point(p[0], p[1], p[2], i)
        if mode == "eyes":
            self._redraw_eye_mode()
            self._notify_eye_rows()
        if mode in ("hair", "cloth"):
            self._redraw_hair_mode()
        if mode == "view":
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
        if mode in ("hair", "cloth"):
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().unsetCursor()
        self.setFocus()

    def set_idle(self):
        self._ptimer.stop()
        self._frames = []
        self.mode = "view"
        self.done = None
        self.viewport().unsetCursor()
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

    # ---------- 效果预览 ----------
    def start_preview(self, frames: list[QPixmap], on_done, interval: int = 80,
                      live=None):
        """循环播放一组帧；u = 回退、s = 完成、ESC = 取消。

        live(idx, nx, ny) -> QPixmap：按鼠标位置实时渲染（用于视线跟随预览），
        nx/ny 为 -1~1 的归一化偏移；传 None 则只播静态帧。
        """
        self.stop_preview()
        self.clear_highlight()
        self.mode = "preview"
        self.done = on_done
        self._frames = list(frames)
        self._frame_i = 0
        self._preview_live = live
        self._preview_n = len(self._frames)
        self._gaze_nx = 0.0
        self._gaze_ny = 0.0
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.viewport().setMouseTracking(live is not None)
        self.viewport().unsetCursor()
        pm = None
        if self._frames:
            pm = live(0, 0.0, 0.0) if live is not None else self._frames[0]
            if pm is not None and not pm.isNull():
                self.pix_item.setPixmap(pm)
            if self._preview_n > 1:
                self._ptimer.start(max(20, int(interval)))
        self.setFocus()

    def stop_preview(self):
        self._ptimer.stop()
        self._ftimer.stop()
        self._pet_live = None
        self._pet_h = 0
        self._frames = []
        self._preview_live = None
        self._preview_n = 0
        self.viewport().setMouseTracking(False)

    def _next_frame(self):
        if self.mode == "pet":
            if self._table_on and not self._grav_landed and not self._hand_drag:
                self._step_gravity()
            if self._pet_rots and self._sway_period > 0:
                # 按真实时间算角度：同一套 30fps 定时器下，快慢都连续
                t = time.monotonic() - self._sway_t0
                self.pix_item.setRotation(
                    self._sway_amp * math.sin(2 * math.pi * t / self._sway_period))
            if (not self._pet_rots and not self._hand_drag
                    and (not self._table_on or self._grav_landed)):
                self._ptimer.stop()     # 不摇、也落稳了，就别空转
            return
        if not self._frames:
            return
        n = max(1, self._preview_n or len(self._frames))
        self._frame_i = (self._frame_i + 1) % n
        if self._preview_live is not None:
            pm = self._preview_live(self._frame_i, self._gaze_nx, self._gaze_ny)
            if pm is not None and not pm.isNull():
                self.pix_item.setPixmap(pm)
            return
        self.pix_item.setPixmap(self._frames[self._frame_i])

    def _next_pet_frame(self):
        """桌宠逐帧渲染：目光 / 眨眼 / 头发飘动都由 live 每次现算。"""
        if self.mode != "pet" or self._pet_live is None:
            self._ftimer.stop()
            return
        pm = self._pet_pixmap(self._pet_live.frame())
        if pm is not None:
            self.pix_item.setPixmap(pm)

    def refresh_pet(self):
        """立刻重画一帧：只改了逐区域幅度/方向时，不必重建整个渲染引擎。"""
        self._next_pet_frame()

    def _pet_pixmap(self, arr):
        if arr is None:
            return None
        pm = QPixmap.fromImage(qimage_rgba(arr))
        if pm.isNull():
            return None
        if self._pet_h and pm.height() > self._pet_h:
            pm = pm.scaledToHeight(max(24, int(self._pet_h)),
                                   Qt.TransformationMode.SmoothTransformation)
        return pm

    # ---------- 桌宠原尺寸预览 ----------
    def show_pet(self, rgba: np.ndarray, height_px: int = 380,
                 animate: bool = True, live=None, frame_ms=None,
                 sway_deg: float = 2.4, sway_speed: float = 1.0):
        """按桌宠实际显示高度居中显示；animate 时绕脚底左右摇摆。

        live 是逐帧渲染器（带 .frame() / .look()），给了就按 frame_ms
        循环出图：目光跟随鼠标、眨眼、头发飘动都在桌宠身上直接生效。
        """
        pm = QPixmap.fromImage(qimage_rgba(rgba))
        if pm.isNull():
            return
        # 重建前记下重力状态：调动作参数时宠物接着往下掉，不要回到桌面上方重落
        prev_grav = ((self._grav_x, self._grav_y, self._grav_vy,
                      self._grav_landed, self._grav_vx)
                     if self._table_on else None)
        # 先定显示高度，再让 live 出首帧：_pet_pixmap 靠 _pet_h 缩放，
        # 顺序反了（stop_preview 会把 _pet_h 清 0）首帧就会按素材原始尺寸铺开
        target_h = pm.height()
        if height_px and target_h > height_px:
            target_h = max(24, int(height_px))
        self.stop_preview()
        self._pet_h = target_h
        if live is not None:
            pm = self._pet_pixmap(live.frame()) or pm
        if pm.height() != target_h:
            pm = pm.scaledToHeight(
                target_h, Qt.TransformationMode.SmoothTransformation)
        self.clear_highlight()
        self._scene.clear()
        self._overlays = []
        self._table_items = []          # 旧桌子随 scene.clear() 一起没了
        if (self._base_pixmap is None
                or self._base_pixmap.size() != pm.size()):
            self._plat_w = 0.0          # 换了一张图 = 换了个世界，平台按新尺寸重定
        self._base_pixmap = pm
        self.pix_item = self._scene.addPixmap(pm)
        self.pix_item.setTransformOriginPoint(pm.width() / 2.0,
                                              pm.height() * 0.94)
        self._scene.setSceneRect(0, 0, pm.width(), pm.height())
        self.mode = "pet"
        self.done = None
        self._auto_fit = True
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.viewport().unsetCursor()
        self._center_pet()
        self._pet_h = pm.height()
        self._pet_live = live
        amp = max(0.0, float(sway_deg))
        speed = max(0.0, float(sway_speed))
        was_swaying = bool(self._pet_rots)
        self._sway_amp = amp
        self._sway_period = max(0.6, 5.6 / speed) if speed > 0 else 0.0
        self._pet_rots = [amp] if animate and amp > 0 and speed > 0 else []
        self._pet_i = 0
        if self._pet_rots:
            # 接着原来的相位摆：调参数重建时不要从 0° 重新起步，
            # 否则小角度 + 长周期会看着像「卡住不动」
            if not was_swaying:
                self._sway_t0 = time.monotonic()
            self.pix_item.setRotation(self._sway_amp * math.sin(
                2 * math.pi * (time.monotonic() - self._sway_t0) / self._sway_period))
        # 小桌子：重建时沿用落点 / 速度，桌子一直待在脚下
        if self._table_on:
            if prev_grav is None:
                self._grav_x = 0.0
                self._grav_y = -self._drop_dist()
                self._grav_vy = 0.0
                self._grav_vx = 0.0
                self._grav_landed = False
            else:
                (self._grav_x, self._grav_y,
                 self._grav_vy, self._grav_landed, self._grav_vx) = prev_grav
            self._plat_w = 0.0     # 换图 / 缩放后按新窗口重算桌长
            self._build_table()
            self.pix_item.setPos(self._grav_x, self._grav_y)
        if self._pet_rots or (self._table_on and not self._grav_landed):
            self._ptimer.start(33)      # 固定 30fps：慢速也平滑，快速也不会丢帧
        else:
            self._ptimer.stop()
        if live is not None:
            self.viewport().setMouseTracking(True)
            self._ftimer.start(max(30, int(frame_ms or 50)))
        self._hand_drag = False
        self._sync_table_cursor()
        self.setFocus()

    def _center_pet(self):
        """桌宠原尺寸居中：放得下就 1:1，放不下才等比缩小。"""
        pm = self._base_pixmap
        if pm is None or pm.isNull():
            return
        vs = self.viewport().size()
        k = min(1.0, vs.width() / pm.width(), vs.height() / pm.height())
        self.resetTransform()
        for _ in range(4):  # 缩放后滚动范围才准，重复几次保证真正居中
            self.scale(k, k)
            self.centerOn(pm.width() / 2.0, pm.height() / 2.0)
        self._zoom_notify()

    # ---------- 小桌子 / 重力 ----------
    @property
    def table_on(self) -> bool:
        return self._table_on

    def set_fall(self, fall: float):
        """下落系数：加速度倍率，0 = 悬空不落。"""
        try:
            self._fall = max(0.0, float(fall))
        except (TypeError, ValueError):
            self._fall = 1.0

    def set_bounce(self, bounce: float):
        """回弹系数：落地时反弹速度的倍率，0 = 直接停住，1 = 原速弹回。"""
        try:
            self._bounce = max(0.0, min(1.0, float(bounce)))
        except (TypeError, ValueError):
            self._bounce = 0.45

    def _on_plat_slider(self, value: int):
        """右下角「桌长」滑杆：直接重画平台，并通知外面同步到设置里的数值。"""
        self.set_plat(value / 100.0)
        if callable(self.plat_changed):
            self.plat_changed(value / 100.0)

    def _sync_plat_ui(self, plat: float):
        """把当前平台比例同步到右下角滑杆（滑杆上限 100% = 整个窗口宽度）。"""
        slider = getattr(self, "plat_slider", None)
        if slider is None:
            return
        pct = int(round(float(plat) * 100))
        slider.blockSignals(True)
        slider.setValue(max(10, min(100, pct)))
        slider.blockSignals(False)
        self.plat_pct.setText(f"{pct}%")

    def _place_plat_bar(self):
        """贴在画布视口右下角；缩放 / 改窗口大小都保持在角落。"""
        bar = getattr(self, "plat_bar", None)
        if bar is None or not bar.isVisible():
            return
        bar.adjustSize()
        vp = self.viewport()
        bar.move(max(8, vp.width() - bar.width() - 16),
                 max(8, vp.height() - bar.height() - 16))

    def _show_plat_bar(self, on: bool):
        bar = getattr(self, "plat_bar", None)
        if bar is None:
            return
        if not on:
            bar.hide()
            return
        self._sync_plat_ui(self._plat)
        bar.show()
        self._place_plat_bar()      # 先显示再量尺寸，否则拿到的是默认 0,0
        bar.raise_()

    def set_plat(self, plat: float):
        """桌长：占当前窗口显示宽度的比例（0.1 ~ 20.0），100% = 正好铺满窗口。"""
        try:
            v = max(0.1, min(20.0, float(plat)))
        except (TypeError, ValueError):
            v = 0.6
        self._sync_plat_ui(v)      # 设置面板改了也同步右下角滑杆
        if abs(v - self._plat) < 1e-6:
            return
        self._plat = v
        self._plat_w = 0.0         # 宽度变了，重新按新比例定一次世界尺寸
        if self._table_on:
            self._build_table(center=False)   # 开着桌子时立刻按新宽度重画

    def set_table(self, on: bool, fall: float | None = None) -> bool:
        """开 / 关小桌子重力。返回 False 表示当前没有桌宠可放。"""
        if fall is not None:
            self.set_fall(fall)
        if on and (self.mode != "pet" or self.pix_item is None):
            return False
        if bool(on) == self._table_on:
            return True
        self._table_on = bool(on)
        if self._table_on:
            # 初始悬在桌面上方、正中心，松手即落
            self._grav_x = 0.0
            self._grav_y = -self._drop_dist()
            self._grav_vy = 0.0
            self._grav_vx = 0.0
            self._grav_landed = False
            self._plat_w = 0.0         # 开桌时按当前世界尺寸定一次平台宽度
            self._build_table()
            self.pix_item.setPos(self._grav_x, self._grav_y)
            self._ptimer.start(33)
            self._sync_table_cursor()
            self._show_plat_bar(True)     # 开桌才给「桌长」滑杆
        else:
            self._clear_table()
            self._plat_w = 0.0
            self._grav_x = 0.0
            self._grav_y = self._grav_vy = 0.0
            self._grav_vx = 0.0
            self._grav_landed = False
            self._hand_drag = False
            if self.pix_item is not None:
                self.pix_item.setPos(0.0, 0.0)
            if not self._pet_rots:
                self._ptimer.stop()
            self._sync_table_cursor()
            self._show_plat_bar(False)
        return True

    def _drop_dist(self) -> float:
        """起落高度：和小桌子一起按桌宠身高缩放。"""
        h = self._base_pixmap.height() if self._base_pixmap else 320
        return max(48.0, h * 0.42)

    def _step_gravity(self):
        """一帧重力积分：撞到平台按回弹系数反弹；掉出平台落到画布底部再跳回正中心。"""
        dt = 0.033
        acc = max(500.0, (self._base_pixmap.height() if self._base_pixmap else 320) * 5.0)
        acc *= self._fall
        # 横向：甩一下顺着平台滑行，阻尼和桌面版一致（exp(-2.4*dt)），慢下来就停住
        if self._grav_vx:
            self._grav_x += self._grav_vx * dt
            self._grav_vx *= math.exp(-2.4 * dt)
            if abs(self._grav_vx) < 12.0:
                self._grav_vx = 0.0
        if acc > 0:
            self._grav_vy += acc * dt
            self._grav_y += self._grav_vy * dt
        if self._grav_y >= 0.0:
            if self._on_platform():
                impact = self._grav_vy
                if impact > 140.0 and self._bounce > 0.02:
                    # 撞平台：速度反向并打折扣，弹起来再落，几次后自然停稳
                    self._grav_y = 0.0
                    self._grav_vy = -impact * self._bounce
                    self._grav_landed = False
                else:
                    self._grav_y = 0.0
                    self._grav_vy = 0.0
                    self._grav_landed = True
            elif self._grav_y >= self._fall_bottom():
                # 已经掉出画布底部：这时才跳回平台正中心，再从一点点高度落稳
                self._respawn_center()
                self._ptimer.start(33)
                return
        self.pix_item.setPos(self._grav_x, self._grav_y)

    def _on_platform(self) -> bool:
        """脚底中心是否还压在平台上（留一点边缘余量，能站在边上）。"""
        if self._plat_w <= 0.0:
            return True
        w = self._base_pixmap.width() if self._base_pixmap else 320
        margin = min(w * 0.06, self._plat_w * 0.2)
        return abs(self._grav_x) <= self._plat_w / 2.0 - margin

    def _fall_bottom(self) -> float:
        """画布可视底部的场景 y：桌宠整个掉到这下面才算「落到底」。"""
        h = self._base_pixmap.height() if self._base_pixmap else 320.0
        try:
            bottom = self.mapToScene(self.viewport().rect()).boundingRect().bottom()
        except RuntimeError:
            bottom = 0.0
        return max(float(bottom), h * 1.15, 1.0)

    def _respawn_center(self):
        """落到画布底部后回到平台正中心：留一小段落差，落地有个「跳回来」的反馈。"""
        h = self._base_pixmap.height() if self._base_pixmap else 320
        self._grav_x = 0.0
        self._grav_y = -min(36.0, h * 0.12)
        self._grav_vy = 0.0
        self._grav_vx = 0.0
        self._grav_landed = False
        if self.pix_item is not None:
            self.pix_item.setPos(0.0, self._grav_y)

    def _build_table(self, center: bool = True):
        """在桌宠脚下画一张木平台（桌板 + 两条腿）。

        桌长按「当前窗口显示宽度」算：100% 永远刚好铺满窗口，5% 缩放下也一样。
        场景坐标里的世界宽度 = 视口宽度 × 百分比 ÷ 当前缩放，缩放 / 改窗口
        后会重算一次，所以桌板在屏幕上的长度始终是窗口的同一比例。
        """
        pm = self._base_pixmap
        if pm is None or pm.isNull() or self.pix_item is None:
            return
        self._clear_table()
        w, h = float(pm.width()), float(pm.height())
        if self._plat_w <= 0:
            # 100% = 当前缩放下的整个窗口宽度：先取视口宽度，再按缩放折回场景坐标。
            # 这样缩到 5% 时拖到最右，桌板在屏幕上依然铺满窗口。
            try:
                vw = float(self.viewport().width())
            except RuntimeError:
                vw = float(self.width())
            zoom = self.transform().m11()
            if zoom <= 1e-6:
                zoom = 1.0
            # 最窄也略宽过桌宠，否则桌板会被桌宠整个挡住、只剩两条腿
            self._plat_w = max(w * 0.55, vw * self._plat / zoom)
        tw = self._plat_w
        th = min(h * 0.10, max(8.0, h * 0.026, tw * 0.055))
        leg_h = max(26.0, h * 0.10, th * 1.6)
        leg_w = max(10.0, th * 1.2)
        x = (w - tw) / 2.0          # 平台中心 = 桌宠脚下中心

        wood = QColor("#e7b98c")
        wood_dark = QColor("#c9946a")
        # 脚底大约在 94% 高度（与旋转原点一致），平台面就画在这条线上，略高一点像踩住
        surf = h * 0.94 - th * 0.15

        top = QPainterPath()
        top.addRoundedRect(QRectF(x, surf, tw, th), th / 2.0, th / 2.0)
        it = self._scene.addPath(top, QPen(wood_dark, 2.0), QBrush(wood))
        it.setZValue(-1)
        self._table_items.append(it)

        for lx in (x + tw * 0.14, x + tw * 0.86 - leg_w):
            leg = QPainterPath()
            leg.addRoundedRect(
                QRectF(lx, surf + th * 0.9, leg_w, leg_h), leg_w / 2.0, leg_w / 2.0)
            it = self._scene.addPath(leg, QPen(wood_dark, 1.5), QBrush(wood_dark))
            it.setZValue(-1)
            self._table_items.append(it)

        if center:
            self.centerOn(w / 2.0, h / 2.0)     # 平台变宽后别把桌宠挤出视野

    def _clear_table(self):
        for it in self._table_items:
            with contextlib.suppress(RuntimeError, ValueError):
                if it.scene() is not None:
                    self._scene.removeItem(it)
        self._table_items = []
        if self._base_pixmap is not None and not self._base_pixmap.isNull():
            self._scene.setSceneRect(
                0, 0, self._base_pixmap.width(), self._base_pixmap.height())

    def _sync_table_cursor(self):
        """小桌子模式用一手光标：平时张开，抓起桌宠时握紧。"""
        if self.mode == "pet" and self._table_on:
            self.setCursor(Qt.CursorShape.ClosedHandCursor if self._hand_drag
                           else Qt.CursorShape.OpenHandCursor)
        elif not self._panning:
            self.unsetCursor()

    def _grab_pet(self, event):
        """左手按下：抓住桌宠，断开重力，记下鼠标与它的纵向偏移。"""
        if not (self.mode == "pet" and self._table_on
                and self.pix_item is not None):
            return False
        p = self.mapToScene(event.position().toPoint())
        self._hand_drag = True
        self._hand_dx = self._grav_x - p.x()   # 按住哪儿都不跳一下
        self._hand_dy = self._grav_y - p.y()
        self._hand_vy = 0.0
        self._hand_vx = 0.0
        self._hand_prev_y = self._grav_y
        self._hand_prev_x = self._grav_x
        self._hand_prev_t = time.monotonic()
        self._grav_landed = False
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def _drag_pet(self, event):
        """拖动桌宠：拖到哪跟到哪，往上拎；最低停在平台面。"""
        if not self._hand_drag:
            return False
        p = self.mapToScene(event.position().toPoint())
        x = p.x() + self._hand_dx
        y = min(0.0, p.y() + self._hand_dy)
        now = time.monotonic()
        dt = max(1e-3, now - self._hand_prev_t)
        inst = (y - self._hand_prev_y) / dt
        self._hand_vy = 0.6 * self._hand_vy + 0.4 * inst   # 松手时的初速度
        inst_x = (x - self._hand_prev_x) / dt
        self._hand_vx = 0.6 * self._hand_vx + 0.4 * inst_x   # 左右甩的速度
        self._hand_prev_x, self._hand_prev_y = x, y
        self._hand_prev_t = now
        self._grav_x, self._grav_y = x, y
        self.pix_item.setPos(x, y)
        return True

    def _release_pet(self):
        """松手：把拖动速度交给重力；左右甩出去会顺着平台滑行，滑出边缘就掉下去。"""
        if not self._hand_drag:
            return False
        self._hand_drag = False
        # 停住不动再松手不该甩出去：最后一次移动已过去一会儿就把速度归零
        if time.monotonic() - self._hand_prev_t > 0.12:
            self._hand_vx = self._hand_vy = 0.0
        self._grav_vy = max(-2400.0, min(2400.0, self._hand_vy))
        self._grav_vx = max(-2400.0, min(2400.0, self._hand_vx))
        if self._grav_y >= 0.0 and self._on_platform():
            self._grav_y = 0.0
            self._grav_vy = 0.0
            self._grav_landed = True
            if abs(self._grav_vx) > 20.0:
                self._ptimer.start(33)      # 还带着横向速度：接着滑
        else:
            # 悬空或在平台外：交给重力，落到底部再 _respawn_center()
            self._grav_landed = False
            self._ptimer.start(33)
        self.pix_item.setPos(self._grav_x, self._grav_y)
        self._sync_table_cursor()
        return True

    # ---------- 拖入图片 ----------
    def _dropped_image(self, mime) -> str:
        """从拖放数据里取第一个本地图片路径；不接受时返回空串。"""
        if not self.accept_image_drop or mime is None or not mime.hasUrls():
            return ""
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if Path(path).suffix.lower() in IMAGE_SUFFIXES:
                return path
        return ""

    def dragEnterEvent(self, event):
        if self._dropped_image(event.mimeData()):
            event.acceptProposedAction()
        else:
            # 不能交给 QGraphicsView 默认处理：它会无条件接受拖放
            event.ignore()

    def dragMoveEvent(self, event):
        if self._dropped_image(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        path = self._dropped_image(event.mimeData())
        if path:
            event.acceptProposedAction()
            self.image_dropped.emit(path)
        else:
            event.ignore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "empty_hint", None) is not None:
            r = self.viewport().rect().adjusted(28, 28, -28, -28)
            if r.width() > 60 and r.height() > 40:
                self.empty_hint.setGeometry(r)
        # 只有还没手动缩放时才重新居中；否则放大后滚动条一出现就被拽回适应大小
        if self.mode == "pet" and self._auto_fit:
            self._center_pet()
        self._place_plat_bar()        # 桌长滑杆贴着视口右下角
        self._resize_plat_for_zoom()  # 窗口变宽变窄，桌长仍按窗口比例显示

    # ---------- 标注绘制 ----------
    def _clear_overlays(self):
        for it in self._overlays:
            if it.scene() is not None:
                self._scene.removeItem(it)
        self._overlays = []
        self._drag_rect = None

    def _draw_box(self, rect, dashed=False):
        x0, y0, x1, y1 = rect
        pen = QPen(QColor(self.box_color), 2)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        item = self._scene.addRect(QRectF(x0, y0, x1 - x0, y1 - y0), pen)
        self._overlays.append(item)

    def _draw_cut_frame(self):
        """在裁切图上描一圈绿色虚线，标出「这一段是剪切范围」。"""
        r = self._scene.sceneRect()
        if r.isNull() or r.width() < 6 or r.height() < 6:
            return
        pen = QPen(QColor(self.box_color), 1, Qt.PenStyle.DashLine)
        item = self._scene.addRect(r.adjusted(2, 2, -2, -2), pen)
        self._overlays.append(item)

    def _draw_corner(self, x, y):
        item = self._scene.addEllipse(QRectF(x - 5, y - 5, 10, 10),
                                      QPen(QColor("yellow"), 1),
                                      QColor("yellow"))
        self._overlays.append(item)

    def _draw_point(self, x, y, label, idx):
        color = QColor("#ff3b30") if label == 1 else QColor("#2f7bff")
        pen = QPen(color, 2)
        r = 6
        for a, b in (((x - r, y - r), (x + r, y + r)),
                     ((x - r, y + r), (x + r, y - r))):
            item = self._scene.addLine(QLineF(a[0], a[1], b[0], b[1]), pen)
            self._overlays.append(item)
        txt = QGraphicsSimpleTextItem(("F" if label == 1 else "B") + str(idx))
        txt.setBrush(color)
        txt.setFont(QFont("Sans", 10, QFont.Weight.Bold))
        txt.setPos(x + 8, y - 20)
        self._scene.addItem(txt)
        self._overlays.append(txt)

    def _redraw_points(self):
        # 只保留框，重画所有点
        self._clear_overlays()
        self._draw_cut_frame()
        for i, p in enumerate(self._points, 1):
            self._draw_point(p[0], p[1], p[2], i)

    def _draw_mask_contour(self, mask: np.ndarray, color: str, dashed=False):
        """把眼眶 mask 的轮廓画到场景里（只画外轮廓，不填色，画面不挡原图）。"""
        cnts, _ = cv2.findContours(mask.astype(np.uint8),
                                   cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        pen = QPen(QColor(color), 2)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        for c in cnts:
            pts = c.reshape(-1, 2)
            if len(pts) < 3:
                continue
            path = QPainterPath()
            path.moveTo(float(pts[0][0]), float(pts[0][1]))
            for x, y in pts[1:]:
                path.lineTo(float(x), float(y))
            path.closeSubpath()
            self._overlays.append(self._scene.addPath(path, pen))

    def _draw_mask_fill(self, mask: np.ndarray, color="#2ecc71",
                        alpha: int = 70):
        """绿色半透明 = 抠图落到的范围（一眼看出哪些会被保留）。"""
        if mask is None or not mask.any():
            return
        h, w = mask.shape[:2]
        rgba = np.zeros((h, w, 4), np.uint8)
        c = QColor(color)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = c.red(), c.green(), c.blue()
        rgba[..., 3] = np.where(mask, alpha, 0)
        item = self._scene.addPixmap(QPixmap.fromImage(qimage_rgba(rgba)))
        self._overlays.insert(0, item)

    def _redraw_eye_mode(self):
        """重画眼睛：已确认的眼眶 mask（虚线 + 序号）、当前多边形的边与顶点。"""
        self._clear_overlays()
        self._draw_cut_frame()
        for i, b in enumerate(self._eye_boxes, 1):
            self._draw_box(b, dashed=True)
            txt = QGraphicsSimpleTextItem(f"眼{i}")
            txt.setBrush(QColor(self.box_color))
            txt.setFont(QFont("Sans", 10, QFont.Weight.Bold))
            txt.setPos(b[0] + 4, b[1] + 4)
            self._scene.addItem(txt)
            self._overlays.append(txt)
        for i, m in enumerate(self._eye_masks):
            self._draw_mask_contour(m, self.box_color, dashed=True)
            ys, xs = np.where(m)
            if len(xs):
                lv = self._eye_levels[i] if i < len(self._eye_levels) else "auto"
                tag = "自动" if lv == "auto" else lv
                txt = QGraphicsSimpleTextItem(f"眼{i + 1}·{tag}")
                txt.setBrush(QColor(self.box_color))
                txt.setFont(QFont("Sans", 10, QFont.Weight.Bold))
                txt.setPos(int(xs.min()) + 4, int(ys.min()) + 4)
                self._scene.addItem(txt)
                self._overlays.append(txt)
        if self._eye_pts:
            self._draw_eye_polygon()
        for i, p in enumerate(self._eye_pts, 1):
            self._draw_vertex(p[0], p[1], i)

    def _draw_vertex(self, x, y, idx, color: str = "#39ff14"):
        """多边形顶点：小圆点 + 序号（区别于第 2 步的前景/背景叉号）。"""
        col = QColor(color)
        item = self._scene.addEllipse(QRectF(x - 3, y - 3, 6, 6),
                                      QPen(col, 1), col)
        self._overlays.append(item)
        txt = QGraphicsSimpleTextItem(str(idx))
        txt.setBrush(col)
        txt.setFont(QFont("Sans", 9, QFont.Weight.Bold))
        txt.setPos(x + 5, y - 16)
        self._scene.addItem(txt)
        self._overlays.append(txt)

    def _draw_eye_polygon(self):
        """当前眼眶多边形：实线连边，≥3 个顶点时用虚线闭合到起点。"""
        pen = QPen(QColor("#39ff14"), 2)
        path = QPainterPath()
        path.moveTo(float(self._eye_pts[0][0]), float(self._eye_pts[0][1]))
        for x, y in self._eye_pts[1:]:
            path.lineTo(float(x), float(y))
        self._overlays.append(self._scene.addPath(path, pen))
        if len(self._eye_pts) >= 3:
            close = QPen(QColor("#39ff14"), 1, Qt.PenStyle.DashLine)
            cp = QPainterPath()
            cp.moveTo(float(self._eye_pts[-1][0]), float(self._eye_pts[-1][1]))
            cp.lineTo(float(self._eye_pts[0][0]), float(self._eye_pts[0][1]))
            self._overlays.append(self._scene.addPath(cp, close))

    def _close_eye_polygon(self) -> bool:
        """把当前多边形填成眼眶 mask 并确认（至少 3 个顶点）。"""
        if len(self._eye_pts) < 3:
            self._flash("至少点 3 个顶点圈住眼眶；左键加点，回车或「闭合眼眶」闭合")
            return False
        r = self._scene.sceneRect()
        w, h = int(r.width()), int(r.height())
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, [np.array(self._eye_pts, np.int32)], 1)
        self._eye_masks.append(m.astype(bool))
        self._eye_levels.append(self.eye_level)
        self._eye_pts = []
        self._redraw_eye_mode()
        self._notify_eye_rows()
        tag = "自动判定" if self.eye_level == "auto" else self.eye_level
        self._flash(f"已确认第 {len(self._eye_masks)} 只眼（{tag}）；"
                    "继续点下一只，切换右侧档位可同图混用，或再按回车完成")
        return True

    def _notify_eye_rows(self):
        """眼眶数量/档位变了：让主界面把眨眼时间轴同步成「一只眼一行」。"""
        hook = getattr(self, "eye_rows_hook", None)
        if callable(hook):
            hook([str(lv) for lv in self._eye_levels])

    # ---------- 多边形发缕 / 衣服 ----------
    def _wisp_style(self) -> tuple[str, str]:
        """当前标注的是头发还是衣服：返回 (主色, 序号前缀)。"""
        if self.mode == "cloth":
            return "#4fc3f7", "衣"
        return "#ff9800", "发"

    def _draw_hair_polygon(self):
        """当前发缕/衣物多边形：实线连边，≥3 个顶点时虚线闭合到起点。"""
        color, _ = self._wisp_style()
        pen = QPen(QColor(color), 2)
        path = QPainterPath()
        path.moveTo(float(self._hair_pts[0][0]), float(self._hair_pts[0][1]))
        for x, y in self._hair_pts[1:]:
            path.lineTo(float(x), float(y))
        self._overlays.append(self._scene.addPath(path, pen))
        if len(self._hair_pts) >= 3:
            close = QPen(QColor(color), 1, Qt.PenStyle.DashLine)
            cp = QPainterPath()
            cp.moveTo(float(self._hair_pts[-1][0]), float(self._hair_pts[-1][1]))
            cp.lineTo(float(self._hair_pts[0][0]), float(self._hair_pts[0][1]))
            self._overlays.append(self._scene.addPath(cp, close))

    def _redraw_hair_mode(self):
        """重画发缕/衣物：已确认的 mask（虚线 + 序号 + 发根标记）、当前多边形的边与顶点。"""
        color, tag = self._wisp_style()
        self._clear_overlays()
        self._draw_cut_frame()
        for i, w in enumerate(self._hair_polys, 1):
            self._draw_mask_contour(w["mask"], color, dashed=True)
            px, py = w["pivot"]
            root = self._scene.addEllipse(QRectF(px - 4, py - 4, 8, 8),
                                          QPen(QColor(color), 1),
                                          QColor(color))
            self._overlays.append(root)
            ys, xs = np.where(w["mask"])
            if len(xs):
                txt = QGraphicsSimpleTextItem(f"{tag}{i}")
                txt.setBrush(QColor(color))
                txt.setFont(QFont("Sans", 10, QFont.Weight.Bold))
                txt.setPos(int(xs.min()) + 4, int(ys.min()) + 4)
                self._scene.addItem(txt)
                self._overlays.append(txt)
        if self._hair_pts:
            self._draw_hair_polygon()
        for i, p in enumerate(self._hair_pts, 1):
            # 第一个顶点是发根（旋转中心），用不同颜色标出来
            self._draw_vertex(p[0], p[1], i,
                              "#ff5722" if i == 1 else color)

    def _close_hair_polygon(self) -> bool:
        """把当前多边形填成发缕/衣物 mask；第一个顶点是发根，最远像素是发梢。"""
        label = "衣物" if self.mode == "cloth" else "头发"
        if len(self._hair_pts) < 3:
            self._flash(f"至少点 3 个顶点圈住一块{label}；第一个顶点要点在固定端")
            return False
        r = self._scene.sceneRect()
        w, h = int(r.width()), int(r.height())
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, [np.array(self._hair_pts, np.int32)], 1)
        m = m.astype(bool)
        pivot = (float(self._hair_pts[0][0]), float(self._hair_pts[0][1]))
        ys, xs = np.nonzero(m)
        if len(xs) == 0:
            self._flash("多边形没有圈到像素，请重新画")
            self._hair_pts = []
            self._redraw_hair_mode()
            return False
        d = (xs - pivot[0]) ** 2 + (ys - pivot[1]) ** 2
        k = int(np.argmax(d))
        self._hair_polys.append({"mask": m, "pivot": pivot,
                                 "tip": (float(xs[k]), float(ys[k]))})
        self._hair_pts = []
        self._redraw_hair_mode()
        self._flash(f"已确认第 {len(self._hair_polys)} 块{label}；继续画下一块，"
                    "或再按回车完成")
        return True

    def _confirm_hair_polys(self):
        """回车闭合当前多边形；没有待闭合顶点时回车 = 完成返回。"""
        if self._hair_pts:
            self._close_hair_polygon()
            return
        if self._hair_polys:
            self._finish([w for w in self._hair_polys])
            return
        label = "衣物" if self.mode == "cloth" else "发缕"
        self._flash(f"左键沿{label}轮廓点一圈（第一个顶点=固定端），回车或点「闭合」闭合")

    # ---------- 鼠标 ----------
    def _pos(self, event):
        p = self.mapToScene(event.position().toPoint())
        return int(round(p.x())), int(round(p.y()))

    def _flash(self, msg: str):
        """画布左上角弹一条短提示（不随缩放变形）。"""
        if not hasattr(self, "_flash_label"):
            self._flash_label = QLabel(self.viewport())
            self._flash_label.setStyleSheet(
                "background:#fff6e6;color:#8a5b16;border:2px dashed #ffdca8;"
                "padding:4px 10px;border-radius:12px;font-weight:600;")
            self._flash_label.hide()
        self._flash_label.setText(msg)
        self._flash_label.adjustSize()
        self._flash_label.move(10, 10)
        self._flash_label.show()
        self._flash_label.raise_()
        QTimer.singleShot(1600, self._flash_label.hide)

    def mousePressEvent(self, event):
        # 右键 / 中键按住拖动 = 平移图片，所有阶段通用（放大后挪到想看的区域）
        if event.button() in (Qt.MouseButton.MiddleButton,
                              Qt.MouseButton.RightButton):
            self._panning = True
            self._pan_pos = event.position()
            self._pan_moved = 0.0
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if (event.button() == Qt.MouseButton.LeftButton
                and self._grab_pet(event)):
            return
        if self.mode in ("hair", "cloth") and event.button() == Qt.MouseButton.LeftButton:
            label = "衣物" if self.mode == "cloth" else "发缕"
            x, y = self._pos(event)
            r = self._scene.sceneRect()
            if not (0 <= x < r.width() and 0 <= y < r.height()):
                self._flash(f"点在图片外，请沿{label}轮廓点")
                return
            self._hair_pts.append([x, y])
            self._redraw_hair_mode()
            return
        if self.mode == "points" and event.button() == Qt.MouseButton.LeftButton:
            # 右键单击（没拖动）= 背景点，在 mouseReleaseEvent 里补上
            self._add_point(event, 1)
            return
        if self.mode == "eyes" and event.button() == Qt.MouseButton.LeftButton:
            x, y = self._pos(event)
            r = self._scene.sceneRect()
            if not (0 <= x < r.width() and 0 <= y < r.height()):
                self._flash("点在图片外，请在眼眶边界上点")
                return
            self._eye_pts.append([x, y])
            self._redraw_eye_mode()
            return
        if self.mode == "box" and event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = self._pos(event)
            self._drag_rect = self._scene.addRect(
                QRectF(self._drag_start[0], self._drag_start[1], 0, 0),
                QPen(QColor(self.box_color), 1, Qt.PenStyle.DashLine))
            return
        super().mousePressEvent(event)

    def _add_point(self, event, label: int):
        """补点：label=1 前景（红），0 背景（蓝）；只认绿框内的点。"""
        x, y = self._pos(event)
        if self._box and not (self._box[0] <= x <= self._box[2]
                              and self._box[1] <= y <= self._box[3]):
            self._flash("这点在绿框外，会被裁掉 —— 请在绿框内标点")
            return
        self._points.append([x, y, label])
        self._draw_point(x, y, label, len(self._points))

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.position() - self._pan_pos
            self._pan_pos = event.position()
            self._pan_moved += abs(delta.x()) + abs(delta.y())
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - int(delta.x()))
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - int(delta.y()))
            return
        if self._drag_pet(event):
            return
        if self.mode == "pet" and self._pet_live is not None:
            # 桌宠跟着鼠标看：以画布中心为原点归一化，交给渲染器去算位移
            vp = self.viewport()
            vw, vh = max(1, vp.width()), max(1, vp.height())
            self._pet_live.look(
                max(-1.0, min(1.0, (event.position().x() - vw / 2) / (vw / 2))),
                max(-1.0, min(1.0, (event.position().y() - vh / 2) / (vh / 2))))
            pm = self._pet_pixmap(self._pet_live.frame(0.0))
            if pm is not None:
                self.pix_item.setPixmap(pm)
            return
        if self.mode == "preview" and self._preview_live is not None:
            vp = self.viewport()
            vw, vh = max(1, vp.width()), max(1, vp.height())
            self._gaze_nx = max(-1.0, min(1.0, (event.position().x() - vw / 2)
                                          / (vw / 2)))
            self._gaze_ny = max(-1.0, min(1.0, (event.position().y() - vh / 2)
                                          / (vh / 2)))
            pm = self._preview_live(self._frame_i, self._gaze_nx, self._gaze_ny)
            if pm is not None and not pm.isNull():
                self.pix_item.setPixmap(pm)
            return
        if self.mode == "box" and self._drag_start and self._drag_rect:
            x, y = self._pos(event)
            self._drag_rect.setRect(QRectF(QPointF(*self._drag_start),
                                           QPointF(x, y)).normalized())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self._release_pet()):
            return
        if self._panning and event.button() in (Qt.MouseButton.MiddleButton,
                                                Qt.MouseButton.RightButton):
            self._panning = False
            self._sync_table_cursor()
            # 补点阶段的右键单击（没拖动）= 背景点；拖动了就只当平移
            if (event.button() == Qt.MouseButton.RightButton
                    and self.mode == "points" and self._pan_moved < 4.0):
                self._add_point(event, 0)
            return
        if self.mode == "box" and self._drag_start:
            start = self._drag_start
            self._drag_start = None
            if self._drag_rect is not None:
                self._scene.removeItem(self._drag_rect)
                self._drag_rect = None
            end = self._pos(event)
            if abs(end[0] - start[0]) > 6 or abs(end[1] - start[1]) > 6:
                self._corners = []
                self._box = (min(start[0], end[0]), min(start[1], end[1]),
                             max(start[0], end[0]), max(start[1], end[1]))
                self._clear_overlays()
                self._draw_box(self._box)
            else:
                self._corners.append([start[0], start[1]])
                if len(self._corners) >= 2:
                    (ax, ay), (bx, by) = self._corners[-2:]
                    self._corners = []
                    self._box = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
                    self._clear_overlays()
                    self._draw_box(self._box)
                else:
                    self._draw_corner(start[0], start[1])
            return
        super().mouseReleaseEvent(event)

    # ---------- 键盘 / 按钮 ----------
    def keyPressEvent(self, event):
        act = {
            Qt.Key.Key_U: "undo", Qt.Key.Key_R: "reset",
            Qt.Key.Key_S: "skip", Qt.Key.Key_F: "full",
            Qt.Key.Key_Escape: "escape",
            Qt.Key.Key_Return: "confirm", Qt.Key.Key_Enter: "confirm",
        }.get(event.key())
        if act is None:
            super().keyPressEvent(event)
            return
        self.run_action(act)

    def run_action(self, act: str):
        """一步交互的动作，屏幕按钮与键盘共用同一套逻辑。"""
        if self.mode == "preview":
            if act == "undo":
                self._finish("back")
            elif act in ("ok", "skip"):
                self._finish("ok")
            elif act == "escape":
                self._finish(None)
            return
        if self.mode not in ("box", "eyes", "points", "hair", "cloth"):
            return

        if act == "escape":
            self._finish(None)
        elif act == "confirm":
            if self.mode == "box":
                if self._box:
                    self._finish(self._box)
            elif self.mode == "eyes":
                self._confirm_eye_mask()
            elif self.mode == "points":
                self._finish([list(p) for p in self._points])
            elif self.mode in ("hair", "cloth"):
                self._confirm_hair_polys()
        elif act == "done":
            # 「完成」：把还没闭合的那一个先闭合，再交差
            if self.mode == "eyes":
                if self._eye_pts:
                    self._close_eye_polygon()
                if self._eye_masks:
                    self._finish(self._eye_result())
                else:
                    self._flash("还没有画好的眼眶：左键点一圈，回车或点「闭合眼眶」闭合")
            elif self.mode in ("hair", "cloth"):
                if self._hair_pts:
                    self._close_hair_polygon()
                if self._hair_polys:
                    self._finish([w for w in self._hair_polys])
                else:
                    label = "衣物" if self.mode == "cloth" else "发缕"
                    self._flash(f"还没有画好的{label}：左键点一圈，回车或点「闭合」闭合")
            elif self.mode == "points":
                self._finish([list(p) for p in self._points])
            elif self.mode == "box":
                if self._box:
                    self._finish(self._box)
        elif act == "reset":
            if self.mode == "points":
                self._points.clear()
                self._redraw_points()
            elif self.mode in ("hair", "cloth"):
                # 先清当前这块的顶点，再按一次清掉全部已确认的区域
                if self._hair_pts:
                    self._hair_pts = []
                else:
                    self._hair_polys.clear()
                self._redraw_hair_mode()
            elif self.mode == "eyes":
                # 先清当前这只眼的多边形，再按一次清掉全部已确认的眼
                if self._eye_pts:
                    self._eye_pts = []
                else:
                    self._eye_masks.clear()
                    self._eye_levels.clear()
                self._redraw_eye_mode()
                self._notify_eye_rows()
            elif self.mode == "box":
                self._corners.clear()
                self._box = None
                self._clear_overlays()
        elif act == "undo":
            if self.mode == "points":
                if self._points:
                    self._points.pop()
                self._redraw_points()
            elif self.mode in ("hair", "cloth"):
                # 先撤销当前多边形的最后一个顶点，没有顶点就撤销上一块
                if self._hair_pts:
                    self._hair_pts.pop()
                elif self._hair_polys:
                    self._hair_polys.pop()
                self._redraw_hair_mode()
            elif self.mode == "eyes":
                # 先撤销当前多边形的最后一个顶点，没有顶点就撤销上一只已确认的眼
                if self._eye_pts:
                    self._eye_pts.pop()
                    self._redraw_eye_mode()
                elif self._eye_masks:
                    self._eye_masks.pop()
                    if self._eye_levels:
                        self._eye_levels.pop()
                    self._redraw_eye_mode()
                    self._notify_eye_rows()
            else:
                if self._box:
                    self._box = None
                    self._clear_overlays()
                elif self._corners:
                    self._corners.pop()
                    self._clear_overlays()
                    for p in self._corners:
                        self._draw_corner(*p)
        elif act == "skip" and self.allow_skip:
            if self.mode == "eyes":
                self._finish(self._eye_result() if self._eye_masks else SKIP)
            elif self.mode in ("hair", "cloth"):
                self._finish([w for w in self._hair_polys] if self._hair_polys
                             else SKIP)
            else:
                self._finish(SKIP)
        elif act == "full" and self.full_key and self.mode != "points":
            w = int(self._scene.sceneRect().width())
            h = int(self._scene.sceneRect().height())
            self._box = (0, 0, w, h)
            self._clear_overlays()
            self._draw_box(self._box)
            self._finish(self._box)

    def _eye_result(self) -> list[dict]:
        """已确认的眼眶 mask + 各自的处理档位（同图混用两种方法）。"""
        return [{"mask": m,
                 "level": (self._eye_levels[i]
                           if i < len(self._eye_levels) else "auto")}
                for i, m in enumerate(self._eye_masks)]

    def _confirm_eye_mask(self):
        """回车闭合当前多边形；没有待闭合顶点时回车 = 完成返回。"""
        if self._eye_pts:
            self._close_eye_polygon()
            return
        if self._eye_masks:
            self._finish(self._eye_result())
            return
        self._flash("左键沿眼眶边界点一圈（至少 3 个顶点），"
                    "回车或点「闭合眼眶」闭合；右键拖动图片")

    def _finish(self, value):
        cb = self.done
        self.done = None
        if cb:
            cb(value)


class PersonaDialog(QDialog):
    """人设：改名字 + 改人设；人设按 SKU 存 agent.json，不改素材文件。"""

    def __init__(self, parent, name: str, persona: str, sku: str = "",
                 stem: str = "", story: str = ""):
        super().__init__(parent)
        self.setWindowTitle("人设")
        self.resize(560, 580)
        self.setMinimumSize(460, 460)
        self.setSizeGripEnabled(True)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel("人设")
        f = QFont()
        f.setPointSize(13)
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        where = f"{sku}/{stem}" if (sku and stem) else (sku or stem)
        sub = QLabel(
            f"名字同步到桌宠空间和对话；性格与故事只保存到这一只桌宠「{where}」，"
            "同 SKU 的其它桌宠互不影响，只影响聊天，不改素材文件。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#8d99a8;")
        lay.addWidget(sub)

        lay.addWidget(QLabel("名字"))
        self.ed_name = QLineEdit(name)
        self.ed_name.setPlaceholderText("留空则用素材名")
        lay.addWidget(self.ed_name)

        box_trait = QGroupBox("性格")
        trait_lay = QVBoxLayout(box_trait)
        self.ed_persona = QPlainTextEdit()
        self.ed_persona.setPlainText(persona)
        self.ed_persona.setPlaceholderText(
            "它是什么样：话少、慢半拍、爱盯着人看；所有话都冒在气泡里。")
        trait_lay.addWidget(self.ed_persona)
        lay.addWidget(box_trait, 3)

        box_story = QGroupBox("故事")
        story_lay = QVBoxLayout(box_story)
        self.ed_story = QPlainTextEdit()
        self.ed_story.setPlainText(story)
        self.ed_story.setPlaceholderText(
            "它从哪来：住在窗台的旧书店、怕打雷、在等一个没回来的人……"
            "会作为背景设定进对话，不必写成小说。")
        story_lay.addWidget(self.ed_story)
        lay.addWidget(box_story, 2)

        row = QHBoxLayout()
        row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(btn_cancel)
        btn_ok = QPushButton("保存")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        row.addWidget(btn_ok)
        lay.addLayout(row)

    def values(self) -> tuple[str, str, str]:
        return (self.ed_name.text().strip(),
                self.ed_persona.toPlainText().strip(),
                self.ed_story.toPlainText().strip())


class PetPurgeDialog(QDialog):
    """永久删除桌宠：勾选 + 二次确认；素材 / 人设 / 记忆一起清除，无法找回。"""

    THUMB = 72

    def __init__(self, owner, pets):
        super().__init__(owner)
        self.owner = owner
        self.setObjectName("petPurgeDlg")
        self.setWindowTitle("永久删除桌宠")
        self.setStyleSheet(SPACE_QSS)
        self.setMinimumWidth(540)
        self._rows: list[tuple[QCheckBox, Path, dict]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        title = QLabel("永久删除桌宠")
        title.setObjectName("spaceTitle")
        lay.addWidget(title)
        warn = QLabel("勾选界面上有问题的桌宠；删除后素材、人设与记忆都会清除，无法找回。")
        warn.setObjectName("purgeWarn")
        warn.setWordWrap(True)
        lay.addWidget(warn)

        box = QScrollArea()
        box.setWidgetResizable(True)
        box.setFrameShape(QFrame.Shape.NoFrame)
        box.setMinimumHeight(min(360, 84 * max(1, len(pets))))
        inner = QWidget()
        grid = QVBoxLayout(inner)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        for out_dir, item, png in pets:
            grid.addLayout(self._row(out_dir, item, png))
        grid.addStretch(1)
        box.setWidget(inner)
        lay.addWidget(box, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.btn_go = QPushButton("永久删除")
        self.btn_go.setObjectName("purgeGo")
        self.btn_go.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_go.clicked.connect(self._confirm)
        btns.addWidget(self.btn_go)
        lay.addLayout(btns)

    def _row(self, out_dir, item, png):
        row = QHBoxLayout()
        row.setSpacing(10)
        ck = QCheckBox()
        row.addWidget(ck)
        thumb = QLabel()
        thumb.setFixedSize(self.THUMB, self.THUMB)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = QPixmap(str(png)) if png else QPixmap()
        if not pm.isNull():
            thumb.setPixmap(pm.scaled(
                self.THUMB, self.THUMB,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        row.addWidget(thumb)
        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel(str(item.get("label") or item.get("stem") or ""))
        name.setObjectName("purgeName")
        sub = QLabel(f"{out_dir.name} / {item.get('stem')}")
        sub.setObjectName("purgeSub")
        text.addWidget(name)
        text.addWidget(sub)
        row.addLayout(text, 1)
        self._rows.append((ck, out_dir, item))
        return row

    def picked(self):
        return [(d, it) for ck, d, it in self._rows if ck.isChecked()]

    def _confirm(self):
        picked = self.picked()
        if not picked:
            QMessageBox.information(self, "永久删除桌宠", "请先勾选要删除的桌宠。")
            return
        names = "、".join(str(it.get("label") or it.get("stem"))
                          for _d, it in picked[:6])
        if len(picked) > 6:
            names += f" 等 {len(picked)} 只"
        ok = QMessageBox.warning(
            self, "确认永久删除",
            f"确定永久删除 {names} 吗？\n\n删除后无法找回。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok != QMessageBox.StandardButton.Yes:
            return
        done = self.owner._purge_pets(picked)
        self.accept()
        if hasattr(self.owner, "_log"):
            self.owner._log(f"[删除] 已永久删除 {done} 只桌宠")


# ------------------------------------------------------------------
# 主窗口
# ------------------------------------------------------------------
class PetSpaceWindow(QWidget):
    """独立的「桌宠空间」窗口：大缩略图，点图直接召唤到桌面，删除带确认。"""

    def __init__(self, owner):
        super().__init__(None)
        self.owner = owner
        self.setObjectName("petSpaceWin")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("桌宠空间")
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.availableGeometry()
            self.resize(min(1000, g.width() - 40), min(720, g.height() - 60))
        else:
            self.resize(1000, 720)
        self.setMinimumSize(640, 480)
        self.setStyleSheet(SPACE_QSS)
        self._batch = False           # 批量删除模式
        self._selected: set[str] = set()
        self._pets_data: list[tuple[Path, dict, Path]] = []
        self._trash_win = None
        self._voice_dlg = None        # 音色对话框（本窗口的子窗，关窗时要一起收掉）
        self._search_worker = None    # 联网搜索探测线程，防止被 GC

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        title = QLabel("桌宠空间")
        title.setObjectName("spaceTitle")
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("spaceSub")
        self.btn_batch = QPushButton("批量删除")
        self.btn_batch.setObjectName("spaceBatch")
        self.btn_batch.setCheckable(True)
        self.btn_batch.setFixedHeight(34)
        self.btn_batch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_batch.toggled.connect(self._toggle_batch)
        self.btn_trash = QPushButton("回收箱")
        self.btn_trash.setObjectName("spaceTrashBtn")
        self.btn_trash.setFixedHeight(34)
        self.btn_trash.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_trash.clicked.connect(self._open_trash)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setFixedHeight(34)
        self.btn_refresh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_refresh.clicked.connect(self.reload)
        self.btn_shot = QPushButton("截图")
        self.btn_shot.setFixedHeight(34)
        self.btn_shot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_shot.setToolTip(
            "把当前界面保存成 PNG；系统截图工具抓不到本窗口时用这个")
        self.btn_shot.clicked.connect(self.save_screenshot)
        head.addWidget(title)
        head.addSpacing(10)
        head.addWidget(self.lbl_count)
        head.addStretch(1)
        self.btn_ai_chat = QPushButton("AI 对话")
        self.btn_ai_chat.setObjectName("spaceChat")
        self.btn_ai_chat.setFixedHeight(34)
        self.btn_ai_chat.setToolTip(
            "打开 AI 助手：填模型接口、开关对话、直接聊天；默认关")
        self.btn_ai_chat.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ai_chat.clicked.connect(self.owner._open_ai_panel)
        head.addWidget(self.btn_ai_chat)
        head.addWidget(self.btn_batch)
        head.addWidget(self.btn_trash)
        head.addWidget(self.btn_shot)
        head.addWidget(self.btn_refresh)
        root.addLayout(head)

        tip = QLabel("点图片直接把桌宠召唤到桌面；点「和它说话」直接聊天；"
                     "「人设」改名字和对话人设（按 SKU 保存，不动素材文件）；"
                     "「删除」会先移入回收箱，可随时恢复。")
        tip.setObjectName("spaceSub")
        root.addWidget(tip)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._host = QWidget()
        self._grid = QGridLayout(self._host)
        self._grid.setContentsMargins(0, 4, 0, 4)
        self._grid.setSpacing(20)
        self._scroll.setWidget(self._host)
        root.addWidget(self._scroll, 1)

        self._bar = QWidget()
        bl = QHBoxLayout(self._bar)
        bl.setContentsMargins(0, 0, 0, 0)
        self.lbl_sel = QLabel("已选 0 只")
        self.lbl_sel.setObjectName("spaceSub")
        self.btn_del_sel = QPushButton("删除选中")
        self.btn_del_sel.setObjectName("primary")
        self.btn_del_sel.setFixedHeight(34)
        self.btn_del_sel.setEnabled(False)
        self.btn_del_sel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_del_sel.clicked.connect(self._delete_selected)
        bl.addWidget(self.lbl_sel)
        bl.addStretch(1)
        bl.addWidget(self.btn_del_sel)
        self._bar.setVisible(False)
        root.addWidget(self._bar)
        self.reload()

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_cute_backdrop(p, self.rect())

    def save_screenshot(self, *_):
        """把当前界面存成 PNG。

        应用为了桌宠物理效果强制走 XWayland，部分系统截图工具抓不到这种
        窗口；这里直接渲染控件，绕过系统截图工具。
        """
        default = str(Path.home() /
                      f"桌宠空间_{time.strftime('%Y%m%d_%H%M%S')}.png")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存界面截图", default, "PNG 图片 (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if not self.grab().save(path, "PNG"):
            QMessageBox.warning(self, "截图", f"保存失败：\n{path}")
            return
        QMessageBox.information(self, "截图", f"已保存：\n{path}")

    def reload(self, *_):
        """重新扫描并重建所有卡片。"""
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        pets = self.owner._scan_saved_pets()
        self._pets_data = pets
        keys = {str(png) for _d, _it, png in pets}
        self._selected &= keys        # 已被删/移走的选中项自动丢弃
        self._update_sel_label()
        self.lbl_count.setText(f"已保存 {len(pets)} 只" if pets
                               else "还没有保存的桌宠")
        cols = 3 if self.width() >= 980 else 2
        cards: list[QWidget] = []
        if not self._batch:      # 批量删除时只列已有桌宠，避免误触导入
            cards.append(self._make_add_card())
        cards.extend(self._make_card(out_dir, it, png)
                     for out_dir, it, png in pets)
        for i, widget in enumerate(cards):
            self._grid.addWidget(widget, i // cols, i % cols)
        if not pets:
            row = (len(cards) + cols - 1) // cols
            self._grid.addWidget(make_empty_state(
                "还没有桌宠住进来～",
                "在主界面完成处理并点「生成素材并启动桌宠」，就会出现在这里；"
                "也可以点上面的「+」导入别人分享的桌宠。"),
                row, 0, 1, cols)
        rows = (len(cards) + cols - 1) // cols
        if cards and self._scroll.widget() is not None:
            # 让滚动区按卡片最小高度撑开，避免 QGridLayout 把卡片压扁
            self._scroll.widget().setMinimumHeight(rows * 350 + 10)
        for r in range(self._grid.rowCount()):
            self._grid.setRowStretch(r, 0)
        # 余量留到最后一行下方：卡片（含空状态）保持自然高度，不被压扁/拉高
        self._grid.setRowStretch(rows, 1)

    def _make_add_card(self) -> QWidget:
        """网格第一格：点「+」选分享包导入。"""
        card = QFrame()
        card.setObjectName("spaceCard")
        card.setFixedWidth(286)
        card.setSizePolicy(QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Preferred)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 14, 14, 12)
        cv.setSpacing(10)
        btn = QPushButton("+")
        btn.setObjectName("spaceAdd")
        btn.setFixedSize(250, 222)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setToolTip("选择对方发来的桌宠分享包（.zip）")
        btn.clicked.connect(self._import_shared)
        lbl = QLabel("导入分享的桌宠")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color:#3e4a5c;font-weight:600;")
        tip = QLabel("选一个 .zip 分享包，导入后点图片召唤")
        tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8a99ab;font-size:12px;")
        cv.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        cv.addWidget(lbl)
        cv.addWidget(tip)
        return card

    def _import_shared(self):
        start = Path.home() / "Desktop"
        path, _ = QFileDialog.getOpenFileName(
            self, "导入分享的桌宠", str(start if start.exists() else Path.home()),
            "桌宠分享包 (*.zip);;所有文件 (*)")
        if not path:
            return
        try:
            _out_dir, _item, info = pet_share.import_pet(path)
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", f"这个分享包没法导入：\n{exc}")
            return
        self.reload()
        extra = []
        if info.get("memory"):
            extra.append("记忆")
        if info.get("relation"):
            extra.append("好感")
        QMessageBox.information(
            self, "导入完成",
            f"「{info['name']}」已经住进桌宠空间。\n"
            f"点它的图片就能召唤到桌面。"
            + (f"\n\n已带上：{' / '.join(extra)}" if extra
               else "\n\n这是一只全新的桌宠，需要重新培养感情。"))

    def _share_one(self, out_dir: Path, item: dict):
        """导出分享包：默认不含记忆/好感（重新培养），勾选才带上。"""
        name = str(item.get("label") or item.get("stem") or out_dir.name)
        dlg = ui_kit.AppDialog(
            self, "分享桌宠",
            f"把「{name}」打包成一个文件；对方在桌宠空间点「+」就能导入。")
        cb_mem = QCheckBox("包含记忆（长期记忆、对话片段、聊天记录）")
        cb_rel = QCheckBox("包含好感（好感度、熟悉度、关系）")
        tip = QLabel("都不勾选 = 对方拿到一只全新的桌宠，需要重新培养感情。")
        tip.setObjectName("dialogSub")
        tip.setWordWrap(True)
        dlg.add_widget(cb_mem)
        dlg.add_widget(cb_rel)
        dlg.add_widget(tip)
        cancel = ui_kit.GhostButton("取消")
        ok = ui_kit.PrimaryButton("导出分享包…")
        dlg.add_button(cancel)
        dlg.add_button(ok, default=True)
        cancel.clicked.connect(dlg.reject)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or out_dir.name
        desktop = Path.home() / "Desktop"
        default = (desktop if desktop.exists() else Path.home()) / \
            f"{safe}-桌宠分享.zip"
        path, _ = QFileDialog.getSaveFileName(
            self, "保存分享包", str(default), "桌宠分享包 (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            info = pet_share.export_pet(
                out_dir, item, path,
                include_memory=cb_mem.isChecked(),
                include_relation=cb_rel.isChecked())
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", f"没能写出分享包：\n{exc}")
            return
        extra = []
        if info.get("memory"):
            extra.append("记忆")
        if info.get("relation"):
            extra.append("好感")
        QMessageBox.information(
            self, "分享包已导出",
            f"「{info['name']}」已保存到：\n{info['path']}\n\n"
            + (f"已带上：{' / '.join(extra)}"
               if extra else "未带记忆和好感，对方需要重新培养。"))

    def _make_card(self, out_dir: Path, item: dict, png: Path) -> QWidget:
        stem = str(item.get("stem") or png.stem)
        name = str(item.get("label") or stem)     # label = 用户改过的显示名
        card = QFrame()
        card.setObjectName("spaceCard")
        card.setFixedWidth(286)
        card.setSizePolicy(QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Preferred)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 14, 14, 12)
        cv.setSpacing(10)
        btn = QPushButton()
        btn.setObjectName("spaceThumb")
        btn.setFixedSize(250, 222)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pm = QPixmap(str(png))
        if not pm.isNull():
            pm = pm.scaled(240, 212, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            btn.setIcon(QIcon(pm))
            btn.setIconSize(pm.size())
        key = str(png)
        if self._batch:
            # 批量模式：点图片是“勾选”，不再召唤
            btn.setCheckable(True)
            btn.setChecked(key in self._selected)
            btn.setToolTip(f"勾选「{name}」")
            btn.clicked.connect(lambda on, k=key: self._pick(k, on))
        else:
            btn.setToolTip(f"点击把「{name}」召唤到桌面")
            btn.clicked.connect(
                lambda _=False, d=out_dir, it=item: self.owner._summon_pet(d, it))
        row = QHBoxLayout()
        row.setSpacing(6)
        lbl = QLabel()
        lbl.setToolTip(f"{name}\n（文件：{stem}.png）")
        lbl.setStyleSheet("color:#3e4a5c;font-weight:600;")
        lbl.setText(lbl.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, 78))
        edit_btn = QPushButton("修改")
        edit_btn.setObjectName("spaceRename")
        edit_btn.setFixedHeight(28)
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        edit_btn.setToolTip("把这只桌宠放回主界面继续改；保存时覆盖同一份素材")
        edit_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item: self._edit_one(d, it))
        rename_btn = QPushButton("人设")
        rename_btn.setObjectName("spaceRename")
        rename_btn.setFixedHeight(28)
        rename_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rename_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        rename_btn.setToolTip("改名字和人设（人设按 SKU 保存，不动素材文件）")
        rename_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item: self._persona_one(d, it))
        del_btn = QPushButton("删除")
        del_btn.setObjectName("spaceDel")
        del_btn.setFixedHeight(28)
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        del_btn.setToolTip("删除这只桌宠（会先确认）")
        del_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item: self._delete_one(d, it))
        row.addWidget(lbl, 1)
        row.addWidget(edit_btn)
        row.addWidget(rename_btn)
        row.addWidget(del_btn)
        cv.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        # 右上角 AI 入口：接口 / 人设 / 聊天记录，浮在缩略图上
        ai_btn = QPushButton("AI", card)
        ai_btn.setObjectName("spaceAI")
        ai_btn.setFixedSize(36, 26)
        ai_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ai_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ai_btn.setToolTip("接口 / 模型、人设、音色、聊天记录")
        ai_btn.move(286 - 14 - 36 - 6, 20)
        ai_btn.setVisible(not self._batch)
        ai_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item, b=ai_btn:
            self._ai_menu(d, it, b))
        ai_btn.raise_()
        # AI 下面再加一个分享入口：可选带记忆 / 好感导出 zip
        share_btn = QPushButton("分享", card)
        share_btn.setObjectName("spaceShare")
        share_btn.setFixedSize(58, 26)
        share_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        share_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        share_btn.setToolTip("把这只桌宠打包分享；可选带上记忆和好感")
        share_btn.move(286 - 14 - 58 - 6, 52)
        share_btn.setVisible(not self._batch)
        share_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item: self._share_one(d, it))
        share_btn.raise_()
        cv.addLayout(row)
        chat_btn = QPushButton("和它说话…")
        chat_btn.setObjectName("spaceChat")
        chat_btn.setFixedHeight(32)
        chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        chat_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chat_btn.setToolTip("和这只桌宠聊天；对话默认关，先在「AI 对话」里启用")
        chat_btn.setEnabled(not self._batch)
        chat_btn.clicked.connect(
            lambda _=False, d=out_dir, it=item: self._chat_one(d, it))
        cv.addWidget(chat_btn)
        return card

    def _toggle_batch(self, on: bool):
        self._batch = bool(on)
        self.btn_batch.setText("退出批量" if on else "批量删除")
        self._selected.clear()
        self._update_sel_label()
        self._bar.setVisible(bool(on))
        self.reload()

    def _pick(self, key: str, on: bool):
        if on:
            self._selected.add(key)
        else:
            self._selected.discard(key)
        self._update_sel_label()

    def _update_sel_label(self):
        n = len(self._selected)
        self.lbl_sel.setText(f"已选 {n} 只")
        self.btn_del_sel.setEnabled(n > 0)
        self.btn_del_sel.setText(f"删除选中（{n}）" if n else "删除选中")

    def _delete_selected(self):
        pairs = [(d, it) for d, it, png in self._pets_data
                 if str(png) in self._selected]
        if not pairs:
            return
        ok = QMessageBox.question(
            self, "批量删除",
            f"确定把选中的 {len(pairs)} 只桌宠移入回收箱吗？\n之后可以在回收箱里恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok != QMessageBox.StandardButton.Yes:
            return
        self.owner._trash_pets(pairs)
        self._selected.clear()
        self._update_sel_label()
        self.reload()
        self._refresh_trash()

    def _delete_one(self, out_dir: Path, item: dict):
        self.owner._delete_pet(out_dir, item, parent=self)
        self._refresh_trash()

    def _ai_menu(self, out_dir: Path, item: dict, anchor):
        """卡片右上角人设菜单：接口 / 人设 / 音色 / token 上限 / 聊天记录。"""
        try:
            from .chat_contract import (load_agent_config, pet_chat_override,
                                        pet_max_tokens, pet_reply_chars)
            from .model_profiles import load_profiles
        except ImportError:
            from chat_contract import (load_agent_config, pet_chat_override,
                                       pet_max_tokens, pet_reply_chars)
            from model_profiles import load_profiles
        sku = out_dir.name
        stem = str(item.get("stem") or "")
        menu = QMenu(self)
        sub = menu.addMenu("接口 / 模型")
        profiles = load_profiles()
        cfg = load_agent_config()
        chat = cfg.get("chat") or {}
        override = pet_chat_override(cfg, sku, stem)
        cur_base = str(override.get("base_url") or chat.get("base_url") or "")
        cur_model = str(override.get("model") or chat.get("model") or "")
        if profiles:
            for name in sorted(profiles):
                entry = profiles[name]
                cur = (str(entry.get("base_url") or "") == cur_base
                       and str(entry.get("model") or "") == cur_model)
                act = sub.addAction(("✓ " if cur else "") + name)
                act.triggered.connect(
                    lambda _=False, n=name, e=entry, s=sku, t=stem:
                    self._pick_chat_profile(s, t, n, e))
        else:
            act = sub.addAction("（还没有保存的配置）")
            act.setEnabled(False)
        if override:
            sub.addSeparator()
            act = sub.addAction("跟随全局（清除这只桌宠的绑定）")
            act.triggered.connect(
                lambda _=False, s=sku, t=stem: self._clear_sku_profile(s, t))
        act_sku = menu.addAction("人设…")
        act_sku.setToolTip("改名字和对话人设，按 SKU 保存")
        act_voice = menu.addAction("音色…")
        act_voice.setToolTip("选 Qwen3-TTS 内置音色 / 参考音频与语速；桌宠说话立刻生效")
        cur_tokens = pet_max_tokens(cfg, sku, stem)
        act_tok = menu.addAction(f"限制 Token…（{cur_tokens}）")
        act_tok.setToolTip("给这只桌宠设单次回复的 token 上限")
        cur_chars = pet_reply_chars(cfg, sku, stem)
        act_chars = menu.addAction(f"回复字数…（{cur_chars}）")
        act_chars.setToolTip("这只桌宠单条回复最多说多少字，默认 30；"
                             "只影响说话长短，不影响 token 上限")
        cur_search = bool(override.get("search", chat.get("search")))
        act_search = menu.addAction(
            ("✓ " if cur_search else "") + "服务端联网…")
        act_search.setToolTip("测试当前接口是否支持服务端联网搜索；支持才开启")
        try:
            from . import web_search as _web_search
        except ImportError:
            import web_search as _web_search
        cur_web = _web_search.enabled_for_pet(cfg, sku, stem)
        act_web = menu.addAction(
            ("✓ " if cur_web else "") + "联网检索（本地）…")
        act_web.setToolTip(
            "先本地搜一次再把结果发给模型；多个接口共用同一份，需 web_search 配置。"
            "默认开启，点一下可关掉这只桌宠")
        mode_now = str(override.get("search_mode",
                                    chat.get("search_mode")) or "tool")
        act_mode = menu.addAction(
            "联网模式：" + ("模型自主调用" if mode_now == "tool" else "先搜再喂")
            + "…")
        act_mode.setToolTip(
            "默认模型自主调用：由模型决定是否搜，需要接口支持 tools；"
            "先搜再喂：每次提问前固定搜一次。接口不支持 tools 时会自动退回。")
        act_hist = menu.addAction("聊天记录…")
        act_hist.setToolTip("查看 / 删除这只桌宠的本地聊天记录")
        act_mem = menu.addAction("记忆…")
        act_mem.setToolTip("查看 / 编辑 / 删除这只桌宠的本地长期记忆")
        act = menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        if act == act_sku:
            self._persona_one(out_dir, item)
        elif act == act_voice:
            self._voice_one(out_dir, item)
        elif act == act_tok:
            self._limit_tokens(sku, stem, cur_tokens)
        elif act == act_chars:
            self._limit_words(sku, stem, cur_chars)
        elif act == act_search:
            self._toggle_search(sku, stem, cur_search)
        elif act == act_web:
            self._toggle_web_search(sku, stem, cur_web)
        elif act == act_mode:
            self._choose_search_mode(sku, stem, mode_now)
        elif act == act_hist:
            try:
                from .chat_history_store import pet_key
            except ImportError:
                from chat_history_store import pet_key
            self.owner._open_chat_history(pet_key(sku, stem))
        elif act == act_mem:
            try:
                from .memory_store import pet_key
            except ImportError:
                from memory_store import pet_key
            self.owner._open_memory(pet_key(sku, stem))

    def _limit_tokens(self, sku: str, stem: str, current: int):
        """只改这只桌宠的单次回复 token 上限，不动接口与人设。"""
        try:
            from .chat_contract import write_pet_max_tokens
            from .token_limit_ui import TokenLimitDialog
        except ImportError:
            from chat_contract import write_pet_max_tokens
            from token_limit_ui import TokenLimitDialog
        value, ok = TokenLimitDialog.ask(
            self, "限制 Token", int(current),
            "这只桌宠单次回复最多生成多少 token。\n"
            "常用档位直接选；需要别的值选「自定义…」再填数字，"
            "填多少写多少。越大越慢、越贵，实际以模型支持为准。")
        if not ok:
            return
        try:
            write_pet_max_tokens(sku, stem, value)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "限制 Token", f"写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} token 上限 = {value}")

    def _limit_words(self, sku: str, stem: str, current: int):
        """只改这只桌宠的单条回复字数上限（写进 prompt），默认 30。"""
        try:
            from .chat_contract import (MAX_TEXT_CUSTOM, MIN_TEXT,
                                        write_pet_reply_chars)
        except ImportError:
            from chat_contract import (MAX_TEXT_CUSTOM, MIN_TEXT,
                                       write_pet_reply_chars)
        value, ok = QInputDialog.getInt(
            self, "回复字数", "单条回复最多多少字：", int(current),
            MIN_TEXT, MAX_TEXT_CUSTOM, 1)
        if not ok:
            return
        try:
            write_pet_reply_chars(sku, stem, value)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "回复字数", f"写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 回复字数上限 = {value}")

    def _toggle_search(self, sku: str, stem: str, current: bool):
        """联网搜索：已开则直接关；未开先发 1-token 探测，成功才写入。"""
        try:
            from .chat_contract import load_agent_config, write_pet_search
        except ImportError:
            from chat_contract import load_agent_config, write_pet_search
        if current:
            try:
                write_pet_search(sku, stem, False)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "联网搜索", f"写入失败：{exc}")
                return
            self.owner._log(f"[桌宠空间] {sku}/{stem} 联网搜索已关闭")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 正在测试联网搜索…")
        w = _AISearchProbeWorker(load_agent_config(), sku, stem, self)
        self._search_worker = w
        w.ok.connect(lambda msg, s=sku, t=stem: self._on_search_ok(s, t, msg))
        w.failed.connect(self._on_search_failed)
        w.finished.connect(self._clear_search_worker)
        w.start()

    def _clear_search_worker(self):
        w, self._search_worker = self._search_worker, None
        if w is not None:
            w.deleteLater()

    def closeEvent(self, event):
        # 音色对话框是窗口级模态的子窗：不主动关，主窗口关掉后它还会留在
        # 桌面上，导致 launch.py 退不出去。
        for name in ("_voice_dlg", "_trash_win"):
            win = getattr(self, name, None)
            if win is None:
                continue
            try:
                win.close()
            except RuntimeError:
                pass
            setattr(self, name, None)
        # 探测最长 5 秒；关窗时等它收尾，避免销毁运行中的 QThread
        w = self._search_worker
        if w is not None and w.isRunning():
            w.wait(5500)
        super().closeEvent(event)

    def _on_search_ok(self, sku: str, stem: str, msg: str):
        try:
            from .chat_contract import write_pet_search
        except ImportError:
            from chat_contract import write_pet_search
        try:
            write_pet_search(sku, stem, True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "联网搜索",
                                f"接口测试通过，但写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 联网搜索已开启（{msg}）")
        QMessageBox.information(
            self, "联网搜索",
            "当前接口支持联网搜索，已为这只桌宠开启。\n"
            "测试只发了 1 个 token，拿到回应后已立即断开。")

    def _on_search_failed(self, msg: str):
        self.owner._log(f"[桌宠空间] 联网搜索测试失败：{msg}")
        QMessageBox.warning(
            self, "联网搜索",
            "当前接口不支持联网搜索，保持关闭。\n\n"
            f"{msg}\n\n"
            "可以换用支持搜索的接口，或在 profiles 里声明 search 字段名。")

    def _toggle_web_search(self, sku: str, stem: str, current: bool):
        """本地联网检索：先搜再喂，多个接口共用同一份结果。"""
        try:
            from .chat_contract import load_agent_config, write_pet_web_search
            from . import web_search
        except ImportError:
            from chat_contract import load_agent_config, write_pet_web_search
            import web_search
        if not current and not web_search.ready(load_agent_config()):
            QMessageBox.information(
                self, "联网检索（本地）",
                "还没有可用的本地搜索配置。\n\n"
                "请在 desktop_pet/agent.json 里加 web_search 段：\n"
                '{"web_search": {"provider": "bocha", '
                '"key_env": "BOCHA_API_KEY"}}\n\n'
                "再把环境变量 BOCHA_API_KEY 设为博查的 key。"
                "配置好后再点这项开启。")
            return
        try:
            write_pet_web_search(sku, stem, not current)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "联网检索（本地）", f"写入失败：{exc}")
            return
        self.owner._log(
            f"[桌宠空间] {sku}/{stem} 本地联网检索已"
            f"{'关闭' if current else '开启'}")
        if not current:
            QMessageBox.information(
                self, "联网检索（本地）",
                "已为这只桌宠开启。\n"
                "默认让模型自己决定要不要搜索；搜到的结果和来源一起发给模型，"
                "没搜到的回合会明确说没查到，不会编数字。")

    def _choose_search_mode(self, sku: str, stem: str, current: str):
        """先搜再喂 / 模型自主调用；切换只写这只桌宠。"""
        try:
            from .chat_contract import write_pet_search_mode
        except ImportError:
            from chat_contract import write_pet_search_mode
        items = ["模型自主调用（默认，需接口支持 tools）", "先搜再喂（稳）"]
        choice, ok = QInputDialog.getItem(
            self, "联网模式", "这只桌宠的联网方式：", items,
            0 if current == "tool" else 1, False)
        if not ok:
            return
        mode = "tool" if choice.startswith("模型自主") else "inject"
        try:
            write_pet_search_mode(sku, stem, mode)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "联网模式", f"写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 联网模式：{mode}")
        if mode == "tool":
            QMessageBox.information(
                self, "联网模式",
                "已切到「模型自主调用」。\n"
                "模型会自己决定要不要搜；接口不支持 tools 时自动退回先搜再喂。")

    def _pick_chat_profile(self, sku: str, stem: str, name: str, entry: dict):
        """选中已保存配置：只绑当前这只桌宠，人设和其它桌宠原样保留。"""
        try:
            from .chat_contract import apply_pet_chat_profile
        except ImportError:
            from chat_contract import apply_pet_chat_profile
        try:
            apply_pet_chat_profile(sku, stem, entry)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "接口 / 模型", f"写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 已绑定对话模型：{name}")
        QMessageBox.information(
            self, "接口 / 模型",
            f"「{sku}/{stem}」已改用「{name}」。\n"
            "只影响这一只桌宠，同 SKU 其它桌宠和人设不受影响。")

    def _clear_sku_profile(self, sku: str, stem: str):
        try:
            from .chat_contract import clear_pet_chat_profile
        except ImportError:
            from chat_contract import clear_pet_chat_profile
        try:
            clear_pet_chat_profile(sku, stem)
        except OSError as exc:
            QMessageBox.warning(self, "接口 / 模型", f"写入失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 已回到全局接口")

    def _persona_one(self, out_dir: Path, item: dict):
        """「人设」：名字写回 manifest label，人设按这只桌宠写 agent.json。"""
        stem = str(item.get("stem") or "")
        sku = out_dir.name
        old = str(item.get("label") or stem)
        try:
            from .chat_contract import (load_agent_config, resolve_persona,
                                        write_pet_persona)
        except ImportError:
            from chat_contract import (load_agent_config, resolve_persona,
                                       write_pet_persona)
        entry = resolve_persona(load_agent_config(), sku, stem)
        dlg = PersonaDialog(self, old, str(entry.get("persona") or ""),
                            sku, stem, str(entry.get("story") or ""))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new, persona, story = dlg.values()
        if new != old and not self.owner._rename_pet(out_dir, item, new):
            return
        try:
            write_pet_persona(sku, stem, new or stem, persona,
                              story=story)
        except OSError as exc:
            self.owner._log(f"[错误] 写入 agent.json 失败：{exc}")
            return
        self.owner._log(f"[桌宠空间] {sku}/{stem} 名字 / 人设已保存")
        self.reload()

    def _voice_one(self, out_dir: Path, item: dict):
        """「音色」：按 SKU 保存 Qwen3-TTS 音色 / 参考音频与语速，下一条回复生效。"""
        sku = out_dir.name
        stem = str(item.get("stem") or "") if isinstance(item, dict) else ""
        try:
            from .chat_contract import load_agent_config
            from .voice_card import load_pool, load_voice_card, save_voice_card
            from .voice_picker_ui import VoicePickerDialog
        except ImportError:
            from chat_contract import load_agent_config
            from voice_card import load_pool, load_voice_card, save_voice_card
            from voice_picker_ui import VoicePickerDialog
        dlg = VoicePickerDialog(self, sku, load_voice_card(sku, stem=stem),
                                load_pool(), load_agent_config())
        self._voice_dlg = dlg          # 非模态：主窗口右上角 X 仍能关掉 launch

        def _save():
            values = dlg.values()
            try:
                save_voice_card(sku, stem=stem, **values)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "音色", f"保存失败：{exc}")
                return
            detail = (f"参考音频 {values['ref_audio']}"
                      if values["mode"] == "clone" else
                      f"内置音色 {values['speaker_id']}")
            self.owner._log(
                f"[桌宠空间] {sku}/{stem or '-'} 音色 = {detail}，语速 "
                f"{values['rate']:.2f}，语言 {values['lang']}")

        dlg.accepted.connect(_save)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _edit_one(self, out_dir: Path, item: dict):
        """「修改」：把桌宠还原到主界面画布，改完点竖条保存就覆盖原素材。"""
        if self.owner._edit_pet(out_dir, item):
            self.hide()

    def _chat_one(self, out_dir: Path, item: dict):
        """「和它说话」：复用桌宠自己的对话链路，不另造一套。"""
        src = out_dir / f"{item['stem']}.png"
        pet = None
        for old in getattr(self.owner, "_pets", []):
            try:
                if getattr(old.asset, "source", None) == src:
                    pet = old
                    break
            except RuntimeError:
                continue
        if pet is None:
            pet = self.owner._launch_pet(out_dir, item)
        if not getattr(pet, "chat_enabled", False):
            QMessageBox.information(
                self, "AI 对话",
                "对话默认关。\n\n先在窗口右上「AI 对话」里填好模型接口，"
                "勾选「对话」，再回来和它说话。")
            return
        pet._chat_prompt()

    def _refresh_trash(self):
        win = self._trash_win
        try:
            if win is not None and win.isVisible():
                win.reload()
        except RuntimeError:
            self._trash_win = None

    def _open_trash(self):
        win = self._trash_win
        try:
            if win is not None:
                win.isVisible()
        except RuntimeError:
            win = None
        if win is None:
            win = PetTrashWindow(self.owner, self)
            self._trash_win = win
        win.reload()
        win.show()
        win.raise_()
        win.activateWindow()


class PetTrashWindow(QWidget):
    """回收箱：被删除的桌宠先放这里，可恢复，也可永久清空。"""

    def __init__(self, owner, space):
        super().__init__(None)
        self.owner = owner
        self.space = space
        self.setObjectName("petTrashWin")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("回收箱")
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.availableGeometry()
            self.resize(min(1000, g.width() - 40), min(720, g.height() - 60))
        else:
            self.resize(1000, 720)
        self.setMinimumSize(640, 480)
        self.setStyleSheet(SPACE_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        title = QLabel("回收箱")
        title.setObjectName("spaceTitle")
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("spaceSub")
        self.btn_clear = QPushButton("清空回收箱")
        self.btn_clear.setObjectName("trashClear")
        self.btn_clear.setFixedHeight(34)
        self.btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_clear.clicked.connect(self._clear)
        btn_refresh = QPushButton("刷新")
        btn_refresh.setFixedHeight(34)
        btn_refresh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_refresh.clicked.connect(self.reload)
        head.addWidget(title)
        head.addSpacing(10)
        head.addWidget(self.lbl_count)
        head.addStretch(1)
        head.addWidget(self.btn_clear)
        head.addWidget(btn_refresh)
        root.addLayout(head)

        tip = QLabel("点「恢复」把桌宠放回桌宠空间；「清空回收箱」会永久删除这里的全部数据，无法恢复。")
        tip.setObjectName("spaceSub")
        tip.setWordWrap(True)
        root.addWidget(tip)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._host = QWidget()
        self._grid = QGridLayout(self._host)
        self._grid.setContentsMargins(0, 4, 0, 4)
        self._grid.setSpacing(20)
        scroll.setWidget(self._host)
        root.addWidget(scroll, 1)
        self.reload()

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_cute_backdrop(p, self.rect())

    def reload(self, *_):
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        rows_data = self.owner._scan_trash()
        self.lbl_count.setText(f"{len(rows_data)} 只待处理" if rows_data
                               else "回收箱是空的")
        self.btn_clear.setEnabled(bool(rows_data))
        cols = 3 if self.width() >= 980 else 2
        for i, (tdir, meta, png) in enumerate(rows_data):
            self._grid.addWidget(self._make_card(tdir, meta, png),
                                 i // cols, i % cols)
        if not rows_data:
            self._grid.addWidget(make_empty_state(
                "回收箱是空的",
                "在桌宠空间删除的桌宠会先放到这里，可随时恢复。"),
                0, 0, 1, cols)
        rows = (len(rows_data) + cols - 1) // cols
        for r in range(self._grid.rowCount()):
            self._grid.setRowStretch(r, 0)
        self._grid.setRowStretch(0 if not rows_data else max(rows, 1), 1)

    def _make_card(self, tdir: Path, meta: dict, png: Path | None) -> QWidget:
        name = str((meta.get("item") or {}).get("label")
                   or meta.get("stem") or tdir.name)
        card = QFrame()
        card.setObjectName("spaceCard")
        card.setFixedWidth(286)
        card.setSizePolicy(QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Preferred)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 14, 14, 12)
        cv.setSpacing(10)
        btn = QPushButton()
        btn.setObjectName("spaceThumb")
        btn.setFixedSize(250, 222)
        btn.setEnabled(False)          # 回收箱里的图只看不召唤
        if png is not None:
            pm = QPixmap(str(png))
            if not pm.isNull():
                pm = pm.scaled(240, 212, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
                btn.setIcon(QIcon(pm))
                btn.setIconSize(pm.size())
        row = QHBoxLayout()
        row.setSpacing(6)
        lbl = QLabel(name if len(name) <= 14 else name[:13] + "…")
        lbl.setToolTip(f"{name}\n删除于 {meta.get('deleted_at', '')}")
        lbl.setStyleSheet("color:#3e4a5c;font-weight:600;")
        btn_back = QPushButton("恢复")
        btn_back.setObjectName("trashRestore")
        btn_back.setFixedHeight(28)
        btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_back.clicked.connect(lambda _=False, d=tdir: self._restore(d))
        row.addWidget(lbl, 1)
        row.addWidget(btn_back)
        cv.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        cv.addLayout(row)
        return card

    def _restore(self, tdir: Path):
        try:
            name = self.owner._restore_trash(tdir)
        except Exception as exc:
            QMessageBox.warning(self, "恢复失败", f"{exc}")
            return
        self.owner._log(f"[回收箱] 已恢复 {name} 到桌宠空间")
        self.owner._refresh_space()
        self.space.reload()
        self.reload()

    def _clear(self):
        n = len(self.owner._scan_trash())
        if n == 0:
            return
        ok = QMessageBox.question(
            self, "清空回收箱",
            f"确定永久删除回收箱里的 {n} 只桌宠吗？\n所有数据都会被删掉，无法恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok != QMessageBox.StandardButton.Yes:
            return
        self.owner._empty_trash()
        self.owner._log(f"[回收箱] 已永久删除 {n} 只桌宠")
        self.reload()


class LaunchUI(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("图片转桌宠")
        scr = QApplication.primaryScreen()
        if scr:
            g = scr.availableGeometry()
            self.resize(min(1280, g.width() - 40),
                        min(880, g.height() - 60))
        else:
            self.resize(1280, 860)
        self.setMinimumSize(860, 540)
        self.setAcceptDrops(True)
        self._settings = QSettings("DesktopPet", "Cutter")
        geo = self._settings.value("ui/geometry")
        if geo is not None:
            try:
                self.restoreGeometry(geo)
            except TypeError:
                pass
        self._fit_window_on_screen()
        self._last_dir = str(self._settings.value("ui/last_dir") or "")
        self._running = False
        self._image_path: str = ""
        self._out_dir: Path | None = None
        self._pets: list[PetWindow] = []
        # 打开设置 / 开会等窗口时先把桌宠藏起来，否则它们置顶挡住界面
        self._ui_lock_depth = 0
        self._space_locked = False
        self._pets_locked = False
        self._pets_visible_before: list[PetWindow] = []
        # AI / 会议类窗口改用非模态：主窗口右上角 X 不会被 exec() 的模态锁住
        self._tool_dialogs: list[QDialog] = []
        self._closing = False
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        # 退出优先级最高：工具窗 / 弹窗开着时也能用 Ctrl+Q 关掉整个 launch.py
        self._quit_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        self._quit_shortcut.setContext(
            Qt.ShortcutContext.ApplicationShortcut)
        self._quit_shortcut.activated.connect(self.close)
        # 多只桌宠共用一个 pack：一个定时器驱动全部，并两两做碰撞分离。
        # 之前这里是各开各的窗口，两只桌宠会直接互相穿透。
        self._pack: PetPack | None = None
        # 抠图结果的状态：rgb/框/掩膜 + 输出路径；右侧选做步骤都基于它
        self._cut: dict | None = None
        self._hl_mask = None   # 当前高亮选区（裁切图坐标），切姿势/重绘时重新盖上
        self._sharpen = 0   # 边界锐化档位 0~3，剪切预览上方「边缘 −/+」调

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(10)
        right_inner = QWidget()
        right = QVBoxLayout(right_inner)
        right.setContentsMargins(0, 0, 0, 0)
        root.addLayout(left, 1)

        # ---- 左：标题 / 提示 / 画布（抠图结果直接画在这里） ----
        self.step_label = QLabel("准备就绪")
        f = QFont()
        f.setPointSize(16)
        f.setBold(True)
        self.step_label.setFont(f)
        self.step_label.setStyleSheet("color:#3e4a5c;")
        self.hint_label = QLabel("选一张白底图，框住主体，就能生成桌宠。眼睛和头发可以跳过。")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color:#8d99a8;")
        self.hint_label.setToolTip(
            "选择图片后点「开始处理」：框取手办并抠图。左边是框选出来的内容、"
            "右边是白底预览；每一步上方都有按钮（确认 / 撤销 / 重来 / 跳过 / 取消）。"
            "抠完手办会按本来大小停在画布中间：眼睛跟着鼠标看、按时间轴眨眼、发缕和衣摆随风飘，"
            "并左右轻摇；点左侧竖条「眼睛」「摆动」只暂停摇摆，方便标注。")
        self._step_bar = ui_kit.StepBar()
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self.step_label, 1)
        # 三步说明仍可随时按 F1 打开，顶部不再占用一个按钮
        # 输出参数收进齿轮：主界面只留步骤和预览
        self.btn_tools = ToolsButton()
        self.btn_tools.clicked.connect(self._open_tools)
        head.addWidget(self.btn_tools, 0, Qt.AlignmentFlag.AlignTop)
        self.btn_ai_model = AIModelButton()
        self.btn_ai_model.clicked.connect(self._open_ai_panel)
        head.addWidget(self.btn_ai_model, 0, Qt.AlignmentFlag.AlignTop)
        self.btn_settings = GearButton()
        self.btn_settings.clicked.connect(lambda: self._open_settings())
        head.addWidget(self.btn_settings, 0, Qt.AlignmentFlag.AlignTop)
        left.addLayout(head)
        left.addWidget(self.hint_label)
        left.addWidget(self._step_bar)
        self._help_shortcut = QShortcut(QKeySequence("F1"), self)
        self._help_shortcut.activated.connect(self._show_help)

        # 任务进度条：跑任务时来回走，结束时填满再收起
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(10)
        self.progress.setVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar { background:#eaf3fb; border:none; border-radius:5px; }"
            "QProgressBar::chunk { background:#62cdb8; border-radius:5px; }")
        self._progress_running = False
        left.addWidget(self.progress)

        # 效果预览工具条：每步做完先在画布上播一遍效果，u 回退、s 完成
        self.pv_bar = QWidget()
        pv_lay = QVBoxLayout(self.pv_bar)
        pv_lay.setContentsMargins(0, 2, 0, 2)
        pv_lay.setSpacing(2)
        pv_row = QWidget()
        pb = QHBoxLayout(pv_row)
        pb.setContentsMargins(0, 2, 0, 0)
        self.pv_label = QLabel("效果预览")
        self.btn_pv_back = QPushButton("回退 (u)")
        self.btn_pv_ok = QPushButton("保存 (s)")
        self.btn_pv_ok.setIcon(_save_icon())
        self.btn_pv_ok.setIconSize(QSize(16, 16))
        self.btn_pv_cancel = QPushButton("取消")
        # 边界锐化档位：0=不动，1~3 逐档加强，只作用于切割轮廓不去锐化整张图
        self.btn_sharpen_less = QPushButton("边缘 −")
        self.btn_sharpen_more = QPushButton("边缘 +")
        self.btn_sharpen_less.setToolTip("减弱轮廓锐化（0 = 不处理）")
        self.btn_sharpen_more.setToolTip(
            "加强切割边界：轮廓更实、2 档起把抠图吃掉的发丝补回来")
        self.lbl_sharpen = QLabel("0")
        self.lbl_sharpen.setToolTip("边界锐化档位 0~3（只动轮廓，不动画面内部）")
        self.lbl_sharpen.setMinimumWidth(24)
        self.lbl_sharpen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sharpen.setStyleSheet(
            "background:#fff6e8;border:2px solid #ffe2bd;border-radius:12px;"
            "color:#a06a1f;font-weight:700;")
        for b in (self.btn_pv_back, self.btn_pv_ok, self.btn_pv_cancel,
                  self.btn_sharpen_less, self.btn_sharpen_more):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sharpen_less.clicked.connect(lambda: self._change_sharpen(-1))
        self.btn_sharpen_more.clicked.connect(lambda: self._change_sharpen(1))
        pb.addWidget(self.pv_label)
        pb.addWidget(self.btn_pv_back)
        pb.addWidget(self.btn_pv_ok)
        pb.addWidget(self.btn_pv_cancel)
        pb.addSpacing(10)
        pb.addWidget(self.btn_sharpen_less)
        pb.addWidget(self.lbl_sharpen)
        pb.addWidget(self.btn_sharpen_more)
        pb.addStretch(1)
        self.btn_pv_back.clicked.connect(lambda: self.canvas._finish("back"))
        self.btn_pv_ok.clicked.connect(lambda: self.canvas._finish("ok"))
        self.btn_pv_cancel.clicked.connect(lambda: self.canvas._finish(None))
        self.pv_bar.setVisible(False)
        left.addWidget(self.pv_bar)
        pv_lay.addWidget(pv_row)
        lbl_edge = QLabel("边缘 ±：只调抠图轮廓的松紧——「+」补回被抠掉的发丝、"
                          "「−」减弱锐化去白边；0 = 不处理")
        lbl_edge.setWordWrap(True)
        lbl_edge.setStyleSheet("color:#8d99a8;font-size:12px;")
        pv_lay.addWidget(lbl_edge)

        # 每步操作条：框选 / 补点 / 眼眶 / 发缕 都能用鼠标点，不必记快捷键
        self.act_bar = QWidget()
        self.act_lay = QHBoxLayout(self.act_bar)
        self.act_lay.setContentsMargins(0, 0, 0, 6)
        self.act_lay.setSpacing(6)
        self.act_bar.setVisible(False)
        left.addWidget(self.act_bar)

        self.canvas = ImageCanvas()
        self.canvas.setMinimumWidth(320)
        # 画布占了大半窗口，拖图多半落在它上面：打开接收并转回主窗口
        self.canvas.accept_image_drop = True
        self.canvas.image_dropped.connect(self._load_image)
        # 眼眶标注时闭合/撤销一只眼，时间轴跟着实时长/缩一行
        self.canvas.eye_rows_hook = self._on_eye_rows_changed
        # 画布右下角「桌长」滑杆改动后，同步回设置里的平台宽度，保存时用同一份值
        self.canvas.plat_changed = self._on_canvas_plat_changed

        # 画布缩放条（滚轮/触控板之外再给一组按钮，眼睛细节好放大看）
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(6)
        zoom_row.addStretch(1)
        self.btn_zoom_out = QPushButton("－")
        self.btn_zoom_in = QPushButton("＋")
        self.lbl_zoom = QLabel("100%")
        self.btn_zoom_fit = QPushButton("适应窗口")
        for b in (self.btn_zoom_out, self.btn_zoom_in, self.btn_zoom_fit):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        for b in (self.btn_zoom_out, self.btn_zoom_in):
            b.setFixedSize(30, 24)
        self.btn_zoom_fit.setFixedHeight(24)
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_zoom.setFixedWidth(64)
        self.lbl_zoom.setStyleSheet("color:#58708a;font-weight:600;")
        self.btn_zoom_out.setToolTip("缩小")
        self.btn_zoom_in.setToolTip("放大")
        self.btn_zoom_fit.setToolTip("缩放到刚好铺满窗口")
        self.btn_zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1 / 1.2))
        self.btn_zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.2))
        self.btn_zoom_fit.clicked.connect(self.canvas.fit)
        zoom_row.addWidget(self.btn_zoom_out)
        zoom_row.addWidget(self.lbl_zoom)
        zoom_row.addWidget(self.btn_zoom_in)
        zoom_row.addWidget(self.btn_zoom_fit)
        self.canvas.zoom_hook = lambda pct: self.lbl_zoom.setText(f"{pct}%")
        left.addLayout(zoom_row)

        # 画布右侧：白底预览（成品放在白底上的效果，方便看边缘干不干净）
        self.pv_wrap = QWidget()
        self.pv_wrap.setFixedWidth(320)
        pv_lay = QVBoxLayout(self.pv_wrap)
        pv_lay.setContentsMargins(0, 0, 0, 0)
        pv_lay.setSpacing(4)
        pv_title = QLabel("白底预览")
        pv_title.setStyleSheet("color:#58708a;font-weight:700;")
        pv_lay.addWidget(pv_title)
        self.board = PreviewBoard()
        pv_lay.addWidget(self.board, 1)
        self.pv_wrap.setVisible(False)

        view_row = QHBoxLayout()
        view_row.setSpacing(10)
        view_row.addWidget(self.canvas, 1)
        view_row.addWidget(self.pv_wrap)
        left.addLayout(view_row, 1)

        # ---- 右：参数面板 ----
        right.setContentsMargins(8, 0, 0, 0)

        g_img = QGroupBox("图片")
        v = QVBoxLayout(g_img)
        v.setSpacing(8)
        pick_row = QHBoxLayout()
        pick_row.setSpacing(8)
        self.btn_pick = QPushButton("选择图片…")
        self.btn_pick.setMinimumHeight(34)
        self.btn_pick.clicked.connect(self._pick_image)
        self.lbl_image = QLabel("尚未选择")
        self.lbl_image.setWordWrap(True)
        self.lbl_image.setStyleSheet("color:#8d99a8;")
        pick_row.addWidget(self.btn_pick)
        pick_row.addWidget(self.lbl_image, 1)
        v.addLayout(pick_row)
        # 缩略图：卡片原来只有一行太窄，加一张预览图撑起来
        self.lbl_thumb = QLabel("选一张手办照片\n这里显示缩略图")
        self.lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_thumb.setMinimumHeight(132)
        self.lbl_thumb.setStyleSheet(
            "background:#fbfeff;border:2px dashed #dbe9f7;border-radius:16px;"
            "color:#aab6c4;")
        v.addWidget(self.lbl_thumb)
        right.addWidget(g_img)

        # 输出参数搬进齿轮「设置」，主界面右侧只留步骤与选项
        self.settings_dlg = self._make_settings_dialog()

        # ---- 选做：眼睛 / 摆动 的切换按钮搬到右侧竖条，这里只放面板 ----
        self.btn_tab_eyes = QPushButton("眼睛")
        self.btn_tab_sway = QPushButton("摆动")
        for b in (self.btn_tab_eyes, self.btn_tab_sway):
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_eyes.setChecked(True)

        self.opt_stack = QStackedWidget()
        right.addWidget(self.opt_stack)

        # ---- 眼睛面板：档位 / 标注 / 眨眼时间轴 合并成一张卡 ----
        page_eyes = QWidget()
        ev = QVBoxLayout(page_eyes)
        ev.setContentsMargins(0, 4, 0, 0)
        ev.setSpacing(8)

        g_eye = QGroupBox("眼睛处理")
        gv = QVBoxLayout(g_eye)
        gv.setSpacing(6)

        erow = QHBoxLayout()
        erow.addWidget(QLabel("当前档位"))
        self.cb_eye_level = ClickComboBox()
        for text, lv in EYE_LEVELS:
            self.cb_eye_level.addItem(text, lv)
        self.cb_eye_level.setToolTip(
            "画下一只眼前先选档位；同一张图里可以逐只混用\n"
            "L2 移虹膜、L1/L0 整块微移")
        erow.addWidget(self.cb_eye_level, 1)
        gv.addLayout(erow)
        self.cb_eye_level.currentIndexChanged.connect(self._on_eye_level_changed)

        # 两个效果总开关：预览与生成的素材都按这里走
        srow = QHBoxLayout()
        srow.setSpacing(12)
        self.ck_gaze = CuteCheckBox("鼠标跟踪")
        self.ck_gaze.setChecked(True)
        self.ck_gaze.setToolTip("眼睛跟着鼠标动；关掉后眼睛定住不动（预览与桌宠都生效）")
        self.ck_gaze.stateChanged.connect(self._on_eye_switch)
        self.ck_blink = CuteCheckBox("眨眼")
        self.ck_blink.setChecked(True)
        self.ck_blink.setToolTip("关掉后完全不眨眼（预览与桌宠都生效）")
        self.ck_blink.stateChanged.connect(self._on_eye_switch)
        srow.addWidget(self.ck_gaze)
        srow.addWidget(self.ck_blink)
        srow.addStretch(1)
        gv.addLayout(srow)

        self.btn_eyes = QPushButton("眼睛处理…（眼眶标注）")
        self.btn_eyes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_eyes.setEnabled(False)
        self.btn_eyes.clicked.connect(self._annotate_eyes)
        gv.addWidget(self.btn_eyes)

        lbl_eye = QLabel("每只眼按当前档位打标，时间轴里可按眼逐只改（L1-1、L1-2）")
        lbl_eye.setWordWrap(True)
        lbl_eye.setStyleSheet("color:#8d99a8;")
        gv.addWidget(lbl_eye)

        # 分节线 + 小标题：同一张卡里接着配眨眼时间轴（虚线留出呼吸感）
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.NoFrame)
        sep.setFixedHeight(9)
        sep.setStyleSheet(
            "border:none;border-top:2px dashed #e6eef9;background:transparent;")
        gv.addWidget(sep)
        lbl_blink = QLabel("眨眼时间轴")
        lbl_blink.setStyleSheet("color:#3e4a5c;font-weight:700;font-size:14px;")
        gv.addWidget(lbl_blink)

        bv = gv
        self.ck_blink_plan = CuteCheckBox("按时间轴眨眼（不勾选则随机眨眼）")
        self.ck_blink_plan.setChecked(True)
        self.ck_blink_plan.stateChanged.connect(self._refresh_pet)
        bv.addWidget(self.ck_blink_plan)

        self.tb_blink = QTableWidget(0, 5)
        self.tb_blink.setHorizontalHeaderLabels(
            ["眼睛", "当前档位", "时刻 (s)", "闭眼时长 (s)", "半眼"])
        _hdr_tips = (
            "眼睛编号：一行一只眼，1 = 左眼、2 = 右眼、3 = 第三只眼…",
            "这一只眼的档位，如 L1-1（自动 / L2 / L1 / L0）；还没标眼眶时是 -",
            "在循环周期内的触发时刻（秒）",
            "闭眼保持时长（秒）",
            "勾选后这只眼只闭一半（半眼）；需要眼眶 mask，未标注的素材不生效",
        )
        for c, tip_text in enumerate(_hdr_tips):
            self.tb_blink.horizontalHeaderItem(c).setToolTip(tip_text)
        self.tb_blink.verticalHeader().setVisible(False)
        self.tb_blink.setAlternatingRowColors(True)
        self.tb_blink.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.tb_blink.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed)
        hh = self.tb_blink.horizontalHeader()
        hh.setMinimumSectionSize(44)
        # 一行一只眼：档位一列按内容给宽，时刻占用剩余空间
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tb_blink.setFixedHeight(100)
        self.tb_blink.itemChanged.connect(self._on_blink_cell_changed)
        self.tb_blink.itemSelectionChanged.connect(self._highlight_selection)
        bv.addWidget(self.tb_blink)

        brow = QHBoxLayout()
        self.btn_blink_del = QPushButton("删除选中")
        self.btn_blink_clear = QPushButton("清空")
        for b in (self.btn_blink_del, self.btn_blink_clear):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            brow.addWidget(b)
        self.btn_blink_del.clicked.connect(self._remove_blink_objects)
        self.btn_blink_clear.clicked.connect(self._clear_blink_objects)
        bv.addLayout(brow)

        crow = QHBoxLayout()
        crow.addWidget(QLabel("循环周期"))
        self.sp_blink_cycle = ClickDoubleSpinBox()
        self.sp_blink_cycle.setRange(1.0, 120.0)
        self.sp_blink_cycle.setDecimals(1)
        self.sp_blink_cycle.setSingleStep(0.5)
        self.sp_blink_cycle.setValue(8.0)
        self.sp_blink_cycle.setSuffix(" s")
        self.sp_blink_cycle.valueChanged.connect(self._refresh_pet)
        crow.addWidget(self.sp_blink_cycle)
        bv.addLayout(crow)

        ev.addWidget(g_eye)
        self.opt_stack.addWidget(page_eyes)

        # ---- 摆动面板：头发与衣服共用同一套标注与列表 ----
        page_sway = QWidget()
        sv = QVBoxLayout(page_sway)
        sv.setContentsMargins(0, 4, 0, 0)
        sv.setSpacing(8)
        g_sway = QGroupBox("飘动区域（头发 / 衣服）")
        self._sway_panel = g_sway   # 点这块面板以外才取消行选中（含「删除选中」按钮）
        gs = QVBoxLayout(g_sway)
        gs.setSpacing(8)

        trow = QHBoxLayout()
        trow.addWidget(QLabel("类型"))
        self.cb_sway_type = ClickComboBox()
        self.cb_sway_type.addItem("头发（发缕）", "hair")
        self.cb_sway_type.addItem("衣服 / 小物件", "cloth")
        self.cb_sway_type.setToolTip("标注与列表都作用于这一类型；两类的飘动物理完全一样")
        trow.addWidget(self.cb_sway_type, 1)
        gs.addLayout(trow)

        self.btn_sway = QPushButton("标注飘动区域…（多边形）")
        self.btn_sway.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sway.setEnabled(False)
        self.btn_sway.clicked.connect(self._annotate_sway)
        gs.addWidget(self.btn_sway)
        lbl_sway = QLabel("沿一缕头发或衣摆的轮廓点一圈（第一个顶点 = 固定端），回车/「闭合」闭合；"
                          "右键拖动可平移图片；可继续画下一块。标完会先播飘动预览："
                          "u 回退重画、s 保存。不标注就不做飘动，不影响出素材。")
        lbl_sway.setWordWrap(True)
        lbl_sway.setStyleSheet("color:#8d99a8;")
        gs.addWidget(lbl_sway)

        lbl_sway_list = QLabel("飘动区域列表（头发与衣服共用；点一行会亮起流光）")
        lbl_sway_list.setStyleSheet("color:#3e4a5c;font-weight:700;font-size:14px;")
        gs.addWidget(lbl_sway_list)

        self.tb_sway = QTableWidget(0, 5)
        self.tb_sway.setHorizontalHeaderLabels(
            ["类型", "区域", "摆动轴", "幅度", "偏置°"])
        self.tb_sway.horizontalHeaderItem(0).setToolTip(
            "头发 / 衣服：两类共用同一套飘动物理")
        self.tb_sway.horizontalHeaderItem(1).setToolTip(
            "区域编号：1 = 第一条画的多边形")
        self.tb_sway.horizontalHeaderItem(2).setToolTip(
            "这块区域的摆动轴（往返轴），不是「往哪边飘」；\n"
            "默认 = 沿发丝 / 衣摆法线；标了 ⊥ 表示所选方向与丝长太近，已自动改用垂直分量")
        self.tb_sway.horizontalHeaderItem(3).setToolTip(
            "这块区域自己的摆动幅度：拖动即可调整，0 = 这块不动")
        self.tb_sway.horizontalHeaderItem(4).setToolTip(
            "这块区域的常值角度偏置（−45°~+45°）：0 = 只有往返摆动，"
            "正负值让摆动整体偏向一侧")
        self.tb_sway.verticalHeader().setVisible(False)
        self.tb_sway.setAlternatingRowColors(True)
        self.tb_sway.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.tb_sway.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        sv_hdr = self.tb_sway.horizontalHeader()
        # 列宽按面板实际宽度收紧：整表不出横向滚动条，内容多了只上下滚
        sv_hdr.setMinimumSectionSize(30)
        for col in range(3):
            sv_hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        sv_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        sv_hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tb_sway.setColumnWidth(0, 40)
        self.tb_sway.setColumnWidth(1, 56)
        self.tb_sway.setColumnWidth(2, 64)
        self.tb_sway.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tb_sway.setWordWrap(False)
        self.tb_sway.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tb_sway.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tb_sway.verticalHeader().setDefaultSectionSize(34)
        self.tb_sway.setFixedHeight(150)
        self.tb_sway.itemSelectionChanged.connect(self._highlight_selection)
        gs.addWidget(self.tb_sway)

        grow = QHBoxLayout()
        self.btn_sway_del = QPushButton("删除选中")
        self.btn_sway_clear = QPushButton("清空")
        for b in (self.btn_sway_del, self.btn_sway_clear):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            grow.addWidget(b)
        self.btn_sway_del.clicked.connect(self._remove_sway_rows)
        self.btn_sway_clear.clicked.connect(self._clear_sway_rows)
        gs.addLayout(grow)
        sv.addWidget(g_sway)
        sv.addStretch(1)
        self.opt_stack.addWidget(page_sway)

        self.btn_tab_eyes.clicked.connect(lambda: self._switch_opt_page(0))
        self.btn_tab_sway.clicked.connect(lambda: self._switch_opt_page(1))
        self.opt_stack.setCurrentIndex(0)
        right.addStretch(1)

        # 参数区放进滚动区：窗口变矮时也能滚到“眨眼时间轴”，按钮和日志常驻底部
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(right_inner)
        self._right_scroll = scroll

        self.btn_start = QPushButton("开始处理（框取手办并抠图）")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumHeight(36)
        self.btn_start.clicked.connect(self._start)
        self.btn_start.setToolTip("框取手办并抠图")

        self.ck_launch = CuteCheckBox("生成后启动桌宠")
        self.ck_launch.setChecked(True)

        self.btn_build = QPushButton("生成素材并启动桌宠")
        self.btn_build.setObjectName("primary")
        self.btn_build.setMinimumHeight(36)
        self.btn_build.setEnabled(False)
        self.btn_build.clicked.connect(self._build)

        self.btn_space = QPushButton("宠物空间")
        self.btn_space.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_space.clicked.connect(self.open_pet_space)

        self.btn_purge = QPushButton("永久删除桌宠")
        self.btn_purge.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_purge.clicked.connect(self.open_purge_pets)

        g_log = QGroupBox("日志")
        g_log.setMinimumHeight(70)
        g_log.setMaximumHeight(130)
        lv = QVBoxLayout(g_log)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setStyleSheet("font-family: monospace;")
        lv.addWidget(self.log)

        right_wrap = QWidget()
        right_wrap.setFixedWidth(424)
        right_wrap.setStyleSheet(PANEL_QSS)
        rw = QVBoxLayout(right_wrap)
        rw.setContentsMargins(2, 2, 2, 2)
        rw.setSpacing(10)
        rw.addWidget(scroll, 1)
        rw.addWidget(self.btn_start)
        rw.addWidget(self.ck_launch)
        rw.addWidget(g_log)

        # ---- 画布右侧竖条：每个功能一个小图标 ----
        self.btn_motion = QPushButton("动作参数")
        self.btn_motion.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_motion.clicked.connect(lambda: self._open_settings(anim=True))

        self.btn_table = QPushButton("小桌子")
        self.btn_table.setCheckable(True)
        self.btn_table.setEnabled(False)
        self.btn_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_table.clicked.connect(self._toggle_table)

        self.rail = QFrame()
        self.rail.setObjectName("sideRail")
        self.rail.setFixedWidth(68)
        self.rail.setFixedHeight(7 * 48 + 6 * 12 + 2 * 14 + 4)
        self.rail.setStyleSheet(PANEL_QSS)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(9, 14, 9, 14)
        rl.setSpacing(12)
        for btn, kind, color, tip in (
                (self.btn_motion, "tune", "#e08a4f",
                 "动作参数：头发 / 衣物飘动、回弹、摇摆"),
                (self.btn_tab_sway, "sway", "#8a6fd4",
                 "摆动：标注头发 / 衣服的飘动区域，共用同一套物理"),
                (self.btn_tab_eyes, "eye", "#3b8fd4",
                 "眼睛：标注眼眶 / 调眨眼时间轴"),
                (self.btn_table, "table", "#b07a4c",
                 "小桌子：开启重力，桌宠从上方落到桌面上；下落系数在动作参数里"),
                (self.btn_build, "save", "#2f9c88",
                 "保存素材并启动桌宠（PNG / WebP / manifest）"),
                (self.btn_space, "house", "#c9854f",
                 "桌宠空间：查看已生成的桌宠，召唤 / 人设 / 删除 / 回收箱"),
                (self.btn_purge, "trash", "#e05252",
                 "永久删除桌宠：删除界面上有问题的桌宠，无法找回")):
            btn.setText("")
            btn.setObjectName("railBtn")
            btn.setIcon(_rail_icon(kind, color))
            btn.setIconSize(QSize(28, 28))
            btn.setFixedSize(48, 48)
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rl.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        rl.addStretch(1)
        rail_col = QVBoxLayout()
        rail_col.setContentsMargins(0, 0, 0, 0)
        rail_col.addStretch(1)
        rail_col.addWidget(self.rail, 0, Qt.AlignmentFlag.AlignVCenter)
        rail_col.addStretch(1)
        root.addLayout(rail_col, 0)
        root.addWidget(right_wrap, 0)

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_cute_backdrop(p, self.rect())

    # ---------- 设置 ----------
    def _make_settings_dialog(self) -> QDialog:
        """齿轮「设置」：SKU / 名称 / 素材边长 / 显示高度 / 引擎 / 设备。

        控件还是原来的那批（self.ed_sku 等），生成流程读到的就是弹窗里的值，
        所以改完直接关掉即可，不需要「确定/取消」再回写一份。
        """
        dlg = QDialog(self)
        dlg.setWindowTitle("设置")
        dlg.setObjectName("settingsWin")
        dlg.setModal(False)
        dlg.setStyleSheet(PANEL_QSS + "\nQDialog#settingsWin{background:#fbfeff;}")
        dlg.setMinimumSize(500, 420)
        dlg.resize(560, min(720, QApplication.primaryScreen().availableGeometry().height() - 80)
                   if QApplication.primaryScreen() else 700)
        dlg.setSizeGripEnabled(True)

        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        g_out = QGroupBox("输出")
        grid = QVBoxLayout(g_out)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("SKU"))
        self.ed_sku = QLineEdit("custom")
        self.ed_sku.setToolTip("素材输出到用户数据目录的 assets/<SKU>/（升级不丢）")
        row1.addWidget(self.ed_sku)
        grid.addLayout(row1)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("名称"))
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("默认：图片名_pet")
        row2.addWidget(self.ed_name)
        grid.addLayout(row2)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("素材边长"))
        self.sp_size = ClickSpinBox()
        self.sp_size.setRange(64, 1024)
        self.sp_size.setValue(512)
        row3.addWidget(self.sp_size)
        row3.addWidget(QLabel("显示高度"))
        self.sp_height = ClickSpinBox()
        self.sp_height.setRange(0, 2000)
        self.sp_height.setSpecialValueText("自动")
        row3.addWidget(self.sp_height)
        grid.addLayout(row3)
        row4 = QHBoxLayout()
        row4.addWidget(QLabel("引擎"))
        self.cb_engine = ClickComboBox()
        self.cb_engine.addItems(["auto", "sam", "grabcut"])
        row4.addWidget(self.cb_engine)
        row4.addWidget(QLabel("设备"))
        self.cb_device = ClickComboBox()
        self.cb_device.addItems(["cuda", "cpu"])
        row4.addWidget(self.cb_device)
        grid.addLayout(row4)
        v.addWidget(g_out)

        # 动作参数：飘动（头发/衣物共用）/ 身体摇摆 / 回弹弹簧，改完画布上的桌宠立刻按新参数动
        g_anim = QGroupBox("动作参数")
        ag = QGridLayout(g_anim)
        ag.setHorizontalSpacing(10)
        ag.setVerticalSpacing(8)

        def _anim_row(r, text, w, tip):
            ag.addWidget(QLabel(text), r, 0)
            w.setToolTip(tip)
            ag.addWidget(w, r, 1)

        # 拖动条 0~3.0×（0 = 停止），数字框可手输更高，如 5.0×
        self.sp_hair_speed = AnimSlider(value=1.0)
        _anim_row(0, "飘动速度（头发/衣物）", self.sp_hair_speed,
                  "头发与衣摆共用的飘动速度：拖动条 0~3.0×（0 = 停止）；也可以直接在右侧输入更大，如 5.0×")

        self.sp_hair_amp = AnimSlider(value=1.0)
        _anim_row(1, "飘动摆幅（头发/衣物）", self.sp_hair_amp,
                  "发梢 / 衣摆摆动的幅度，越大越飘；0 = 不摆")

        self.sp_hair_stiff = AnimSlider(value=1.0)
        _anim_row(2, "回弹刚度", self.sp_hair_stiff,
                  "弹簧回弹的力度：越大回得越急、越硬")

        self.sp_hair_damp = AnimSlider(value=1.0)
        _anim_row(3, "回弹阻尼", self.sp_hair_damp,
                  "停下来的快慢：越大越快稳定，越小晃得越久")

        self.sp_sway_deg = AnimSlider(lo=0.0, hi=8.0, value=2.4, step=0.2,
                                      suffix=" °")
        _anim_row(4, "摇摆角度", self.sp_sway_deg,
                  "身体左右摇摆的幅度，0 = 不摇（拖动条 0~8°，也可以手输更大）")

        self.sp_sway_speed = AnimSlider(value=1.0)
        _anim_row(5, "摇摆速度", self.sp_sway_speed,
                  "身体一左一右的快慢；0 = 停住不摇")

        self.sp_bounce = AnimSlider(lo=0.0, hi=1.0, value=0.45, step=0.05)
        _anim_row(6, "回弹系数", self.sp_bounce,
                  "小桌子模式下落到桌面的反弹力度：0 = 不弹直接停住，"
                  "越大弹得越高（0~1.0，也可以手输更大，1 = 原速弹回）")

        self.sp_fall = AnimSlider(lo=0.0, hi=3.0, value=1.0, step=0.1)
        _anim_row(7, "下落系数", self.sp_fall,
                  "小桌子模式下的下落加速度：越大掉得越快，0 = 悬在桌面上方不落")

        self.sp_plat = AnimSlider(lo=10.0, hi=2000.0, value=60.0, step=5.0,
                                  suffix=" %", decimals=0, log=True)
        _anim_row(8, "平台宽度", self.sp_plat,
                  "小桌子平台占当前窗口显示宽度的百分比：60% = 窗口六成宽（默认），"
                  "100% = 正好铺满窗口；缩放或改窗口大小时，桌板仍按这个比例重算，"
                  "所以缩到 5% 拖到 100% 也会铺满整个窗口；开着桌子时拖动立刻生效")
        ag.setColumnStretch(1, 1)
        for w in (self.sp_hair_speed, self.sp_hair_amp, self.sp_hair_stiff,
                  self.sp_hair_damp, self.sp_sway_deg, self.sp_sway_speed,
                  self.sp_bounce, self.sp_fall, self.sp_plat):
            w.valueChanged.connect(self._apply_anim_params)
            # 手输数字时先不重建（重建会抢帧、把输入打断），输完再应用
            w.spin.editingFinished.connect(self._on_anim_edit_done)
        self.btn_ai_motion = QPushButton("AI 生成参数…")
        self.btn_ai_motion.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ai_motion.setToolTip(
            "用独立 ai_motion.json 调用大模型，生成九项动作参数、逐区域摆动"
            "与 joy/sleepy/angry/sad/shy 覆盖层；逐项勾选后才写入 manifest")
        self.btn_ai_motion.clicked.connect(self._open_ai_motion)
        ag.addWidget(self.btn_ai_motion, 9, 0, 1, 2)
        self.btn_ai_annotate = QPushButton("AI 标注报告…")
        self.btn_ai_annotate.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ai_annotate.setToolTip(
            "只读报告：把当前切割图发给模型，返回眼眶/嘴/发缕/摆动候选坐标；"
            "不写 manifest，真眼由人确认")
        self.btn_ai_annotate.clicked.connect(self._open_ai_annotate)
        ag.addWidget(self.btn_ai_annotate, 10, 0, 1, 2)
        self.btn_quality = QPushButton("切割质检…")
        self.btn_quality.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_quality.setToolTip(
            "只读打分：白边 / 阴影 / 软边 / 覆盖率；不自动重切、不覆盖结果")
        self.btn_quality.clicked.connect(self._open_cut_quality)
        ag.addWidget(self.btn_quality, 11, 0, 1, 2)
        self.btn_text_guide = QPushButton("文本引导框选…")
        self.btn_text_guide.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_text_guide.setToolTip(
            "AUTH-02：用文本提示调用本地命令后端或本地 GroundingDINO 权重，"
            "只返回只读框预览；不下载权重、不自动改切割框")
        self.btn_text_guide.clicked.connect(self._open_text_guide)
        ag.addWidget(self.btn_text_guide, 12, 0, 1, 2)
        v.addWidget(g_anim)

        tip = QLabel("改完直接关掉即可：动作参数立刻作用在画布上的桌宠，"
                     "其余下次「生成素材」时生效。")
        tip.setStyleSheet("color:#8d99a8;")
        tip.setWordWrap(True)
        v.addWidget(tip)

        btn_done = QPushButton("完成")
        btn_done.setObjectName("primary")
        btn_done.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_done.clicked.connect(dlg.accept)
        v.addWidget(btn_done, 0, Qt.AlignmentFlag.AlignRight)
        return dlg

    def _open_settings(self, anim: bool = False):
        """打开设置；anim=True 时（竖条「动作参数」）直接把光标落到动作常数第一项。"""
        dlg = self.settings_dlg
        dlg.adjustSize()
        if not dlg.isVisible():
            c = self.geometry().center()
            dlg.move(c.x() - dlg.width() // 2, c.y() - dlg.height() // 2)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        if anim:
            self.sp_hair_speed.spin.setFocus(Qt.FocusReason.OtherFocusReason)
            self.sp_hair_speed.spin.selectAll()

    def _show_tool_dialog(self, dlg: QDialog):
        """非模态打开 AI / 会议窗口，主窗口随时能用右上角 X 退出。

        以前用 ``exec()`` 是应用级模态，AI 助手一开，主窗口（launch.py）
        的关闭按钮就点不动。改成 ``show()`` 后主窗口保持可用；因为收不到
        ``WindowBlocked``，桌宠改由 ``_tool_dialogs`` 计数主动隐藏。
        """
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._tool_dialogs = [d for d in self._tool_dialogs
                              if self._dialog_alive(d)]
        self._tool_dialogs.append(dlg)
        dlg.destroyed.connect(lambda _o=None, d=dlg: self._drop_tool_dialog(d))
        self._sync_pet_visibility()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    @staticmethod
    def _dialog_alive(dlg) -> bool:
        try:
            dlg.windowTitle()
            return True
        except RuntimeError:          # Qt 对象已销毁
            return False

    def _drop_tool_dialog(self, dlg):
        self._tool_dialogs = [d for d in self._tool_dialogs if d is not dlg]
        self._sync_pet_visibility()

    def _fit_window_on_screen(self):
        """恢复的几何若不在任何屏幕上（拔掉外接屏/改分辨率），拉回主屏居中。"""
        rect = self.frameGeometry()
        for screen in QApplication.screens():
            inter = screen.availableGeometry().intersected(rect)
            if inter.width() >= 160 and inter.height() >= 120:
                return
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        g = scr.availableGeometry()
        w = max(self.minimumWidth(), min(self.width(), g.width() - 40))
        h = max(self.minimumHeight(), min(self.height(), g.height() - 60))
        self.resize(w, h)
        self.move(g.x() + (g.width() - w) // 2,
                  g.y() + (g.height() - h) // 2)

    def closeEvent(self, event):
        """关主窗口前先收掉非模态工具窗，避免它们把程序挂在后台。"""
        self._settings.setValue("ui/geometry", self.saveGeometry())
        self._settings.setValue("ui/last_dir", self._last_dir)
        self._closing = True
        for dlg in list(self._tool_dialogs):
            try:
                dlg.close()
            except RuntimeError:
                pass
        self._tool_dialogs = []
        # 桌宠空间 / 回收箱是独立顶层窗，不关掉会一直留着（音色窗是它们的子窗）
        for name in ("_space_win", "_trash_win"):
            win = getattr(self, name, None)
            if win is None:
                continue
            try:
                win.close()
            except RuntimeError:
                pass
            setattr(self, name, None)
        # 工具窗关完；若之前有桌宠在跑，恢复显示，避免留下看不见的进程
        self._closing = False
        self._sync_pet_visibility()
        super().closeEvent(event)

    def _open_tools(self):
        """下载配置：一键检测并勾选下载可选工具（语音合成 / ffmpeg）。"""
        old = getattr(self, "_tools_panel", None)
        if old is not None and self._dialog_alive(old) and old.isVisible():
            old.raise_()
            old.activateWindow()
            return
        dlg = ToolsDialog(self)
        self._tools_panel = dlg
        dlg.destroyed.connect(lambda *_: setattr(self, "_tools_panel", None))
        self._show_tool_dialog(dlg)

    def _open_ai_panel(self):
        """AI 图标：对话、模型接口、开关与工具集中入口。"""
        old = getattr(self, "_ai_panel", None)
        if old is not None and self._dialog_alive(old) and old.isVisible():
            old.raise_()
            old.activateWindow()
            return
        dlg = AIPanelDialog(self)
        self._ai_panel = dlg
        dlg.destroyed.connect(lambda *_: setattr(self, "_ai_panel", None))
        self._show_tool_dialog(dlg)

    def _open_ai_model(self):
        """齿轮旁的 AI：模型接口（地址 / 模型 ID / 密钥），保存到本地配置。"""
        from ai_motion_contract import AIGenError, load_config, save_config

        try:
            cfg = load_config()
        except AIGenError as exc:
            QMessageBox.warning(self, "模型接口", str(exc))
            return
        dlg = _AIModelDialog(self, cfg)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.result_cfg is None:
            return
        try:
            save_config(dlg.result_cfg)
        except OSError as exc:
            QMessageBox.warning(self, "模型接口", f"保存失败：{exc}")
            return
        self._log("[AI] 模型接口已保存到本地 ai_motion.json"
                  "（密钥文件不入库，权限 0600）")

    # ---------- 外部入口 ----------
    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择手办照片", self._last_dir,
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*)")
        if path:
            self._load_image(path)

    def _load_image(self, path: str):
        if not path or not Path(path).is_file():
            return
        # 抠图 / 标注流程还在跑时换图，会让流程最后写回上一张图的结果
        if self._running:
            self._log("[提示] 任务进行中，先完成或取消再换图")
            return
        self._last_dir = str(Path(path).parent)
        self._image_path = path
        self.lbl_image.setText(Path(path).name)
        self.lbl_image.setToolTip(path)
        pix = QPixmap(path)
        if not pix.isNull():
            self.lbl_thumb.setText("")
            self.lbl_thumb.setPixmap(pix.scaled(
                max(120, self.lbl_thumb.width() or 240), 132,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        if not self.ed_name.text():
            self.ed_name.setPlaceholderText(Path(path).stem + "_pet")
        # 换图后旧的剪切结果作废，否则选做/生成还会作用在上一张图上
        self._cut = None
        self.board.clear()
        self.pv_wrap.setVisible(False)
        self.step_label.setText("准备就绪")
        self._step_bar.set_step(0)
        self._set_busy(False)
        # 先预览源图
        try:
            im = Image.open(path)
            rgba = np.array(self._rotated_rgba(im))
            self.canvas.set_image(rgba[..., :3].copy())
        except Exception as exc:
            self._log(f"[错误] 读图失败：{exc}")

    # ---------- 拖拽 / 帮助 ----------
    def dragEnterEvent(self, event):
        mime = event.mimeData()
        urls = mime.urls() if mime.hasUrls() else []
        if any(u.isLocalFile()
               and Path(u.toLocalFile()).suffix.lower() in IMAGE_SUFFIXES
               for u in urls):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if Path(path).suffix.lower() in IMAGE_SUFFIXES:
                self._load_image(path)
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def _show_help(self):
        dlg = ui_kit.AppDialog(
            self, "三步做出桌宠",
            "选图 → 框主体 → 生成。眼睛和头发都可以跳过。", width=560)
        body = QLabel(
            "<div style='line-height:170%'>"
            "<b>1. 选图</b>：点「选择图片」，或把白底图直接拖进窗口。<br>"
            "<b>2. 框主体</b>：拖框圈住主体，回车确认；右侧可以补点、预览。<br>"
            "<b>3. 生成</b>：需要眨眼就标眼睛，不需要直接点生成。<br><br>"
            "<b>快捷键</b><br>"
            "回车：确认当前步骤　·　S：跳过<br>"
            "U：回退一步　·　F1：打开这份说明<br>"
            "滚轮 / ＋－：缩放画布"
            "</div>")
        body.setWordWrap(True)
        dlg.add_widget(body)
        dlg.add_button(ui_kit.PrimaryButton("知道了"), default=True)
        dlg.exec()

    def _rotated_rgba(self, im: Image.Image):
        exif = im.getexif().get(274, 1)
        rgba = im.convert("RGBA")
        if exif in (3, 6, 8):
            rgba = rgba.transpose({3: Image.ROTATE_180,
                                   6: Image.ROTATE_270,
                                   8: Image.ROTATE_90}[exif])
        return rgba

    # ---------- 桌宠空间 ----------
    def _scan_saved_pets(self) -> list[tuple[Path, dict, Path]]:
        """扫 assets/<sku>/manifest.json，列出所有已生成、图片还在的桌宠。"""
        out: list[tuple[Path, dict, Path]] = []
        if not DEFAULT_OUT.exists():
            return out
        for d in DEFAULT_OUT.iterdir():
            mp = d / "manifest.json"
            if not d.is_dir() or not mp.exists():
                continue
            try:
                data = json.loads(mp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            for it in data.get("items") or []:
                stem = str(it.get("stem") or "")
                png = d / f"{stem}.png"
                if stem and png.exists():
                    out.append((d, it, png))
        out.sort(key=lambda t: t[2].stat().st_mtime, reverse=True)  # 新生成的排前面
        return out

    def _pet_labels(self) -> dict[str, str]:
        """落盘键 → 用户在人设里改过的显示名（manifest ``label``）。"""
        try:
            from .memory_store import pet_key
        except ImportError:
            from memory_store import pet_key
        labels = {}
        for d, it, _png in self._scan_saved_pets():
            stem = str(it.get("stem") or "")
            key = pet_key(d.name, stem)
            labels[key] = str(it.get("label") or stem or key)
        return labels

    def _history_skus(self) -> list[str]:
        """已知桌宠键：桌宠空间里的（``sku--stem``）+ 本地已有聊天记录的。"""
        try:
            from .chat_history_store import list_skus, pet_key
        except ImportError:
            from chat_history_store import list_skus, pet_key
        names = {pet_key(d.name, it.get("stem"))
                 for d, it, _png in self._scan_saved_pets()}
        names.update(list_skus())
        return sorted(names)

    def _open_chat_history(self, sku: str = ""):
        """打开「聊天记录」窗口；可指定先看哪个 SKU。"""
        try:
            from .chat_history_ui import ChatHistoryWindow
        except ImportError:
            from chat_history_ui import ChatHistoryWindow
        win = getattr(self, "_history_win", None)
        try:
            if win is not None:
                win.isVisible()
        except RuntimeError:      # 窗口已销毁
            win = None
        if win is None:
            win = ChatHistoryWindow(self, self._history_skus(), sku,
                                    labels=self._pet_labels())
            self._history_win = win
        elif sku:
            win.show_sku(sku)
        win.show()
        win.raise_()
        win.activateWindow()

    def _memory_skus(self) -> list[str]:
        """已知桌宠键：桌宠空间里的（``sku--stem``）+ 本地已有记忆的。"""
        try:
            from .memory_store import list_skus, pet_key
        except ImportError:
            from memory_store import list_skus, pet_key
        names = {pet_key(d.name, it.get("stem"))
                 for d, it, _png in self._scan_saved_pets()}
        names.update(list_skus())
        return sorted(names)

    def _open_memory(self, sku: str = ""):
        """打开「长期记忆」窗口；可指定先看哪个桌宠。"""
        try:
            from .memory_ui import MemoryWindow
        except ImportError:
            from memory_ui import MemoryWindow
        win = getattr(self, "_memory_win", None)
        try:
            if win is not None:
                win.isVisible()
        except RuntimeError:      # 窗口已销毁
            win = None
        if win is None:
            win = MemoryWindow(self, self._memory_skus(), sku,
                               labels=self._pet_labels())
            self._memory_win = win
        elif sku:
            win.show_sku(sku)
        win.show()
        win.raise_()
        win.activateWindow()

    def open_pet_space(self):
        """打开独立的「桌宠空间」窗口（缩略图更大，点图直接召唤）。"""
        win = getattr(self, "_space_win", None)
        try:
            if win is not None:
                win.isVisible()
        except RuntimeError:      # 窗口已销毁
            win = None
        if win is None:
            win = PetSpaceWindow(self)
            self._space_win = win
        self._space_locked = True
        self._sync_pet_visibility()
        win.reload()
        win.show()
        win.raise_()
        win.activateWindow()

    def open_purge_pets(self):
        """红色垃圾桶：勾选并永久删除桌宠（素材 / 人设 / 记忆一并清除）。"""
        pets = self._scan_saved_pets()
        if not pets:
            QMessageBox.information(self, "永久删除桌宠", "还没有保存的桌宠。")
            return
        PetPurgeDialog(self, pets).exec()
        self._refresh_space()

    def _pet_visible(self, win) -> bool:
        try:
            return bool(win.isVisible())
        except RuntimeError:          # 窗口已销毁
            return False

    def _sync_pet_visibility(self):
        """设置窗口 / 模态对话框打开时藏起桌宠，关闭后只恢复原本可见的。"""
        if self._closing:
            return
        want_hidden = (self._ui_lock_depth > 0 or self._space_locked
                       or bool(self._tool_dialogs))
        if want_hidden and not self._pets_locked:
            self._pets_locked = True
            self._pets_visible_before = [
                w for w in self._pets if self._pet_visible(w)]
        for win in list(self._pets):
            try:
                if want_hidden:
                    win.hide()
                elif win in self._pets_visible_before:
                    win.show()
            except RuntimeError:
                continue
        if not want_hidden:
            self._pets_locked = False
            self._pets_visible_before = []
            # 全部隐藏时 PetPack 的定时器会停；恢复可见后重新拉起来，
            # 否则桌宠会「不会动」，表情差分也不再切换。
            packs = {}
            for win in self._pets:
                pack = getattr(win, "pack", None)
                if pack is not None:
                    packs[id(pack)] = pack
            for pack in packs.values():
                try:
                    pack.start()
                except RuntimeError:
                    continue

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype == QEvent.Type.WindowBlocked:
            self._ui_lock_depth += 1
            self._sync_pet_visibility()
        elif etype == QEvent.Type.WindowUnblocked:
            self._ui_lock_depth = max(0, self._ui_lock_depth - 1)
            self._sync_pet_visibility()
        elif etype in (QEvent.Type.Close, QEvent.Type.Hide) \
                and obj is getattr(self, "_space_win", None) \
                and self._space_locked:
            self._space_locked = False
            self._sync_pet_visibility()
        elif etype == QEvent.Type.MouseButtonPress:
            # 点表格以外（或表内空白）就取消飘动区域的选中，不用点「删除选中」才发现
            self._clear_sway_selection_on_press(obj, event)
        return super().eventFilter(obj, event)

    def _clear_sway_selection_on_press(self, obj, event):
        """鼠标按下时：点在飘动区域表格之外，或表内空白处，就清掉行选中。"""
        tb = getattr(self, "tb_sway", None)
        if tb is None or not isinstance(obj, QWidget):
            return
        try:
            if not tb.selectionModel() or not tb.selectionModel().hasSelection():
                return
            # 下拉弹窗 / 对话框属于别的窗口，不算「点了其他地方」
            if obj.window() is not self.window():
                return
            # 表格所在的整块面板（含删除 / 清空按钮、表头、滚动条）都算「还在操作」
            panel = getattr(self, "_sway_panel", tb)
            if panel is tb or panel.isAncestorOf(obj):
                if obj is tb.viewport():
                    pos = event.position().toPoint()
                    if tb.indexAt(pos).row() < 0:
                        tb.clearSelection()
                return
            tb.clearSelection()
        except RuntimeError:       # 窗口关闭中控件已销毁
            return

    def _refresh_space(self, *_):
        """生成 / 删除后刷新已打开的桌宠空间窗口。"""
        win = getattr(self, "_space_win", None)
        try:
            if win is not None and win.isVisible():
                win.reload()
        except RuntimeError:
            self._space_win = None

    def _summon_pet(self, out_dir: Path, item: dict):
        """点缩略图：把已经生成好的桌宠直接放回桌面。"""
        try:
            win = self._launch_pet(out_dir, item)
        except Exception as exc:
            self._log(f"[错误] 召唤桌宠失败：{exc}")
            return
        if self._pets_locked:
            # 桌宠空间开着时全局锁会藏桌宠；但点图是显式召唤，
            # 这一只必须立刻露在空间窗口之上，不然看起来像没召唤成功。
            try:
                win.show()
                win.raise_()
            except RuntimeError:      # 窗口已销毁
                pass
        name = item.get("label") or item.get("stem")
        self._log(f"[桌宠空间] 已召唤 {name} 到桌面")

    def _rename_pet(self, out_dir: Path, item: dict, label: str) -> bool:
        """改显示名：只往 manifest 的 label 字段写，不动文件名。

        素材名（stem）还被 eyes_mask / hair mask 等引用着，改文件名会牵一
        发而动全身；所以这里只做一层「显示名」，没改过时照旧显示 stem。
        """
        stem = str(item.get("stem") or "")
        mp = out_dir / "manifest.json"
        if not stem or not mp.exists():
            return False
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self._log(f"[错误] 读取 manifest 失败：{exc}")
            return False
        hit = None
        for it in data.get("items") or []:
            if it.get("stem") == stem:
                hit = it
                break
        if hit is None:
            self._log(f"[错误] manifest 里找不到 {stem}")
            return False
        if label and label != stem:
            hit["label"] = label
        else:
            hit.pop("label", None)      # 改回原名就删掉字段，保持 manifest 干净
        try:
            mp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                          encoding="utf-8")
        except OSError as exc:
            self._log(f"[错误] 写入 manifest 失败：{exc}")
            return False
        item["label"] = hit.get("label")     # 同步内存里的那一份，卡片立即用新名
        self._log(f"[桌宠空间] {stem} 名字改为 {label}")
        return True

    # ---------- 修改已有桌宠 ----------
    @staticmethod
    def _rebuild_edit_source(out_dir: Path, sku: str, stem: str,
                             item: dict) -> Path | None:
        """导入的桌宠只有成品：用成品 PNG + manifest 反推一份可编辑的源。

        成品和 manifest 的坐标是同一套像素坐标，所以裁切框取整张图；眼睛、
        发缕、衣物的标注原样搬过来。源文件写到用户数据目录（程序目录可能
        只读），之后的保存流程和正常抠图完全一致，会覆盖同一份成品。
        """
        source_dir = DEFAULT_OUT.parent / "edit_source" / sku
        src = source_dir / f"{stem}.png"
        msk = source_dir / f"{stem}_mask.png"
        if src.exists() and msk.exists():
            return source_dir
        try:
            rgba = np.array(Image.open(out_dir / f"{stem}.png").convert("RGBA"))
        except (OSError, ValueError):
            return None
        alpha = rgba[..., 3].astype(np.float32) / 255.0
        mask = alpha > (127.0 / 255.0)
        if not mask.any():
            return None
        # 成品是「前景 + 透明」，还原成「白底 + 掩膜」：重跑抠图时颜色不变
        rgb = (rgba[..., :3].astype(np.float32) * alpha[..., None]
               + 255.0 * (1.0 - alpha[..., None]))
        rgb = np.clip(rgb, 0, 255).astype(np.uint8)
        h, w = mask.shape
        eyes = item.get("eyes") if isinstance(item.get("eyes"), list) else []
        try:
            source_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(src), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            cv2.imwrite(str(msk), mask.astype(np.uint8) * 255)

            # 眼眶 mask：成品目录里有就直接搬；没有就按 manifest 的椭圆补
            eye_files = sorted(out_dir.glob(f"{stem}_eyes*.png"))
            if eye_files:
                for p in eye_files:
                    shutil.copy2(p, source_dir / p.name)
            elif eyes:
                sockets = []
                for e in eyes:
                    try:
                        cx, cy = float(e["cx"]), float(e["cy"])
                        rx, ry = max(2.0, float(e["rx"])), max(2.0, float(e["ry"]))
                    except (KeyError, TypeError, ValueError):
                        continue
                    m = np.zeros((h, w), np.uint8)
                    cv2.ellipse(m, (int(round(cx)), int(round(cy))),
                                (max(1, int(round(rx))), max(1, int(round(ry)))),
                                0, 0, 360, 255, -1)
                    sockets.append(m > 127)
                if sockets:
                    save_eye_masks(source_dir, stem, sockets)
            if eyes:
                boxes = []
                for e in eyes:
                    try:
                        cx, cy = float(e["cx"]), float(e["cy"])
                        rx, ry = max(2.0, float(e["rx"])), max(2.0, float(e["ry"]))
                    except (KeyError, TypeError, ValueError):
                        continue
                    boxes.append({"x1": int(round(cx - rx)),
                                  "y1": int(round(cy - ry)),
                                  "x2": int(round(cx + rx)) + 1,
                                  "y2": int(round(cy + ry)) + 1})
                if boxes:
                    levels = [("auto" if str(v) == "自动" else str(v))
                              for v in (item.get("eye_level") or [])]
                    (source_dir / f"{stem}_eyes.json").write_text(json.dumps({
                        "stem": stem, "image_size": [w, h],
                        "eyes": boxes, "eye_level": levels,
                    }, ensure_ascii=False, indent=2), encoding="utf-8")

            # 发缕 / 衣物：mask 就在成品目录，复制过来并重建 sidecar
            for kind in ("hair", "cloth"):
                wisps = []
                for it in item.get(kind) or []:
                    if not isinstance(it, dict):
                        continue
                    name = str(it.get("mask") or "")
                    mp = out_dir / name
                    if not name or not mp.exists():
                        continue
                    m = cv2.imread(str(mp), cv2.IMREAD_GRAYSCALE)
                    if m is None or m.shape[:2] != (h, w):
                        continue
                    try:
                        pivot = [float(it["pivot"][0]), float(it["pivot"][1])]
                        tip = [float(it["tip"][0]), float(it["tip"][1])]
                    except (KeyError, IndexError, TypeError, ValueError):
                        continue
                    shutil.copy2(mp, source_dir / mp.name)
                    entry = {"mask": mp.name, "pivot": pivot, "tip": tip}
                    for key in ("amp", "dir", "bias"):
                        if it.get(key) is not None:
                            entry[key] = it[key]
                    wisps.append(entry)
                if wisps:
                    (source_dir / f"{stem}_{kind}.json").write_text(json.dumps({
                        "stem": stem, "image_size": [w, h], "wisps": wisps,
                    }, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            return None
        return source_dir

    def _edit_pet(self, out_dir: Path, item: dict) -> bool:
        """桌宠空间「修改」：把已生成桌宠的源图 + 全部标注还原到中间画布。

        之后点竖条「保存素材」走的就是同一条生成流程，sku / stem 都不变，
        所以 PNG / WebP / manifest / 眨眼时间轴会被原地覆盖。
        """
        stem = str(item.get("stem") or "")
        if not stem:
            self._log("[错误] 这只桌宠缺少 stem，无法修改")
            return False
        sku = out_dir.name
        source_dir = DEFAULT_CANON / sku
        src = source_dir / f"{stem}.png"
        msk = source_dir / f"{stem}_mask.png"
        if not src.exists() or not msk.exists():
            # 分享导入的包只带成品；从成品反推一份源，之后照常编辑 / 覆盖
            source_dir = self._rebuild_edit_source(out_dir, sku, stem, item)
            if source_dir is None:
                self._log(f"[错误] 找不到 {sku}/{stem} 的源图或掩膜，无法修改")
                self._log("        成品 PNG 也读不到，素材可能已损坏，请重新导入")
                return False
            src = source_dir / f"{stem}.png"
            msk = source_dir / f"{stem}_mask.png"
            self._log(f"[修改] {sku}/{stem} 是导入的成品，已反推可编辑源；保存会覆盖原素材")
        img = np.array(Image.open(src).convert("RGB"))
        m = cv2.imread(str(msk), cv2.IMREAD_GRAYSCALE)
        if m is None or m.shape[:2] != img.shape[:2]:
            self._log(f"[错误] 掩膜 {msk.name} 尺寸与源图不一致，无法修改")
            return False

        mask = m > 127
        h, w = mask.shape
        rgb = np.ascontiguousarray(img)
        sockets, _hl = load_eye_masks(
            sorted(source_dir.glob(f"{stem}_eyes*.png")), mask.shape)
        levels = self._edit_levels(source_dir, stem, item, len(sockets))
        self._cut = {
            "path": str(src), "sku": sku, "stem": stem,
            "source_dir": source_dir, "out_dir": out_dir,
            "rgb": rgb,
            "rgba": np.dstack([rgb, np.where(mask, 255, 0).astype(np.uint8)]),
            "has_alpha": False,
            "box": (0, 0, w, h), "mask": mask, "pts": [], "cache": {},
            "sockets": sockets, "levels": levels,
            "hair": self._edit_wisps(source_dir, stem, "hair", mask.shape),
            "cloth": self._edit_wisps(source_dir, stem, "cloth", mask.shape),
            "src_png": src, "src_mask": msk,
        }
        self._out_dir = out_dir
        self._image_path = str(src)
        self.ed_sku.setText(sku)
        self.ed_name.setText(stem)
        self._hl_mask = None
        self._pet_key = None        # 换个来源，别拿上一只的渲染缓存
        self._apply_edit_anim(item.get("anim") or {})
        self._restore_edit_blink(source_dir, stem, item)
        self._sync_sway_table()
        self._show_cutout()
        self._show_pet(animate=True)
        self._set_busy(False)
        self.btn_build.setToolTip("保存修改：覆盖这只桌宠原来的 PNG / WebP / manifest")
        self._step("修改中 · 改完点保存",
                   f"已载入「{item.get('label') or stem}」：眼睛 / 摆动 / 动作参数 / "
                   "眨眼时间轴都能接着改；改完点竖条「保存素材」，覆盖同一份素材")
        self._log(f"[修改] 载入 {sku}/{stem}：保存会覆盖原素材")
        self.raise_()
        self.activateWindow()
        return True

    @staticmethod
    def _edit_wisps(source_dir: Path, stem: str, kind: str, shape) -> list[dict]:
        """读 <stem>_hair/cloth.json + 对应 mask，还原成画布用的整图坐标。"""
        p = source_dir / f"{stem}_{kind}.json"
        out: list[dict] = []
        if not p.exists():
            return out
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return out
        for it in data.get("wisps") or []:
            try:
                mp = source_dir / str(it.get("mask") or "")
                m = cv2.imread(str(mp), cv2.IMREAD_GRAYSCALE)
                if m is None or m.shape[:2] != tuple(shape[:2]):
                    continue
                mm = m > 127
                if not mm.any():
                    continue
                pivot = (float(it["pivot"][0]), float(it["pivot"][1]))
                tip = (float(it["tip"][0]), float(it["tip"][1]))
                try:
                    amp = min(3.0, max(0.0, float(it.get("amp", 1.0))))
                except (TypeError, ValueError):
                    amp = 1.0
                d = it.get("dir")
                try:
                    d = None if d is None else float(d) % 360.0
                except (TypeError, ValueError):
                    d = None
                try:
                    bias = min(45.0, max(-45.0, float(it.get("bias", 0.0))))
                except (TypeError, ValueError):
                    bias = 0.0
            except (KeyError, TypeError, ValueError, IndexError, OSError):
                continue
            out.append({"mask": mm, "pivot": pivot, "tip": tip,
                        "amp": amp, "dir": d, "bias": bias})
        return out

    @staticmethod
    def _edit_levels(source_dir: Path, stem: str, item: dict, n: int) -> list[str]:
        """逐只眼的处理档位：优先用 manifest，其次 <stem>_eyes.json，缺的补 auto。"""
        levels = [str(v) for v in (item.get("eye_level") or [])]
        if not levels:
            p = source_dir / f"{stem}_eyes.json"
            try:
                levels = [str(v) for v in
                          (json.loads(p.read_text(encoding="utf-8")).get("eye_level") or [])]
            except (OSError, json.JSONDecodeError):
                levels = []
        return (levels + ["auto"] * n)[:n]

    def _apply_edit_anim(self, anim: dict):
        """还原动作参数的拖动条（setValue 不发信号，画布不会抖一下）。"""
        for name, key, default in (
                ("sp_hair_speed", "hair_speed", 1.0),
                ("sp_hair_amp", "hair_amp", 1.0),
                ("sp_hair_stiff", "hair_stiff", 1.0),
                ("sp_hair_damp", "hair_damp", 1.0),
                ("sp_sway_deg", "sway_deg", 2.4),
                ("sp_sway_speed", "sway_speed", 1.0),
                ("sp_bounce", "bounce", 0.45),
                ("sp_fall", "fall", 1.0)):
            w = getattr(self, name, None)
            if w is None:
                continue
            try:
                w.setValue(float(anim.get(key, default)))
            except (TypeError, ValueError):
                pass
        # 平台宽度在界面上是 10%~2000%，manifest 里存 0.1~20.0
        sp = getattr(self, "sp_plat", None)
        if sp is not None:
            try:
                sp.setValue(float(anim.get("plat", 0.6)) * 100.0)
            except (TypeError, ValueError):
                pass

    def _restore_edit_blink(self, source_dir: Path, stem: str, item: dict):
        """还原眨眼时间轴：勾选状态、循环周期，以及逐只眼的时刻 / 时长。"""
        plan = item.get("blink")
        if not isinstance(plan, dict):
            p = source_dir / f"{stem}_blink.json"
            try:
                plan = (json.loads(p.read_text(encoding="utf-8"))
                        .get("blink") or {})
            except (OSError, json.JSONDecodeError):
                plan = {}
        cycle = 8.0
        try:
            cycle = max(1.0, float(plan.get("cycle", 8.0)))
        except (TypeError, ValueError):
            pass
        for w, key, default in ((self.ck_blink, "blink", True),
                                (self.ck_gaze, "gaze", True),
                                (self.ck_blink_plan, "enabled", True)):
            w.blockSignals(True)
            w.setChecked(bool(plan.get(key, default)))
            w.blockSignals(False)
        self.sp_blink_cycle.blockSignals(True)
        self.sp_blink_cycle.setValue(cycle)
        self.sp_blink_cycle.blockSignals(False)

        self._sync_blink_level_texts()
        # 一只眼一行：按「档位-眼号」把存下来的时刻 / 时长写回对应行
        times: dict[int, tuple[float, float, bool]] = {}
        for it in plan.get("items") or []:
            try:
                t = max(0.0, min(cycle - 0.01, float(it.get("t", 2.0))))
                hold = min(3.0, max(0.03, float(it.get("hold", 0.2))))
            except (TypeError, ValueError):
                continue
            eyes = []
            for tok in it.get("levels") or []:
                mt = re.search(r"(\d+)\s*$", str(tok))
                if mt:
                    eyes.append(int(mt.group(1)))
            if not eyes:
                try:
                    eyes = [int(it.get("group", 1))]
                except (TypeError, ValueError):
                    eyes = []
            for eye in eyes:
                times[eye] = (t, hold, bool(it.get("half")))
        if not times:
            return
        self.tb_blink.blockSignals(True)
        for r in range(self.tb_blink.rowCount()):
            it0 = self.tb_blink.item(r, 0)
            if it0 is None:
                continue
            hit = times.get(int(it0.data(Qt.ItemDataRole.UserRole)))
            if hit is None:
                continue
            for col, val in ((2, hit[0]), (3, hit[1])):
                cell = self.tb_blink.item(r, col)
                if cell is None:
                    continue
                cell.setText(f"{val:.2f}")
                cell.setData(Qt.ItemDataRole.UserRole, float(val))
            cell = self.tb_blink.item(r, 4)
            if cell is not None:
                cell.setCheckState(Qt.CheckState.Checked if hit[2]
                                   else Qt.CheckState.Unchecked)
                cell.setData(Qt.ItemDataRole.UserRole, bool(hit[2]))
        self.tb_blink.blockSignals(False)

    def _delete_pet(self, out_dir: Path, item: dict, parent=None):
        name = str(item.get("label") or item.get("stem") or "")
        ok = QMessageBox.question(
            parent or self, "删除桌宠",
            f"确定删除「{name}」吗？\n会先移入回收箱，之后可以恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok != QMessageBox.StandardButton.Yes:
            return
        if self._trash_pets([(out_dir, item)]):
            self._log(f"[桌宠空间] {name} 已移入回收箱")

    # ---------- 回收箱（软删除） ----------
    def _trash_root(self) -> Path:
        return DEFAULT_OUT / ".trash"

    def _trash_pets(self, pairs) -> int:
        """把若干只桌宠移入回收箱（单删 / 批量删除共用）。"""
        moved = 0
        for out_dir, item in pairs:
            name = str(item.get("stem") or "")
            try:
                self._close_pet(out_dir / f"{name}.png")
                self._move_to_trash(out_dir, item)
                moved += 1
            except Exception as exc:
                self._log(f"[错误] {name} 移入回收箱失败：{exc}")
        self._refresh_space()
        return moved

    def _purge_pets(self, pairs) -> int:
        """永久删除若干只桌宠：素材文件 + manifest 条目 + 该形象的用户数据。"""
        done = 0
        for out_dir, item in pairs:
            name = str(item.get("stem") or "")
            if not name:
                continue
            try:
                self._close_pet(out_dir / f"{name}.png")
                srcs = [out_dir / f"{name}.png", out_dir / f"{name}.webp",
                        out_dir / f"{name}_preview.png"]
                srcs += list(out_dir.glob(f"{name}_eyes*.png"))
                for p in srcs:
                    try:
                        p.unlink()
                    except FileNotFoundError:
                        pass
                self._remove_manifest_item(out_dir, name)
                self._purge_pet_data(out_dir.name, name)
                done += 1
            except OSError as exc:
                self._log(f"[错误] {name} 永久删除失败：{exc}")
        self._refresh_space()
        return done

    def _purge_pet_data(self, sku: str, stem: str):
        """连同人设 / 故事 / 关系 / 聊天记录 / 每只记忆一起删；删不掉就略过。"""
        try:
            from .chat_history_store import history_path
            from .memory_store import memory_path, pet_key
            from .memory_writer import clear_episodes
            from .persona_card import persona_path
            from .persona_lore import lore_path
            from .relation_store import relation_path
        except ImportError:
            from chat_history_store import history_path
            from memory_store import memory_path, pet_key
            from memory_writer import clear_episodes
            from persona_card import persona_path
            from persona_lore import lore_path
            from relation_store import relation_path
        key = pet_key(sku, stem)
        for p in (persona_path(sku, None, stem), lore_path(sku, stem),
                  relation_path(sku, stem), history_path(key),
                  memory_path(key)):
            if not p:
                continue
            try:
                Path(p).unlink()
            except OSError:
                pass
        try:
            clear_episodes(sku, stem)
        except Exception:              # noqa: BLE001 —— 清不掉不影响主流程
            pass

    def _move_to_trash(self, out_dir: Path, item: dict):
        """把素材文件挪进 assets/.trash/，并写一份能还原的 meta.json。"""
        name = str(item.get("stem") or "")
        stamp = (time.strftime("%Y%m%d-%H%M%S")
                 + f"-{time.time_ns() % 1000000:06d}")
        tdir = self._trash_root() / f"{out_dir.name}__{name}__{stamp}"
        tdir.mkdir(parents=True, exist_ok=True)
        files = []
        srcs = [out_dir / f"{name}.png", out_dir / f"{name}.webp",
                out_dir / f"{name}_preview.png"]
        srcs += list(out_dir.glob(f"{name}_eyes*.png"))
        for p in srcs:
            if p.exists():
                shutil.move(str(p), str(tdir / p.name))
                files.append(p.name)
        if not files:
            shutil.rmtree(tdir, ignore_errors=True)
            raise RuntimeError("找不到这只桌宠的素材文件")
        meta = {"sku": out_dir.name, "stem": name, "item": item,
                "files": files, "deleted_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        (tdir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self._remove_manifest_item(out_dir, name)

    def _remove_manifest_item(self, out_dir: Path, name: str):
        mp = out_dir / "manifest.json"
        if not mp.exists():
            return
        data = json.loads(mp.read_text(encoding="utf-8"))
        data["items"] = [it for it in data.get("items") or []
                         if it.get("stem") != name]
        mp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                      encoding="utf-8")

    def _scan_trash(self) -> list[tuple[Path, dict, Path | None]]:
        root = self._trash_root()
        out: list[tuple[Path, dict, Path | None]] = []
        if not root.exists():
            return out
        for d in root.iterdir():
            mp = d / "meta.json"
            if not d.is_dir() or not mp.exists():
                continue
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            png = d / f"{meta.get('stem')}.png"
            out.append((d, meta, png if png.exists() else None))
        out.sort(key=lambda t: t[1].get("deleted_at", ""), reverse=True)
        return out

    def _restore_trash(self, tdir: Path) -> str:
        """恢复一只：文件搬回原 sku 目录，并把 manifest 条目写回去。"""
        meta = json.loads((tdir / "meta.json").read_text(encoding="utf-8"))
        sku = str(meta.get("sku") or "")
        stem = str(meta.get("stem") or "")
        if not sku or not stem or not meta.get("item"):
            raise RuntimeError("回收箱记录不完整")
        out_dir = DEFAULT_OUT / sku
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in meta.get("files") or []:
            src = tdir / name
            if src.exists():
                shutil.move(str(src), str(out_dir / name))
        mp = out_dir / "manifest.json"
        data = (json.loads(mp.read_text(encoding="utf-8")) if mp.exists()
                else {"schema": "pet-asset/1", "sku": sku, "items": []})
        data["items"] = [it for it in data.get("items") or []
                         if it.get("stem") != stem] + [meta["item"]]
        mp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                      encoding="utf-8")
        shutil.rmtree(tdir, ignore_errors=True)
        return stem

    def _empty_trash(self):
        """清空回收箱：永久删除，无法恢复。"""
        shutil.rmtree(self._trash_root(), ignore_errors=True)

    def _close_pet(self, src: Path):
        """关掉桌面上正在显示、且素材是 src 的桌宠（替换/删除时用）。"""
        for old in list(self._pets):
            try:
                same = getattr(old.asset, "source", None) == src
            except RuntimeError:      # 底层窗口已销毁
                same = True
            if same:
                self._pets.remove(old)
                old.close()

    def _launch_pet(self, out_dir: Path, item: dict, height: int = 0) -> PetWindow:
        """从已生成的素材加载并显示一只桌宠（生成流程与桌宠空间共用）。"""
        src = out_dir / f"{item['stem']}.png"
        self._close_pet(src)
        asset = PetAsset.load(src,
                              eyes=item.get("eyes"),
                              hair=item.get("hair"),
                              cloth=item.get("cloth"),
                              blink=item.get("blink"),
                              eye_masks=[out_dir / n for n in
                                         (item.get("eyes_mask") or [])],
                              eye_level=item.get("eye_level"),
                              anim=item.get("anim"))
        a = item.get("anchor") or {}
        asset.anchor = (float(a.get("x", 0.5)), float(a.get("y", 0.99)))
        if self._pack is None:
            self._pack = PetPack()
        win = PetWindow(asset, height or item.get("display_height_px") or 0,
                        pack=self._pack)
        win.show()
        if self._pack.started:
            self._pack.place_new(win)     # 已有桌宠时贴空位落地，不挤动旧的
        self._pack.start()                # 第一只：铺开；其余只确保定时器在跑
        win.raise_()                      # 置顶，保证立刻看得到
        self._pets.append(win)
        if self._pets_locked:            # 设置窗口开着时先不露头
            self._pets_visible_before.append(win)
            win.hide()
        return win

    # ---------- 眼睛处理档位 ----------
    def _on_eye_level_changed(self, _index: int = 0):
        """把「当前档位」同步给画布：下一只闭合的眼眶按它打标。

        可以先画一只 L2、切到 L0 再画另一只，同一张图里混用两种处理方法。
        """
        lv = self.cb_eye_level.currentData() or "auto"
        self.canvas.eye_level = lv

    def _on_eye_switch(self, _state: int = 0):
        """「鼠标跟踪 / 眨眼」总开关：眨眼关掉时时间轴整块置灰。"""
        on = getattr(self, "ck_blink", None)
        blink_on = True if on is None else on.isChecked()
        for w in (getattr(self, "ck_blink_plan", None),
                  getattr(self, "tb_blink", None),
                  getattr(self, "btn_blink_del", None),
                  getattr(self, "btn_blink_clear", None)):
            if w is not None:
                w.setEnabled(blink_on)
        self._refresh_pet()   # 开关一变，中间的桌宠立刻跟着眨 / 不眨

    def _switch_opt_page(self, index: int):
        """切换「眼睛 / 摆动」面板，并把页签滚到顶部，方便直接看面板。

        点这两个页签时，中间桌宠暂停左右摇摆，眨眼 / 目光 / 飘动照常，方便看和标注。
        """
        self.opt_stack.setCurrentIndex(index)
        # 程序化切换时同步竖条按钮的选中态（autoExclusive 只在鼠标点击时自动处理）
        if hasattr(self, "btn_tab_eyes"):
            (self.btn_tab_eyes, self.btn_tab_sway)[index].setChecked(True)
        scroll = getattr(self, "_right_scroll", None)
        if scroll is not None:
            bar = scroll.verticalScrollBar()
            bar.setValue(max(0, self.opt_stack.y() - 6))
        if not self._running and self._cut:
            self._show_pet(animate=True)
        self._highlight_selection()

    # ---------- 选区高亮 ----------
    def _picked_masks(self) -> list:
        """当前面板里选中的眼睛 / 飘动区域 mask（没选返回空列表）。"""
        st = self._cut or {}
        idx = self.opt_stack.currentIndex()
        if idx == 0:
            sockets = st.get("sockets") or []
            out = []
            for r in {i.row() for i in self.tb_blink.selectedIndexes()}:
                it = self.tb_blink.item(r, 0)
                if it is None:
                    continue
                eye = int(it.data(Qt.ItemDataRole.UserRole) or 0)
                if 1 <= eye <= len(sockets):
                    out.append(sockets[eye - 1])
            return out
        out = []
        for r in {i.row() for i in self.tb_sway.selectedIndexes()}:
            it = self.tb_sway.item(r, 0)
            if it is None:
                continue
            kind, i = it.data(Qt.ItemDataRole.UserRole) or (None, None)
            items = st.get(kind) or []
            if 0 <= i < len(items):
                m = items[i].get("mask")
                if m is not None:
                    out.append(m)
        return out

    def _highlight_selection(self):
        """把表格里选中的眼睛 / 发缕在画布桌宠上高亮成流动绿光。

        表格里存的是整图坐标的 mask，画布上的桌宠是裁切后的图，
        这里要先按框裁掉再用，否则绿光会整体偏移、缩放对不上。
        """
        masks = self._picked_masks()
        box = (self._cut or {}).get("box")
        if masks and box:
            x0, y0, x1, y1 = box
            masks = [np.asarray(m, bool)[y0:y1, x0:x1] for m in masks]
            masks = [m for m in masks if m.any()]
        mask = None
        if len(masks) == 1:
            mask = np.asarray(masks[0], bool)
        elif masks:
            mask = np.zeros_like(masks[0], bool)
            for m in masks:
                mask |= np.asarray(m, bool)
        self._hl_mask = mask
        self.canvas.show_highlight(mask)

    # ---------- 飘动区域列表（头发 + 衣服共用） ----------
    # 方向下拉的取值：None = 沿发丝/衣摆法线（原来的行为），其余为屏幕角度
    _DIR_CHOICES = ((None, "默认"), (0.0, "→"), (22.5, "22.5°"),
                    (45.0, "↗"), (67.5, "67.5°"), (90.0, "↑"),
                    (112.5, "112.5°"), (135.0, "↖"), (157.5, "157.5°"),
                    (180.0, "←"), (202.5, "202.5°"), (225.0, "↙"),
                    (247.5, "247.5°"), (270.0, "↓"), (292.5, "292.5°"),
                    (315.0, "↘"), (337.5, "337.5°"))

    def _sync_sway_table(self):
        """头发与衣服合并到同一张表：类型 | 区域 | 摆动轴 | 幅度 | 偏置。

        行内记住 (kind, 下标)；方向、幅度与偏置都是逐区域参数，直接写回 wisp 字典。
        静止末端坐标改为行提示，不再单独占一列，避免挤掉横向空间。
        """
        st = self._cut or {}
        rows = []
        for kind, unit in (("hair", "缕"), ("cloth", "块")):
            for i, w in enumerate(st.get(kind) or []):
                rows.append((kind, i, unit, w))
        self.tb_sway.blockSignals(True)
        self.tb_sway.setRowCount(0)
        for r, (kind, i, unit, w) in enumerate(rows):
            self.tb_sway.insertRow(r)
            it = QTableWidgetItem("头发" if kind == "hair" else "衣服")
            it.setData(Qt.ItemDataRole.UserRole, (kind, i))
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            try:
                tip = w.get("tip") or (0, 0)
                it.setToolTip(f"静止末端（裁切图坐标）："
                              f"{float(tip[0]):.0f}, {float(tip[1]):.0f}")
            except (TypeError, ValueError, IndexError):
                pass
            self.tb_sway.setItem(r, 0, it)
            it1 = QTableWidgetItem(f"第 {i + 1} {unit}")
            it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tb_sway.setItem(r, 1, it1)
            self.tb_sway.setCellWidget(r, 2, self._dir_cell(kind, i, w, r))
            self.tb_sway.setCellWidget(
                r, 3, self._amp_cell(kind, i, w.get("amp"), r))
            self.tb_sway.setCellWidget(
                r, 4, self._bias_cell(kind, i, w.get("bias"), r))
        self.tb_sway.blockSignals(False)
        self._highlight_selection()

    def _dir_cell(self, kind: str, i: int, w: dict, row: int = -1):
        """摆动轴下拉；与丝长太近时行内亮出 ⊥，表示实际按垂直分量摆。"""
        cb = ClickComboBox()
        for val, txt in self._DIR_CHOICES:
            cb.addItem(txt, val)
        cur = w.get("dir")
        try:
            cur = None if cur is None else float(cur) % 360.0
        except (TypeError, ValueError):
            cur = None
        pick = 0
        for k, (val, _txt) in enumerate(self._DIR_CHOICES):
            if (val is None and cur is None) or (
                    val is not None and cur is not None and abs(val - cur) < 1e-6):
                pick = k
                break
        cb.setCurrentIndex(pick)

        def _pick_dir(_=0):
            self._touch_sway_row(row)
            self._set_sway_dir(kind, i, cb.currentData())

        cb.currentIndexChanged.connect(_pick_dir)
        cb.activated.connect(lambda _=0: self._touch_sway_row(row))
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(cb, 1)
        hint = QLabel("⊥")
        hint.setFixedWidth(12)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color:#c9854f;font-weight:700;")
        hint.setToolTip("所选摆动轴与发丝 / 衣摆接近平行，实际按垂直丝长的轴摆动；"
                        "保存的仍是你选的那个方向")
        hint.setVisible(self._axis_projected(w))
        lay.addWidget(hint, 0)
        return box

    @staticmethod
    def _axis_projected(w: dict) -> bool:
        """与 anim.sway_axis 同一判据：方向与丝长夹角 < 25° 时会被投影。"""
        try:
            d = w.get("dir")
            if d is None:
                return False
            px, py = w["pivot"]
            tx, ty = w["tip"]
            dx, dy = float(tx) - float(px), float(ty) - float(py)
            n = math.hypot(dx, dy)
            if n < 1e-6:
                return False
            return sway_axis(float(d), dx / n, dy / n)[1]
        except (KeyError, TypeError, ValueError):
            return False

    def _amp_cell(self, kind: str, i: int, amp, row: int = -1):
        """每行一个拖动条（0~3.0×）+ 数值；拖动只刷新预览，松手才落盘。"""
        try:
            amp = min(3.0, max(0.0, float(amp)))
        except (TypeError, ValueError):
            amp = 1.0
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(2, 0, 4, 0)
        lay.setSpacing(4)
        sl = ClickSlider(Qt.Orientation.Horizontal)
        sl.setRange(0, 300)
        sl.setValue(int(round(amp * 100)))
        sl.setToolTip("这块区域自己的摆动幅度：0 = 不动，1.0× = 标准，3.0× = 最飘")
        lb = QLabel(f"{amp:.1f}×")
        lb.setFixedWidth(34)
        lb.setStyleSheet("color:#5a6b7d;font-size:11px;")
        lay.addWidget(sl, 1)
        lay.addWidget(lb, 0)
        sl.sliderPressed.connect(lambda r=row: self._touch_sway_row(r))
        sl.valueChanged.connect(
            lambda v, k=kind, n=i, l=lb: self._set_sway_amp(k, n, v, l))
        sl.sliderReleased.connect(lambda k=kind: self._save_sway_meta(k))
        return box

    def _bias_cell(self, kind: str, i: int, bias, row: int = -1):
        """每行一个角度偏置拖动条（上下限与 SWAY_RANGES 同源）+ 数值。"""
        lo, hi = SWAY_RANGES["bias"]
        try:
            bias = min(hi, max(lo, float(bias)))
        except (TypeError, ValueError):
            bias = 0.0
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(2, 0, 4, 0)
        lay.setSpacing(4)
        sl = ClickSlider(Qt.Orientation.Horizontal)
        sl.setRange(int(round(lo * 10)), int(round(hi * 10)))
        sl.setValue(int(round(bias * 10)))
        sl.setToolTip("这块区域的常值角度偏置：−45°~+45°，0 = 只有往返摆动；"
                      "拖动只刷新预览，松手才落盘")
        lb = QLabel(f"{bias:+.1f}°")
        lb.setFixedWidth(44)
        lb.setStyleSheet("color:#5a6b7d;font-size:11px;")
        lay.addWidget(sl, 1)
        lay.addWidget(lb, 0)
        sl.sliderPressed.connect(lambda r=row: self._touch_sway_row(r))
        sl.valueChanged.connect(
            lambda v, k=kind, n=i, l=lb: self._set_sway_bias(k, n, v, l))
        sl.sliderReleased.connect(lambda k=kind: self._save_sway_meta(k))
        return box

    def _touch_sway_row(self, row: int):
        """点行内控件时同步选中整行（P1-9），不打断已有选中。"""
        if row < 0:
            return
        if row in {ix.row() for ix in self.tb_sway.selectedIndexes()}:
            return
        self.tb_sway.selectRow(row)

    def _set_sway_amp(self, kind: str, i: int, raw: int, label: QLabel):
        amp = round(max(0.0, min(3.0, raw / 100.0)), 2)
        label.setText(f"{amp:.1f}×")
        items = (self._cut or {}).get(kind) or []
        if not (0 <= i < len(items)):
            return
        items[i]["amp"] = amp
        self._queue_sway_preview()
        self._queue_sway_save(kind)

    def _set_sway_dir(self, kind: str, i: int, deg):
        items = (self._cut or {}).get(kind) or []
        if not (0 <= i < len(items)):
            return
        items[i]["dir"] = None if deg is None else float(deg)
        self._queue_sway_preview()
        self._queue_sway_save(kind)

    def _set_sway_bias(self, kind: str, i: int, raw: int, label: QLabel):
        lo, hi = SWAY_RANGES["bias"]
        bias = round(max(lo, min(hi, raw / 10.0)), 1)
        label.setText(f"{bias:+.1f}°")
        items = (self._cut or {}).get(kind) or []
        if not (0 <= i < len(items)):
            return
        items[i]["bias"] = bias
        self._queue_sway_preview()
        self._queue_sway_save(kind)

    def _queue_sway_preview(self):
        """拖动幅度时合并刷新：80ms 内只重建一次画布上的桌宠。"""
        if getattr(self, "_sway_preview_pending", False):
            return
        self._sway_preview_pending = True
        QTimer.singleShot(80, self._apply_sway_preview)

    def _sway_params(self, kind: str) -> list:
        """逐区域的 (amp, dir, bias)，过滤规则与 _pet_engine 构位移场时保持一致。"""
        st = self._cut or {}
        x0, y0, x1, y1 = st["box"]
        out = []
        for it in st.get(kind) or []:
            if not it["mask"][y0:y1, x0:x1].any():
                continue
            d = it.get("dir")
            try:
                b = float(it.get("bias", 0.0) or 0.0)
            except (TypeError, ValueError):
                b = 0.0
            out.append((float(it.get("amp", 1.0)),
                        None if d is None else float(d), b))
        return out

    def _apply_sway_preview(self):
        """只改幅度 / 方向 / 偏置时走轻量路径：就地改参数 + 立刻重画一帧。

        以前是清缓存重建整个渲染引擎（权重、距离场、眨眼贴片全部重算），
        拖动幅度条时每 80ms 重建一次，必然卡；现在权重全部复用。
        """
        self._sway_preview_pending = False
        if self._running or not self._cut:
            return
        eng = getattr(self, "_pet_engine_cache", None)
        if eng is not None and hasattr(eng, "set_sway_params"):
            eng.set_sway_params(self._sway_params("hair"),
                                self._sway_params("cloth"))
            self.canvas.refresh_pet()
            return
        # 还没建过引擎（例如刚打开面板）：退回完整重建
        self._pet_key = None
        self._show_pet(animate=True)

    def _queue_sway_save(self, kind: str):
        """幅度拖动时合并落盘：停手 600ms 后才写一次，不在拖动途中刷盘。"""
        pending = getattr(self, "_sway_save_pending", None)
        if pending is None:
            pending = self._sway_save_pending = set()
        pending.add(kind)
        if getattr(self, "_sway_save_timer", None) is None:
            self._sway_save_timer = QTimer(self)
            self._sway_save_timer.setSingleShot(True)
            self._sway_save_timer.timeout.connect(self._flush_sway_save)
        self._sway_save_timer.start(600)

    def _flush_sway_save(self):
        kinds = getattr(self, "_sway_save_pending", set())
        self._sway_save_pending = set()
        for kind in kinds:
            self._save_sway_meta(kind)

    def _save_sway_meta(self, kind: str):
        """只改幅度/方向/偏置时落盘：不重建表格、不刷日志，避免打断拖动。"""
        if not self._cut:
            return
        st = self._cut
        items = st.get(kind) or []
        x0, y0, x1, y1 = st["box"]
        try:
            launch.save_hair_polys(st["source_dir"], st["stem"],
                                   (x1 - x0, y1 - y0), items, (x0, y0),
                                   force=True, kind=kind, masks_dirty=False)
        except Exception as exc:      # noqa: BLE001  （落盘失败不该打断界面）
            self._log(f"[错误] 飘动幅度 / 方向保存失败：{exc}")

    def _remove_sway_rows(self):
        if not self._cut:
            return
        picked: dict[str, list[int]] = {}
        for r in {i.row() for i in self.tb_sway.selectedIndexes()}:
            it = self.tb_sway.item(r, 0)
            if it is None:
                continue
            kind, i = it.data(Qt.ItemDataRole.UserRole) or (None, None)
            if kind is not None:
                picked.setdefault(kind, []).append(i)
        if not picked:
            self._log("[提示] 先选中要删除的飘动区域")
            return
        for kind, idxs in picked.items():
            items = list(self._cut.get(kind) or [])
            for i in sorted(set(idxs), reverse=True):
                if 0 <= i < len(items):
                    items.pop(i)
            self._apply_sway(kind, items)

    def _clear_sway_rows(self):
        if not self._cut:
            return
        for kind in ("hair", "cloth"):
            if self._cut.get(kind):
                self._apply_sway(kind, [])

    def _apply_sway(self, kind: str, items: list):
        """删掉/清空某一类飘动区域后重新落盘，并刷新桌宠预览（已生成素材不受影响）。"""
        st = self._cut
        st[kind] = items
        name = "发缕" if kind == "hair" else "衣物"
        unit = "缕" if kind == "hair" else "块"
        x0, y0, x1, y1 = st["box"]
        try:
            launch.save_hair_polys(st["source_dir"], st["stem"],
                                   (x1 - x0, y1 - y0), items, (x0, y0),
                                   force=True, kind=kind)
        except Exception as exc:      # noqa: BLE001  （落盘失败不该打断界面）
            self._log(f"[错误] {name}标注保存失败：{exc}")
        self._log(f"    ✓ {name}已更新（{len(items)} {unit}）" if items
                  else f"    ✓ {name}已清空，重新生成的桌宠不再做"
                       f"{'头发' if kind == 'hair' else '衣摆'}飘动")
        self._sync_sway_table()
        if not self._running:
            self._show_pet(animate=True)

    # ---------- 眨眼时间轴 ----------
    def _add_blink_row(self, t: float, hold: float, eye: int | None = None,
                       level: str | None = None, text: str = "",
                       half: bool = False):
        """新增一行「一只眼」的时间轴；还没标眼眶时档位列显示「-」。"""
        self.tb_blink.blockSignals(True)
        r = self.tb_blink.rowCount()
        self.tb_blink.insertRow(r)

        if eye is None:
            used = [int(self.tb_blink.item(rr, 0).data(Qt.ItemDataRole.UserRole))
                    for rr in range(r)
                    if self.tb_blink.item(rr, 0) is not None]
            eye = (max(used) + 1) if used else 1
        it = QTableWidgetItem(str(int(eye)))
        it.setData(Qt.ItemDataRole.UserRole, int(eye))
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tb_blink.setItem(r, 0, it)

        if not text:
            if level is None:
                text = "-"      # 还没标注眼眶：留空占位
            else:
                base = EYE_LEVEL_SHORT.get(level, "自动")
                text = f"{base}-{int(eye)}"
        it = QTableWidgetItem(text)
        it.setData(Qt.ItemDataRole.UserRole, text)
        it.setToolTip("这一只眼的档位，写法「档位-眼号」，如 L1-1；"
                      "还没标眼眶时是 -")
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tb_blink.setItem(r, 1, it)

        for col, val in ((2, float(t)), (3, float(hold))):
            it = QTableWidgetItem(f"{val:.2f}")
            it.setData(Qt.ItemDataRole.UserRole, float(val))
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tb_blink.setItem(r, col, it)

        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable)
        it.setCheckState(Qt.CheckState.Checked if half else Qt.CheckState.Unchecked)
        it.setData(Qt.ItemDataRole.UserRole, bool(half))
        it.setToolTip("勾选后这只眼只闭一半；需要眼眶 mask")
        self.tb_blink.setItem(r, 4, it)
        self.tb_blink.blockSignals(False)

    def _remove_blink_objects(self):
        rows = sorted({i.row() for i in self.tb_blink.selectedIndexes()},
                      reverse=True)
        if not rows:
            self._log("[提示] 先选中要删除的眨眼对象")
            return
        self.tb_blink.blockSignals(True)
        for r in rows:
            self.tb_blink.removeRow(r)
        self.tb_blink.blockSignals(False)
        self._highlight_selection()

    def _clear_blink_objects(self):
        self.tb_blink.blockSignals(True)
        self.tb_blink.setRowCount(0)
        self.tb_blink.blockSignals(False)
        self._highlight_selection()

    @staticmethod
    def _parse_eye_levels(text: str):
        """解析「L1-1,L0-2」→ (规范化文本, [(眼号, 档位), …])；格式错误返回 None。

        还没标眼眶时单元格里是「-」，按空配置处理（生成时退回自动判定）。
        """
        raw_text = (text or "").strip()
        if raw_text in ("", "-", "—", "无"):
            return "-", []
        toks = []
        for raw in re.split(r"[，,、;；\s]+", raw_text):
            if not raw:
                continue
            m = re.fullmatch(r"(自动|auto|AUTO|l0|L0|l1|L1|l2|L2)-(\d{1,2})", raw)
            if not m:
                return None
            lv = m.group(1)
            lv = "auto" if lv.lower() == "auto" else lv.upper()
            eye = int(m.group(2))
            if eye < 1:
                return None
            toks.append((eye, lv))
        if not toks:
            return None
        toks.sort(key=lambda t: t[0])
        norm = ",".join(f"{EYE_LEVEL_SHORT.get(lv, lv)}-{eye}" for eye, lv in toks)
        return norm, toks

    def _on_blink_cell_changed(self, item):
        """单元格改完立刻校验：眼号 ≥ 1、档位格式、时刻在周期内、时长合理。"""
        col = item.column()
        prev = item.data(Qt.ItemDataRole.UserRole)
        if col == 1:
            parsed = self._parse_eye_levels(item.text())
            if parsed is None:
                self._log("[提示] 档位写法应为「档位-眼号」，如 L1-1，已还原")
                text = str(prev) if prev else "-"
            else:
                text = parsed[0]
                item.setData(Qt.ItemDataRole.UserRole, text)
            if item.text() != text:
                self.tb_blink.blockSignals(True)
                item.setText(text)
                self.tb_blink.blockSignals(False)
            return
        if col == 4:
            item.setData(Qt.ItemDataRole.UserRole,
                         item.checkState() == Qt.CheckState.Checked)
            self._refresh_pet()
            return
        try:
            val = float(item.text())
        except ValueError:
            val = prev
            self._log("[提示] 眨眼时间要填数字，已还原")
        if col == 0:
            val = max(1, int(round(float(val))))
            text = str(val)
        elif col == 2:
            val = max(0.0, min(float(self.sp_blink_cycle.value()) - 0.01, val))
            text = f"{val:.2f}"
        elif col == 3:
            val = min(3.0, max(0.03, val))
            text = f"{val:.2f}"
        else:
            return
        item.setData(Qt.ItemDataRole.UserRole,
                     val if col == 0 else float(val))
        if item.text() != text:
            self.tb_blink.blockSignals(True)
            item.setText(text)
            self.tb_blink.blockSignals(False)
        self._refresh_pet()   # 时刻 / 时长改完立刻在桌宠上重播

    def _blink_rows(self) -> list[dict]:
        """一行 = 一只眼：{eye, level, t, hold}（count 固定 1）。"""
        rows = []
        for r in range(self.tb_blink.rowCount()):
            items = [self.tb_blink.item(r, c) for c in (0, 1, 2, 3)]
            if any(it is None for it in items):
                continue
            half_item = self.tb_blink.item(r, 4)
            half = bool(half_item is not None
                        and half_item.checkState() == Qt.CheckState.Checked)
            eye = int(items[0].data(Qt.ItemDataRole.UserRole))
            parsed = self._parse_eye_levels(items[1].text())
            if parsed is None:
                parsed = ("-", [])
            toks = [{"eye": e, "level": lv} for e, lv in parsed[1]]
            lv = next((t["level"] for t in toks if t["eye"] == eye),
                       toks[0]["level"] if toks else "auto")
            rows.append({
                "eye": eye,
                "group": eye,
                "levels": [{"eye": eye, "level": lv}],
                "level": lv,
                "t": float(items[2].data(Qt.ItemDataRole.UserRole)),
                "hold": float(items[3].data(Qt.ItemDataRole.UserRole)),
                "half": half,
                "count": 1,
            })
        rows.sort(key=lambda it: (it["t"], it["eye"]))
        return rows

    def _blink_plan(self) -> dict:
        blink_on = self.ck_blink.isChecked()
        return {"enabled": blink_on and self.ck_blink_plan.isChecked(),
                "blink": blink_on,
                "gaze": self.ck_gaze.isChecked(),
                "cycle": float(self.sp_blink_cycle.value()),
                "items": self._blink_rows()}

    def _log(self, text: str):
        self.log.appendPlainText(text)
        self.log.moveCursor(QTextCursor.MoveOperation.End)

    def _step(self, title: str, hint: str = ""):
        self.step_label.setText(title)
        if hint:
            self.hint_label.setText(hint)
        bar = getattr(self, "_step_bar", None)
        if bar is not None:
            if "完成" in title:
                bar.set_step(3)
            elif any(k in title for k in ("已抠图", "眼睛", "标注", "生成")):
                bar.set_step(2)
            elif any(k in title for k in ("框", "补点", "选点", "预览", "抠图")):
                bar.set_step(1)
            elif any(k in title for k in ("读图", "准备", "选图")):
                bar.set_step(0)
        QApplication.processEvents()

    # ---------- 交互等待 ----------
    def _run_phase(self, mode: str, hint: str, box=None, points=None,
                   allow_skip=False, full_key=True, color="lime", band=24,
                   boxes=None, masks=None, levels=None, hair=None):
        loop = QEventLoop()
        result = {"v": None}

        def on_done(value):
            result["v"] = value
            if loop.isRunning():
                loop.quit()

        self.canvas.enter_mode(mode, box=box, points=points,
                               allow_skip=allow_skip, full_key=full_key,
                               color=color, on_done=on_done, band=band,
                               boxes=boxes, masks=masks, levels=levels,
                               hair=hair)
        self.hint_label.setText(hint)
        self._set_actions(mode)
        self.canvas.setFocus()
        loop.exec()
        self.act_bar.setVisible(False)
        self.canvas.set_idle()
        return result["v"]

    def _set_actions(self, mode: str):
        """把当前这一步能做的操作排成按钮（和键盘 u/r/s/回车 等价）。"""
        while self.act_lay.count():
            it = self.act_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                # 先摘掉父级立即从版面消失，避免旧按钮和新按钮叠着画
                w.setParent(None)
                w.deleteLater()
        specs = {
            "box": [("确认框选", "confirm", "primary"), ("整图", "full"),
                    ("重新框选", "reset"), ("取消", "escape")],
            "points": [("确认分割", "confirm", "primary"), ("撤销点", "undo"),
                       ("清空点", "reset"), ("跳过", "skip"),
                       ("取消", "escape")],
            "eyes": [("闭合眼眶", "confirm", "primary"), ("完成", "done"),
                     ("撤销", "undo"), ("重来", "reset"),
                     ("跳过", "skip"), ("取消", "escape")],
            "hair": [("闭合发缕", "confirm", "primary"), ("完成", "done"),
                     ("撤销", "undo"), ("重来", "reset"),
                     ("跳过", "skip"), ("取消", "escape")],
            "cloth": [("闭合衣物", "confirm", "primary"), ("完成", "done"),
                      ("撤销", "undo"), ("重来", "reset"),
                      ("跳过", "skip"), ("取消", "escape")],
        }.get(mode, [])
        for spec in specs:
            label, act = spec[0], spec[1]
            b = QPushButton(label)
            if len(spec) > 2 and spec[2]:
                b.setObjectName(spec[2])
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(
                lambda _checked=False, a=act: self.canvas.run_action(a))
            self.act_lay.addWidget(b)
        self.act_lay.addStretch(1)
        self.act_bar.setVisible(bool(specs))

    # ---------- 画布显示剪切结果 ----------
    def _show_cutout(self, show_mask: bool = False, show_board: bool = False):
        """左边显示框选出来的原图，右边白底预览抠图效果；已有标注直接描边。

        show_mask = 绿色半透明铺出「会被抠掉保留的范围」（剪切/补点阶段用）；
        show_board = 右侧白底预览；进入下一步（眼睛/头发）后收起，只留主窗口。
        """
        st = self._cut
        if not st:
            return
        # 标注 / 换图后画布回到静态裁切图：先把小桌子关掉，避免按钮与画布不一致
        self.btn_table.setChecked(False)
        self.canvas.set_table(False)
        x0, y0, x1, y1 = st["box"]
        crop = np.ascontiguousarray(st["rgb"][y0:y1, x0:x1])
        self.canvas.set_image(crop)
        # 绿色虚线 = 剪切范围，框选完之后一直保留，方便对照抠图效果
        self.canvas._draw_cut_frame()
        if show_mask:
            self.canvas._draw_mask_fill(st["mask"][y0:y1, x0:x1])
        for m in st.get("sockets") or []:
            self.canvas._draw_mask_contour(m[y0:y1, x0:x1], "#00e5ff",
                                           dashed=True)
        for w in st.get("hair") or []:
            self.canvas._draw_mask_contour(w["mask"][y0:y1, x0:x1], "#ff9800",
                                           dashed=True)
        for w in st.get("cloth") or []:
            self.canvas._draw_mask_contour(w["mask"][y0:y1, x0:x1], "#4fc3f7",
                                           dashed=True)
        if show_board:
            self.board.set_rgba(self._cut_rgba())
        self.pv_wrap.setVisible(show_board)

    def _show_pet(self, animate: bool = True):
        """抠完之后：画布按桌宠本来大小居中显示，摇摆 + 目光 + 眨眼 + 飘发/衣摆都直接生效。"""
        if not self._cut:
            return
        h = int(self.sp_height.value()) or 380
        rgba = self._cut_rgba()
        live = self._pet_engine(rgba)
        anim = self._anim_params()
        # 下落 / 回弹 / 平台宽度只影响画布重力，重建桌宠时先同步过去（缓存 key 不含它们）
        self.canvas.set_fall(anim["fall"])
        self.canvas.set_bounce(anim["bounce"])
        self.canvas.set_plat(anim["plat"])
        self.canvas.show_pet(rgba, h, animate=animate, live=live, frame_ms=50,
                             sway_deg=anim["sway_deg"],
                             sway_speed=anim["sway_speed"])
        # 画布被重置过（换图 / 重新标注）时，按竖条的勾选状态把小桌子找回来
        if self.btn_table.isChecked() and not self.canvas.table_on:
            self.canvas.set_table(True, anim["fall"])
        # 重绘会丢掉旧覆盖层：按「当前表格里真正选中的行」补高亮，
        # 没选中就什么都不画（别把上次的选区残留在桌宠脸上）
        self._highlight_selection()
        self.board.set_rgba(rgba)
        self.pv_wrap.setVisible(False)

    def _refresh_pet(self):
        """时间轴 / 眨眼 / 目光 / 头发改动后立刻刷新中间的桌宠，让改动当场生效。"""
        if not getattr(self, "_running", False) and getattr(self, "_cut", None):
            self._show_pet(animate=True)

    def _on_canvas_plat_changed(self, plat: float):
        """画布右下角拖了桌长：同步到「动作参数 → 平台宽度」，保存时用同一份值。"""
        sp = getattr(self, "sp_plat", None)
        if sp is None:
            return
        val = max(10.0, min(100.0, float(plat) * 100.0))
        if abs(sp.value() - val) < 0.5:
            return
        sp.blockSignals(True)
        sp.setValue(val)
        sp.blockSignals(False)

    def _toggle_table(self):
        """竖条「小桌子」：开启重力，桌宠从桌面上方落下并稳稳站住。"""
        on = self.btn_table.isChecked()
        anim = self._anim_params()
        self.canvas.set_fall(anim["fall"])
        self.canvas.set_bounce(anim["bounce"])
        self.canvas.set_plat(anim["plat"])
        if not self.canvas.set_table(on, anim["fall"]):
            self.btn_table.setChecked(False)
            self._log("[小桌子] 先在画布上显示一只桌宠，才能开启重力")
            return
        self._log("[小桌子] 重力开启：桌宠从桌面上方落下，下落 / 回弹系数在动作参数里" if on
                  else "[小桌子] 重力关闭：桌宠回到原位")

    def _apply_anim_params(self, *_):
        """动作参数改了：合并连续拖动，停手后 80ms 再重建一次桌宠。

        拖动条每挪一个像素都会发 valueChanged，逐次重建会把 UI 拖到卡顿、
        画布动画看着像冻住；所以只记一个延时任务，停下来才真正应用。
        """
        if getattr(self, "_running", False) or not getattr(self, "_cut", None):
            return
        t = getattr(self, "_anim_timer", None)
        if t is None:
            t = self._anim_timer = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._rebuild_anim)
        t.start(80)

    def _rebuild_anim(self, force: bool = False):
        """按当前动作参数重建画布上的桌宠，保留缩放与视角。"""
        if getattr(self, "_running", False) or not getattr(self, "_cut", None):
            return
        fw = QApplication.focusWidget()
        dlg = getattr(self, "settings_dlg", None)
        # 编辑数字时焦点落在 spin 内部的 QLineEdit 上，两种都算「正在手输」
        typing = (fw is not None and (isinstance(fw, QAbstractSpinBox)
                                      or isinstance(fw.parentWidget(),
                                                    QAbstractSpinBox)))
        if (not force and typing and dlg is not None and dlg.isVisible()):
            # 正在往数字框里手输：先不重建，等编辑结束（回车 / 失焦）再应用，
            # 否则几十上百毫秒的重建会把输入卡住，数字输不完
            self._anim_pending = True
            return
        self._anim_pending = False
        c = self.canvas
        zoom = c.transform()
        mid = c.mapToScene(c.viewport().rect().center())
        self._show_pet(animate=True)    # 摇摆与否由角度 / 速度自己决定，别沿用上一状态
        c.setTransform(zoom)
        c.centerOn(mid)
        c._zoom_notify()                # 桌子在世界里，_show_pet 已按同一尺寸重画

    def _on_anim_edit_done(self):
        """数字框编辑结束（回车或点到别处）：把刚才压下的重建补上。"""
        if getattr(self, "_anim_pending", False):
            self._anim_pending = False
            self._rebuild_anim(force=True)

    def _anim_params(self) -> dict:
        """设置里的「动作参数」：飘动速度/摆幅（头发/衣物共用）、回弹、身体摇摆。"""
        def val(name, default):
            w = getattr(self, name, None)
            try:
                return float(w.value())
            except (AttributeError, TypeError, ValueError):
                return default
        return {
            "hair_speed": val("sp_hair_speed", 1.0),
            "hair_amp": val("sp_hair_amp", 1.0),
            "hair_stiff": val("sp_hair_stiff", 1.0),
            "hair_damp": val("sp_hair_damp", 1.0),
            "sway_deg": val("sp_sway_deg", 2.4),
            "sway_speed": val("sp_sway_speed", 1.0),
            "bounce": val("sp_bounce", 0.45),
            "fall": val("sp_fall", 1.0),
            "plat": val("sp_plat", 60.0) / 100.0,   # 界面 10~2000%，存成 0.1~20.0
        }

    # ---------- AI 生成动作参数 / 表情 ----------
    def _ai_motion_target(self):
        """当前画布正在改的桌宠 (sku, stem, out_dir, item_index, item)。"""
        st = self._cut or {}
        out_dir = getattr(self, "_out_dir", None)
        stem = str(st.get("stem") or "")
        if not out_dir or not stem:
            return None
        man = Path(out_dir) / "manifest.json"
        if not man.is_file():
            return None
        try:
            data = read_manifest(man)
        except Exception:                        # noqa: BLE001
            return None
        for i, it in enumerate(data.get("items") or []):
            if isinstance(it, dict) and it.get("stem") == stem:
                return (str(data.get("sku") or Path(out_dir).name), stem,
                        Path(out_dir), i, it)
        return None

    def _run_motion(self, provider, request, config):
        """后台线程跑一次 AI 请求；UI 线程只等结果，不冻结。"""
        from PyQt6.QtCore import Qt as _Qt

        from ai_motion_contract import AIGenError

        loop = QEventLoop()
        box: dict = {"proposal": None, "error": None}

        def _ok(proposal):
            box["proposal"] = proposal
            if loop.isRunning():
                loop.quit()

        def _fail(msg):
            box["error"] = msg
            if loop.isRunning():
                loop.quit()

        worker = _AIMotionWorker(provider, request, config, self)
        worker.ready.connect(_ok, type=_Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(_fail, type=_Qt.ConnectionType.QueuedConnection)
        worker.start()
        loop.exec()
        worker.wait()
        if box["error"]:
            raise AIGenError(box["error"])
        return box["proposal"]

    def _open_ai_annotate(self):
        """W3：只读标注报告；不上传前不弹，不写 manifest。"""
        st = self._cut
        if not st:
            QMessageBox.information(self, "AI 标注报告",
                                    "请先完成切割，再生成标注报告。")
            return
        ans = QMessageBox.question(
            self, "AI 标注报告",
            "会把当前切割图发送给模型，生成只读坐标报告。\n"
            "不会写 manifest，也不会自动判定真眼。继续？")
        if ans != QMessageBox.StandardButton.Yes:
            return
        x0, y0, x1, y1 = [int(v) for v in st["box"]]
        crop = st["rgb"][y0:y1, x0:x1]
        m = st["mask"][y0:y1, x0:x1]
        white = np.full_like(crop, 255)
        white[m > 0] = crop[m > 0]
        ok, buf = cv2.imencode(".png", cv2.cvtColor(white, cv2.COLOR_RGB2BGR))
        if not ok:
            QMessageBox.warning(self, "AI 标注报告", "图片编码失败")
            return
        self.btn_ai_annotate.setEnabled(False)
        self._annotate_worker = _AnnotateWorker(buf.tobytes(), parent=self)

        def _done(report, receipts):
            self._show_annotate_report(report, white.shape[1], white.shape[0],
                                       receipts)

        def _fail(msg):
            QMessageBox.warning(self, "AI 标注报告", msg)

        self._annotate_worker.ready.connect(_done)
        self._annotate_worker.failed.connect(_fail)
        self._annotate_worker.finished.connect(
            lambda: self.btn_ai_annotate.setEnabled(True))
        self._annotate_worker.start()

    def _open_multi_agent(self):
        """多 Agent 扇出：只读报告 + 冲突，不写盘。"""
        try:
            from .multi_agent_ui import MultiAgentDialog
        except ImportError:
            from multi_agent_ui import MultiAgentDialog
        MultiAgentDialog(self).exec()

    def _open_multi_agent_discuss(self):
        """AUTH-04：运行时多轮互讨论；只读文本，不写盘。"""
        try:
            from .multi_agent_ui import MultiAgentDiscussDialog
        except ImportError:
            from multi_agent_ui import MultiAgentDiscussDialog
        MultiAgentDiscussDialog(self).exec()

    def _open_meeting_room(self):
        """办公桌开会：左边桌宠围桌，右边提问。"""
        try:
            from .meeting_room_ui import MeetingRoomDialog
        except ImportError:
            from meeting_room_ui import MeetingRoomDialog
        self._show_tool_dialog(MeetingRoomDialog(self))

    def _open_expert_meeting(self):
        try:
            from .meeting_room_ui import MeetingRoomDialog
        except ImportError:
            from meeting_room_ui import MeetingRoomDialog
        self._show_tool_dialog(MeetingRoomDialog(self, expert=True))

    def _open_entertainment_room(self):
        """娱乐讨论（语音）：1/2/3/6/12 席 5 个场景，默认开、与桌宠空间同步。"""
        try:
            from .entertainment_room_ui import EntertainmentRoomDialog
        except ImportError:
            from entertainment_room_ui import EntertainmentRoomDialog
        self._show_tool_dialog(EntertainmentRoomDialog(self))

    def _open_expr_frames(self):
        """表情中间帧：对当前画布素材生成过渡帧并写 manifest。"""
        target = self._ai_motion_target()
        if target is None:
            QMessageBox.information(
                self, "表情中间帧",
                "请先在画布上载入一只已保存的桌宠，再生成中间帧。")
            return
        try:
            from .expr_frames_ui import ExprFramesDialog
        except ImportError:
            from expr_frames_ui import ExprFramesDialog
        ExprFramesDialog(self, target).exec()

    def _show_annotate_report(self, report, width, height, receipts=None):
        from ai_annotate import format_report
        dlg = QDialog(self)
        dlg.setWindowTitle("AI 标注报告（只读）")
        dlg.resize(600, 500)
        v = QVBoxLayout(dlg)
        note = QLabel("只读报告：不写 manifest，不自动判真眼。\n"
                      "请用现有眼眶 / 嘴 / 发缕 / 摆动工具照坐标人工补标。")
        note.setWordWrap(True)
        v.addWidget(note)
        rows = _receipt_lines(receipts)
        if rows:
            route = QLabel("\n".join(rows))
            route.setWordWrap(True)
            route.setStyleSheet("color: #7b8798;")
            v.addWidget(route)
        te = QPlainTextEdit(format_report(report, width, height))
        te.setReadOnly(True)
        v.addWidget(te)
        row = QHBoxLayout()
        save = QPushButton("保存草案到 manifest")
        save.setEnabled(self._ai_motion_target() is not None)
        save.setToolTip("只写 annotation_draft；不展开 parts、不自动判真眼")
        save.clicked.connect(lambda: self._save_annotate_draft(report, dlg))
        row.addWidget(save)
        meeting = QPushButton("多角色开会评审")
        meeting.setToolTip(
            "默认关；在 ~/.config/desktop_pet/meeting.json 启用。"
            "全同意也只标候选，保存仍需人工确认")
        try:
            from meeting import load_meeting_config, meeting_ready
            meeting.setEnabled(meeting_ready(load_meeting_config()))
        except Exception:
            meeting.setEnabled(False)
        meeting.clicked.connect(lambda: self._start_meeting_review(
            report, dlg, te.toPlainText(), meeting))
        row.addWidget(meeting)
        row.addStretch(1)
        btn = QPushButton("关闭")
        btn.clicked.connect(dlg.accept)
        row.addWidget(btn)
        v.addLayout(row)
        dlg.exec()

    def _start_meeting_review(self, report, dlg, plan_text, btn):
        """v0.3.2：配置期多角色评审；默认关，只读候选，不自动写盘。"""
        try:
            from chat_contract import load_agent_config
            from meeting import load_meeting_config
            from meeting_worker import MeetingWorker
        except ImportError as exc:
            QMessageBox.warning(self, "开会评审", f"评审模块不可用：{exc}")
            return
        btn.setEnabled(False)
        btn.setText("评审中…")
        self._meeting_worker = MeetingWorker(
            load_agent_config(), plan_text, load_meeting_config(), parent=self)

        def _done(res):
            btn.setEnabled(True)
            btn.setText("多角色开会评审")
            self._show_meeting_result(res, report, dlg)

        def _fail(msg):
            btn.setEnabled(True)
            btn.setText("多角色开会评审")
            QMessageBox.warning(self, "开会评审", f"评审失败：{msg}")

        self._meeting_worker.done.connect(_done)
        self._meeting_worker.failed.connect(_fail)
        self._meeting_worker.start()

    @staticmethod
    def _token_line(trace) -> str:
        """只给数字与「估算」标注，不含 URL / key / 原图名。"""
        trace = trace if isinstance(trace, dict) else {}
        ttft = max(0, int(trace.get("ttft_ms") or 0))
        head = f"{ttft / 1000:.1f}s" if ttft else "—"
        first5 = max(0, int(trace.get("first5s") or 0))
        total = max(0, int(trace.get("total") or 0))
        return f"TTFT {head} · 5s≈{first5} · 总≈{total}（估算）"

    def _show_meeting_result(self, result, report, dlg):
        if not isinstance(result, dict):
            QMessageBox.warning(self, "开会评审", "评审没有返回结果。")
            return
        status = str(result.get("status") or "")
        reason = str(result.get("reason") or "")
        if status == "disabled":
            QMessageBox.information(
                self, "开会评审",
                "开会功能默认关闭。\n在 ~/.config/desktop_pet/meeting.json "
                "启用并配置至少两个角色后再试。")
            return
        lines = []
        ready = status == "ready_for_human_review"
        lines.append(("全部同意（待人工确认）" if ready
                      else "存在反对 / 未通过") + f" · {reason}")
        for op in result.get("opinions") or []:
            if not isinstance(op, dict):
                continue
            lines.append(
                f"[第 {op.get('round')} 轮] {op.get('role')}："
                f"{op.get('verdict')} — {op.get('reason')}")
        trace = result.get("trace")
        if isinstance(trace, dict):
            lines.append(self._token_line(trace))
            if getattr(self, "_pets", None):
                try:
                    self._pets[-1].show_token_stats(trace)
                except Exception:
                    pass
        text = "\n".join(lines)
        if not ready:
            QMessageBox.information(
                self, "开会评审",
                text + "\n\n不会自动保存；请人工处理后重跑。")
            return
        ans = QMessageBox.question(
            self, "开会评审",
            text + "\n\n保存草案到 manifest？\n"
            "只写 annotation_draft，仍不自动判真眼。")
        if ans == QMessageBox.StandardButton.Yes:
            self._save_annotate_draft(report, dlg)

    def _save_annotate_draft(self, report, dlg):
        """① 界面保存按钮：人工确认后只写可选草案字段。"""
        target = self._ai_motion_target()
        if target is None:
            QMessageBox.information(
                self, "保存草案",
                "先在桌宠空间点「修改」载入一只已生成的桌宠，再保存草案。")
            return
        sku, stem, out_dir, idx, item = target
        ans = QMessageBox.question(
            self, "保存草案",
            f"把只读报告写进 {sku} / {stem} 的 annotation_draft？\n"
            "只写草案字段，不改 parts / hair / cloth / sway，也不会自动判真眼。")
        if ans != QMessageBox.StandardButton.Yes:
            return

        from annotation_draft import save_draft
        import upgrade_core
        info = next((s for s in upgrade_core.scan_skus(out_dir.parent)
                     if s.name == out_dir.name), None)
        if info is None:
            info = upgrade_core.SkuInfo(
                name=out_dir.name, dir=out_dir,
                manifest_path=out_dir / upgrade_core.MANIFEST_NAME,
                manifest={}, schema_version=2, sku_field=out_dir.name)
        try:
            result = save_draft(info, idx, report)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "保存草案", f"写入失败：{exc}")
            return
        if not result.report.ok:
            QMessageBox.warning(
                self, "保存草案",
                "写入失败（已回滚）：\n" + result.report.text)
            return
        QMessageBox.information(
            self, "保存草案", "已写入：\n" + "\n".join(result.report.lines))
        dlg.accept()

    def _open_ai_motion(self):
        """动作参数页入口：调 ai_motion.json → 逐项勾选 → 同一 commit_changes 落盘。"""
        target = self._ai_motion_target()
        if target is None:
            QMessageBox.information(
                self, "AI 生成参数",
                "先在桌宠空间点「修改」载入一只已生成的桌宠，再生成动作参数。")
            return
        sku, stem, out_dir, idx, item = target

        from ai_motion_contract import AIGenError, load_config, validate_config
        try:
            cfg = load_config()
        except AIGenError as exc:
            QMessageBox.warning(self, "AI 生成参数", str(exc))
            return
        issues = validate_config(cfg)
        if issues:
            QMessageBox.information(
                self, "AI 生成参数",
                "AI 动作生成未配置：\n- " + "\n- ".join(issues) +
                "\n\n把 desktop_pet/ai_motion.json.example 复制为 ai_motion.json "
                "并填好 base_url / model；密钥只放环境变量，不写进文件。")
            return

        from ai_motion_adapter import (build_changeset, commit_selected,
                                       request_from_item)
        from ai_motion_provider import HttpMotionProvider

        request = request_from_item(sku, stem, item)
        try:
            proposal = self._run_motion(HttpMotionProvider(), request, cfg)
        except AIGenError as exc:
            QMessageBox.warning(self, "AI 生成参数", f"{exc}\n\n参数未改动。")
            return
        if proposal is None:
            QMessageBox.warning(self, "AI 生成参数",
                                "AI 没有返回可用结果，参数未改动。")
            return

        dlg = _AIMotionDialog(self, item, proposal)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        try:
            changeset = build_changeset(sku=sku, stem=stem, item_index=idx,
                                        item=item, proposal=proposal,
                                        selected=dlg.selected)
        except AIGenError as exc:
            QMessageBox.warning(self, "AI 生成参数", str(exc))
            return

        import upgrade_core
        info = next((s for s in upgrade_core.scan_skus(out_dir.parent)
                     if s.name == out_dir.name), None)
        if info is None:
            info = upgrade_core.SkuInfo(
                name=out_dir.name, dir=out_dir,
                manifest_path=out_dir / upgrade_core.MANIFEST_NAME,
                manifest={}, schema_version=2, sku_field=out_dir.name)
        result = commit_selected(info, changeset)
        if not result.report.ok:
            QMessageBox.warning(self, "AI 生成参数",
                                "写入失败（已回滚）：\n" + result.report.text)
            return
        self._apply_ai_motion_result(proposal, dlg.selected, result)
        QMessageBox.information(
            self, "AI 生成参数",
            "已写入：\n" + "\n".join(result.report.lines))

    def _apply_ai_motion_result(self, proposal, selected, result):
        """落盘成功后同步画布：滑块、逐区域摆动与渲染缓存。"""
        sel = set(selected or ())
        anim = {k: v for k, v in proposal.anim.items() if f"anim/{k}" in sel}
        if anim:
            self._apply_edit_anim({**self._anim_params(), **anim})
        for kind in ("hair", "cloth"):
            items = (self._cut or {}).get(kind) or []
            changed = False
            for i in range(len(items)):
                if f"sway/{kind}/{i}" not in sel:
                    continue
                adv = proposal.sway.get(kind) or []
                if i >= len(adv):
                    continue
                items[i]["amp"] = adv[i]["amp"]
                items[i]["dir"] = adv[i]["dir"]
                items[i]["bias"] = adv[i]["bias"]
                changed = True
            if changed:
                self._sync_sway_table()
                self._queue_sway_save(kind)
        self._pet_key = None
        self._rebuild_anim(force=True)
        self._log(f"[AI] 动作参数已写入 manifest 与 {len(result.written)} 个覆盖层："
                  + "、".join(sorted(sel)))

    def _pet_engine(self, rgba):
        """按当前眼眶、发缕与时间轴建一个可逐帧渲染的桌宠（结果缓存）。"""
        st = self._cut
        sockets = st.get("sockets") or []
        hair = st.get("hair") or []
        cloth = st.get("cloth") or []
        anim = self._anim_params()
        levels = list(st.get("levels") or [])
        if len(levels) < len(sockets):
            levels += ["auto"] * (len(sockets) - len(levels))
        if self.ck_blink.isChecked():
            blinks, cycle = blinks_from_plan(self._blink_plan())
        else:
            blinks, cycle = [], 8.0
        key = (st.get("stem"), st.get("path"), rgba.shape,
               tuple(int(np.count_nonzero(m)) for m in sockets), tuple(levels),
               tuple((it["mask"].shape, int(np.count_nonzero(it["mask"])))
                     for it in hair),
               tuple((it["mask"].shape, int(np.count_nonzero(it["mask"])))
                     for it in cloth),
               tuple((round(b.t, 2), round(b.hold, 2), b.group_no,
                      bool(b.half)) for b in blinks),
               round(float(cycle), 2), self.ck_gaze.isChecked(),
               # 下落 / 回弹 / 平台宽度只作用于画布重力，不影响逐帧渲染，别因为它重建引擎
               tuple(round(v, 2) for k, v in anim.items()
                     if k not in ("fall", "bounce", "plat")))
        if getattr(self, "_pet_key", None) == key:
            return self._pet_engine_cache
        x0, y0, x1, y1 = st["box"]
        su = [m[y0:y1, x0:x1] for m in sockets] or None
        wisps = []
        for it in hair:
            m = it["mask"][y0:y1, x0:x1]
            if not m.any():
                continue
            wisps.append(HairWisp(m.astype(bool),
                                  (it["pivot"][0] - x0, it["pivot"][1] - y0),
                                  (it["tip"][0] - x0, it["tip"][1] - y0),
                                  float(it.get("amp", 1.0)),
                                  None if it.get("dir") is None
                                  else float(it["dir"]),
                                  float(it.get("bias", 0.0))))
        cloth_wisps = []
        for it in cloth:
            m = it["mask"][y0:y1, x0:x1]
            if not m.any():
                continue
            cloth_wisps.append(HairWisp(
                m.astype(bool),
                (it["pivot"][0] - x0, it["pivot"][1] - y0),
                (it["tip"][0] - x0, it["tip"][1] - y0),
                float(it.get("amp", 1.0)),
                None if it.get("dir") is None else float(it["dir"]),
                float(it.get("bias", 0.0))))
        eng = PetPreview(rgba, self._eyes_crop(sockets), su, levels, wisps,
                         blinks, cycle, gaze_on=self.ck_gaze.isChecked(),
                         hair_speed=anim["hair_speed"], hair_amp=anim["hair_amp"],
                         hair_stiff=anim["hair_stiff"],
                         hair_damp=anim["hair_damp"],
                         cloth_wisps=cloth_wisps)
        self._pet_key = key
        self._pet_engine_cache = eng
        return eng

    def _save_source(self):
        """剪切结果落盘：白底裁切图 + 掩膜；手动与 AI 切割共用同一函数。"""
        st = self._cut
        st["src_png"], st["src_mask"] = launch.save_cut_source(
            st["rgb"], st["mask"], st["box"], st["source_dir"], st["stem"])
        print(f"    ✓ {st['src_png'].name}  {st['src_mask'].name}")

    # ---------- 任务调度 ----------
    def _run_task(self, fn):
        if self._running:
            return
        self._running = True
        self._set_busy(True)
        # 任务在 UI 线程里同步跑，先让长条画出来，不然忙完才看得到
        self.progress.repaint()
        QApplication.processEvents()
        try:
            with contextlib.redirect_stdout(LogWriter(self.log)):
                fn()
        except Cancelled:
            self._log("[取消] 已停止")
            self.step_label.setText("已取消")
        except Exception as exc:  # 界面里出错不要闪退
            self._log(f"[错误] {exc}")
            self._log(traceback.format_exc())
        finally:
            self._running = False
            self._set_busy(False)
            self.canvas.set_idle()
            self.act_bar.setVisible(False)
            self.pv_bar.setVisible(False)
            # 任务结束回到「桌宠在中间摇摆」的状态（没抠完就什么都不做）
            self._show_pet(animate=True)

    def _set_busy(self, busy: bool):
        """跑任务时禁用按钮；抠图完成后才放开选做步骤与生成。"""
        cut = self._cut is not None
        self.btn_start.setEnabled(not busy)
        for b in (self.btn_eyes, self.btn_sway):
            b.setEnabled(not busy and cut)
        self.btn_table.setEnabled(not busy and cut)
        self.btn_build.setEnabled(not busy and cut)
        self._set_progress(busy)

    def _set_progress(self, busy: bool):
        """任务长条：干活时来回跑（不确定进度），结束时填满再收起。"""
        p = getattr(self, "progress", None)
        if p is None:
            return
        if busy:
            self._progress_running = True
            p.setRange(0, 0)          # 0/0 = 不确定进度，Qt 自动来回走
            p.setVisible(True)
        elif getattr(self, "_progress_running", False):
            self._progress_running = False
            p.setRange(0, 100)
            p.setValue(100)
            QTimer.singleShot(
                800, lambda: None if self._progress_running else p.setVisible(False))

    def _start(self):
        """第一步（必做）：手动框取手办，结果落到剪切结果。"""
        if not self._image_path:
            self._log("[提示] 请先选择图片")
            return
        self.log.clear()
        self._run_task(self._cut_flow)

    def _open_cut_quality(self):
        """只读质检：给当前切割结果打分，不改掩膜、不触发重切。"""
        cut = getattr(self, "_cut", None)
        if not cut:
            self._log("[提示] 先完成切割，再运行质检")
            return
        from cut_quality import score_cut
        got = score_cut(cut["rgb"], cut["mask"])
        lines = [
            f"评分：{got['score']}（{got['level']}）",
            f"覆盖率：{got['coverage'] * 100:.1f}%",
            f"白边：{got['white_halo'] * 100:.1f}%   "
            f"阴影：{got['shadow'] * 100:.1f}%",
            f"软边：{got['soft_ratio'] * 100:.1f}%   毛刺：{got['jagged']}",
        ]
        if got["notes"]:
            lines.append("提示：" + "；".join(got["notes"]))
        lines.append("只读报告：不会自动重切，也不会覆盖当前结果。")
        self._log(f"[质检] {got['score']} 分（{got['level']}）"
                  + ("；" + "；".join(got["notes"]) if got["notes"] else ""))
        QMessageBox.information(self, "切割质检（只读）", "\n".join(lines))

    def _open_text_guide(self):
        """AUTH-02：文本引导框选；只读预览，不自动改切割框。"""
        try:
            from .auth_ui import TextGuideDialog
        except ImportError:
            from auth_ui import TextGuideDialog
        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        TextGuideDialog(self, cfg=load_agent_config(),
                        image_path=self._image_path or "").exec()

    def _require(self, value):
        if value is None:
            raise Cancelled()
        return value

    def _cut_flow(self):
        """必做步骤：读图 → 框取 →（可跳过补点）→ 抠图。"""
        path = self._image_path
        sku = launch.safe_stem(self.ed_sku.text().strip() or "custom")
        stem = launch.safe_stem(self.ed_name.text().strip()
                                or (Path(path).stem + "_pet"))
        source_dir = DEFAULT_CANON / sku
        out_dir = DEFAULT_OUT / sku
        source_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        self._out_dir = out_dir

        self.btn_build.setToolTip("保存素材并启动桌宠（PNG / WebP / manifest）")
        self._step("第 1 步 · 读图")
        print(f"[1/3] 读图 {Path(path).name}")
        im = Image.open(path)
        rgba = np.array(self._rotated_rgba(im))
        rgb = rgba[..., :3].copy()
        has_alpha = int(rgba[..., 3].min()) < 250
        self.canvas.set_image(rgb)
        print(f"    尺寸 {rgb.shape[1]}×{rgb.shape[0]}"
              + ("  含 alpha，直接用透明通道" if has_alpha else ""))

        # ---- 框取 → 确认框大小 → 只保留框内画面 ----
        while True:
            # 回退重框时也要回到整图，不能在裁切图上再画框
            self.canvas.set_image(rgb)
            self._step("第 1 步 · 框取手办",
                       "拖拽或左键点两个对角圈住手办；回车确认"
                       "（r 重框 / u 撤销 / f 整图 / ESC 取消）")
            print("[2/3] 框取手办")
            box = self._require(self._run_phase(
                "box", "拖拽或点两个对角圈住手办，回车确认"))
            h, w = rgb.shape[:2]
            x0, y0, x1, y1 = [int(v) for v in box]
            x0, y0 = max(0, min(x0, w - 2)), max(0, min(y0, h - 2))
            x1, y1 = min(w, max(x1, x0 + 2)), min(h, max(y1, y0 + 2))
            if x1 - x0 < 8 or y1 - y0 < 8:
                self._log("[提示] 框太小了，请重新框选")
                continue
            box = (x0, y0, x1, y1)
            print(f"    框 [{x0},{y0},{x1},{y1}]  {x1 - x0}×{y1 - y0}")

            crop_rgb = np.ascontiguousarray(rgb[y0:y1, x0:x1])
            crop_rgba = np.ascontiguousarray(rgba[y0:y1, x0:x1])
            self.canvas.set_image(crop_rgb)
            act = self._run_preview(
                [QPixmap.fromImage(qimage(crop_rgb))], "确认标框大小",
                back="回退：重新框选 (u)", ok="保存 (s)")
            if act == "ok":
                break
            if act is None:
                raise Cancelled()
            # back → 重新框取

        # 之后所有步骤都只看框内画面（补点/眼眶/发缕坐标也都在这个裁切里）
        rgb, rgba = crop_rgb, crop_rgba
        box = (0, 0, crop_rgb.shape[1], crop_rgb.shape[0])
        self.canvas.set_image(rgb)

        # ---- 选点 → 抠图 → 剪切效果预览；预览里 u = 补点精修、s = 保存 ----
        while True:
            pts_list: list[list[int]] = []
            cache: dict = {}
            first = True
            restart = False
            while True:
                # 回到裁切后的原图，避免把上一轮的剪切/棋盘格当成底图
                self.canvas.set_image(rgb)
                # 回退到补点时收起白底预览，剪切预览阶段再显示
                self.pv_wrap.setVisible(False)
                reuse = False
                if has_alpha:
                    print("    已有 alpha，跳过选点")
                else:
                    self._step("第 2 步 · 补点（可直接回车确认分割）" if first
                               else "补点精修 · 补完回车确认分割",
                               "只算绿框内的点：左键 = 前景(红)   右键单击 = 背景(蓝)   "
                               "回车 = 确认分割（r / u / s / ESC）")
                    res = self._run_phase(
                        "points",
                        "绿框内：左键=前景(红)，右键单击=背景(蓝)（右键拖动=平移），回车=确认分割；"
                        "直接回车 = 不补点（s = 保留当前掩膜）",
                        box=box, points=pts_list, allow_skip=True)
                    if res is None:
                        raise Cancelled()
                    if res is SKIP:
                        reuse = not first
                        if not reuse:
                            pts_list = []
                            print("    未补点，直接按框分割")
                        else:
                            print("    未补点，保留当前掩膜")
                    else:
                        pts_list = [list(p) for p in res]
                        print(f"    前景 {sum(p[2] == 1 for p in pts_list)} 个，"
                              f"背景 {sum(p[2] == 0 for p in pts_list)} 个")

                pts, labels = (point_arrays(pts_list) if pts_list else (None, None))
                if reuse:
                    mask = self._cut["mask"]
                else:
                    self._step("计算掩膜…", "正在估计前景掩膜，请稍候")
                    mask = launch.estimate_mask(
                        rgb, rgba, has_alpha, box, pts, labels,
                        self.cb_engine.currentText(), self.cb_device.currentText(),
                        cache)
                    print(f"    掩膜覆盖率 {mask.mean() * 100:.1f}%")

                self._cut = {"path": path, "sku": sku, "stem": stem,
                             "source_dir": source_dir, "out_dir": out_dir,
                             "rgb": rgb, "rgba": rgba, "has_alpha": has_alpha,
                             "box": box, "mask": mask, "pts": pts_list,
                             "cache": cache, "sockets": [], "levels": [],
                             "hair": [], "cloth": []}
                self._hl_mask = None   # 新图没有选区，别把上一张的绿光带过来
                self._sync_sway_table()
                self._save_source()
                self._show_cutout(show_mask=True, show_board=True)
                act = self._run_preview(
                    self._frames_cut(), "剪切结果预览",
                    back=("回退：重新框选 (u)" if has_alpha
                          else "回退：补点精修 (u)"),
                    ok="保存 (s)", sharpen=True)
                if act == "ok":
                    # 按当前锐化档位重写源图，后续生成素材沿用它
                    self._save_source()
                    break
                if act is None:
                    raise Cancelled()
                if has_alpha:
                    restart = True
                    break
                first = False
            if not restart:
                break

        self._step("已抠图 · 右侧可选做",
                   "眼睛处理 / 标注发缕 / 调眨眼时间轴，每步做完都会先播效果预览；"
                   "最后点「生成素材并启动桌宠」")
        print("[完成] 抠图完成，右侧选做步骤均为可选；"
              "不标注则用自动检测或已有标注")

    # ---------- 效果预览 ----------
    def _run_preview(self, frames, hint, back="回退 (u)", ok="保存 (s)",
                     sharpen: bool = False):
        """在画布上循环播一组帧：u = 回退、s = 完成、ESC = 取消。

        frames 可以是帧列表，也可以是 (帧列表, 每帧毫秒) 二元组。
        """
        interval = 80
        live = None
        if isinstance(frames, tuple):
            if len(frames) >= 3:
                frames, interval, live = frames[0], frames[1], frames[2]
            else:
                frames, interval = frames
        loop = QEventLoop()
        res = {"v": None}

        def on_done(value):
            res["v"] = value
            if loop.isRunning():
                loop.quit()

        self.pv_label.setText(hint)
        self.btn_pv_back.setText(back or "回退 (u)")
        self.btn_pv_back.setVisible(back is not None)
        self.btn_pv_ok.setText(ok)
        # 边界锐化档位只在「剪切结果预览」里出现，其他步骤不干扰
        for wdt in (self.btn_sharpen_less, self.lbl_sharpen, self.btn_sharpen_more):
            wdt.setVisible(sharpen)
        self.lbl_sharpen.setText(str(self._sharpen))
        self.pv_bar.setVisible(True)
        self.act_bar.setVisible(False)
        self.hint_label.setText(
            f"{hint}：s 保存" + ("，u 回退" if back else "") + "，ESC 取消")
        self.canvas.start_preview(frames, on_done, interval, live=live)
        loop.exec()
        self.pv_bar.setVisible(False)
        self.canvas.stop_preview()
        self.canvas.set_idle()
        return res["v"]

    def _cut_crop(self):
        x0, y0, x1, y1 = self._cut["box"]
        return (self._cut["rgb"][y0:y1, x0:x1].copy(),
                self._cut["mask"][y0:y1, x0:x1].copy())

    def _cut_rgba(self):
        """预览用回退路径抠图：pymatting 一次要跑一两秒，播放前等不起。

        结果缓存在 _cut 里（按边界锐化档位缓存），桌宠预览与白底预览共用同一份。
        """
        st = self._cut
        lv = int(getattr(self, "_sharpen", 0))
        cached = st.get("_rgba")
        if cached and cached[0] == lv:
            return cached[1].copy()
        rgb, m = self._cut_crop()
        a, fg = fallback_alpha(rgb, m, 4)
        if lv > 0:
            fg, a = sharpen_cut_edges(fg, a, lv)
        out = np.dstack([np.clip(fg, 0, 255).astype(np.uint8),
                         (np.clip(a, 0, 1) * 255).astype(np.uint8)])
        st["_rgba"] = (lv, out)
        return out.copy()

    def _annotation_base(self):
        """眼睛 / 飘动标注的底图：用抠图结果铺白底，而不是未抠的原图。

        尺寸与坐标仍是整图，标注结果照旧按整图坐标保存；框外保留原图作参照。
        """
        st = self._cut
        if not st:
            return None
        base = np.array(st["rgb"], copy=True)
        x0, y0, x1, y1 = st["box"]
        rgba = self._cut_rgba()
        a = rgba[..., 3:4].astype(np.float32) / 255.0
        fg = rgba[..., :3].astype(np.float32)
        comp = fg * a + 255.0 * (1.0 - a)
        base[y0:y1, x0:x1] = np.clip(comp, 0, 255).astype(np.uint8)
        return base

    def _change_sharpen(self, delta: int):
        """边界锐化 −/+：0~3 档，只作用于切割轮廓周围，右边白底预览实时跟着变。"""
        self._sharpen = max(0, min(3, int(self._sharpen) + delta))
        self.lbl_sharpen.setText(str(self._sharpen))
        if not self._cut:
            return
        self._cut.pop("_rgba", None)
        if self.pv_wrap.isVisible():
            self.board.set_rgba(self._cut_rgba())

    def _frames_cut(self):
        """剪切结果预览的「左边」：框选出来的原图（右边白底由 PreviewBoard 显示）。"""
        rgb, _m = self._cut_crop()
        return [QPixmap.fromImage(qimage(rgb))]

    def _eyes_crop(self, sockets):
        """眼眶 mask（全图坐标）-> 裁切坐标下的 Eye 列表。"""
        x0, y0, x1, y1 = self._cut["box"]
        eyes = []
        for m in sockets:
            cm = m[y0:y1, x0:x1]
            ys, xs = np.nonzero(cm)
            if not len(xs):
                continue
            eyes.append(Eye(cx=float(xs.mean()), cy=float(ys.mean()),
                            rx=max(3.0, float((xs.max() - xs.min()) / 2.0)),
                            ry=max(3.0, float((ys.max() - ys.min()) / 2.0))))
        return eyes

    def _frames_wisps(self, items=None):
        """发缕 / 衣物的飘动预览：按被动跟随的微风相位铺一整个摆动周期。"""
        items = self._cut["hair"] if items is None else items
        rgba = self._cut_rgba()
        x0, y0, x1, y1 = self._cut["box"]
        wisps = []
        for it in items:
            m = it["mask"][y0:y1, x0:x1]
            if not m.any():
                continue
            wisps.append(HairWisp(
                m.astype(bool),
                (it["pivot"][0] - x0, it["pivot"][1] - y0),
                (it["tip"][0] - x0, it["tip"][1] - y0),
                float(it.get("amp", 1.0)),
                None if it.get("dir") is None else float(it["dir"]),
                float(it.get("bias", 0.0))))
        if not wisps:
            return self._frames_cut()
        h, w = rgba.shape[:2]
        field = HairField(wisps, rgba, w, h)
        frames = []
        for _ in range(30):
            field.step(0.09, 0.0, 0.0)
            frames.append(QPixmap.fromImage(
                qimage(checkerboard(field.swing(rgba)))))
        return frames

    # ---------- 选做步骤 ----------
    def _annotate_eyes(self):
        if self._cut:
            self._run_task(self._eyes_flow)

    def _annotate_sway(self):
        """一个入口标注飘动区域：按上方「类型」进头发或衣服的同一套流程。"""
        if not self._cut:
            return
        if self.cb_sway_type.currentData() == "cloth":
            self._run_task(self._cloth_flow)
        else:
            self._run_task(self._hair_flow)

    def _build(self):
        if self._cut:
            self._run_task(self._build_flow)

    def _eyes_flow(self):
        st = self._cut
        self.canvas.set_image(self._annotation_base())
        self._on_eye_level_changed()
        self._step("眼睛处理 · 眼眶标注",
                   "左键沿眼眶边界逐个点顶点，回车或点「闭合眼眶」闭合当前眼眶；"
                   "右键/中键按住可拖动图片（放大后用来平移）；"
                   "闭合后可继续点下一只，没有未闭合多边形时回车完成；"
                   "u = 撤销顶点，r = 重来，s = 保持已有标注，ESC = 取消")
        res = self._run_phase(
            "eyes",
            "左键沿眼眶边界点一圈（至少 3 个顶点），回车或「闭合眼眶」闭合；"
            "右键拖动图片，放大后可以平移；"
            "闭合后继续点下一只，再按回车完成（u 撤销 / r 重来 / s 保持已有）。"
            "档位在下方「眨眼时间轴」逐只调（L1-1、L1-2 …）",
            allow_skip=True, full_key=False, color="cyan",
            masks=st["sockets"], levels=st["levels"])
        if res is None:
            self._sync_blink_level_texts()   # 标框中途取消，时间轴回到已保存的行
            raise Cancelled()
        if res is SKIP:
            print("    未画眼眶，保留已有标注（自动检测仍生效）")
            self._show_cutout()
            self._sync_blink_level_texts()
            return
        sockets = [it["mask"].astype(bool) for it in res]
        levels = [str(it.get("level") or "auto") for it in res]
        # 标完直接落盘：返回后桌宠立刻用上新眼眶（眨眼在桌宠身上直接播）
        self._save_eyes(sockets, levels)
        self._show_cutout()

    def _save_eyes(self, sockets, levels):
        st = self._cut
        x0, y0, x1, y1 = st["box"]
        # 空多边形不落盘；档位与 mask 必须一起过滤，保持逐只对齐
        keep = [i for i, m in enumerate(sockets) if m.any()]
        sockets = [sockets[i] for i in keep]
        levels = [levels[i] if i < len(levels) else "auto" for i in keep]
        st["sockets"], st["levels"] = sockets, levels
        crop_sockets = [m[y0:y1, x0:x1] for m in sockets]
        hl = (eye_highlight_mask(st["rgb"][y0:y1, x0:x1], crop_sockets)
              if crop_sockets else None)
        mask_files = (save_eye_masks(st["source_dir"], st["stem"],
                                     crop_sockets, hl) if crop_sockets else [])
        mask_boxes = boxes_from_eye_masks(sockets)
        eyes_path = launch.save_eyes_json(
            st["source_dir"], st["stem"], (x1 - x0, y1 - y0),
            [(b["x1"], b["y1"], b["x2"], b["y2"]) for b in mask_boxes],
            (x0, y0), force=True, levels=levels)
        for old in st["source_dir"].glob(f"{st['stem']}_eyes*.png"):
            if old.name not in mask_files:
                old.unlink()
        print(f"    ✓ 眼眶 mask {', '.join(mask_files) or '（无）'}；"
              f"{eyes_path.name}（{len(mask_boxes)} 只眼，未标注的不眨眼）")
        self._sync_blink_level_texts()

    def _on_eye_rows_changed(self, levels):
        """画布里边框完一只眼就实时同步时间轴（保存前也能看到逐眼行）。"""
        if getattr(self, "tb_blink", None) is None:
            return
        self._sync_blink_level_texts(levels)

    def _sync_blink_level_texts(self, levels=None):
        """把时间轴重建成「一只眼一行」，并填上真实档位。

        levels 为 None 时用已保存的眼眶档位；标框过程中传当前画布里的档位，
        这样闭合一只眼下面就立刻多一行（一开始没有标注时一行都没有）。
        """
        if levels is None:
            if not self._cut:
                return
            levels = list(self._cut.get("levels") or [])
        levels = [str(v) for v in levels]

        if not levels:
            self.tb_blink.blockSignals(True)
            self.tb_blink.setRowCount(0)
            self.tb_blink.blockSignals(False)
            return

        old: dict[int, tuple[float, float, bool]] = {}
        for r in range(self.tb_blink.rowCount()):
            it0 = self.tb_blink.item(r, 0)
            it2 = self.tb_blink.item(r, 2)
            it3 = self.tb_blink.item(r, 3)
            if it0 is None or it2 is None or it3 is None:
                continue
            it4 = self.tb_blink.item(r, 4)
            old[int(it0.data(Qt.ItemDataRole.UserRole))] = (
                float(it2.data(Qt.ItemDataRole.UserRole)),
                float(it3.data(Qt.ItemDataRole.UserRole)),
                bool(it4 is not None
                     and it4.checkState() == Qt.CheckState.Checked))

        self.tb_blink.blockSignals(True)
        self.tb_blink.setRowCount(0)
        self.tb_blink.blockSignals(False)
        cycle = max(1.0, float(self.sp_blink_cycle.value()))
        for eye, lv in enumerate(levels, 1):
            if eye in old:
                t, hold, half = old[eye]
            else:
                # 新眼睛：默认 2.0s 起步，多只依次错开一点，避免所有眼同时眨
                t = min(max(0.2, cycle - 0.5), 2.0 + 0.8 * (eye - 1))
                hold = 0.2
                half = False
            self._add_blink_row(round(t, 2), hold, eye=eye, level=lv,
                                half=half)

    def _hair_flow(self):
        st = self._cut
        box = st["box"]
        while True:
            self.canvas.set_image(self._annotation_base())
            self._step("标注发缕",
                       "左键沿一缕头发的轮廓点一圈（第一个顶点=发根），回车或点「闭合发缕」闭合；"
                       "右键/中键按住可拖动图片（放大后用来平移）；"
                       "可继续画多缕，没有未闭合多边形时回车完成；"
                       "u = 撤销顶点，r = 重来，s = 保持已有标注，ESC = 取消")
            res = self._run_phase(
                "hair",
                "左键沿发缕轮廓点一圈（第一个顶点=发根），回车或「闭合发缕」闭合；"
                "右键拖动图片，放大后可以平移；"
                "可继续画下一缕，再按回车完成（u 撤销 / r 重来 / s 保持已有）。"
                "只选外轮廓上的发丝（未压住脸/身体），摆动才不留空洞",
                allow_skip=True, full_key=False, color="orange",
                hair=st["hair"])
            if res is None:
                raise Cancelled()
            if res is SKIP:
                print("    未画发缕，保留已有标注")
                self._sync_sway_table()
                self._show_cutout()
                return
            wisps = list(res)
            st["hair"] = wisps

            self._show_cutout()
            act = self._run_preview(
                self._frames_wisps(wisps),
                f"头发飘动效果预览（{len(wisps)} 缕）",
                back="回退：重画发缕 (u)", ok="保存 (s)")
            if act == "ok":
                x0, y0, x1, y1 = box
                hair_path = launch.save_hair_polys(
                    st["source_dir"], st["stem"], (x1 - x0, y1 - y0),
                    wisps, (x0, y0), force=True)
                print(f"    ✓ 发缕标注 {hair_path.name}（{len(wisps)} 缕，"
                      f"首点=发根，外轮廓发丝按 ±9° 摆）")
                self._sync_sway_table()
                self._show_cutout()
                return
            if act is None:
                raise Cancelled()

    def _cloth_flow(self):
        """衣服 / 小物件的飘动标注：流程、交互与头发完全一致，只是换一套落盘文件。"""
        st = self._cut
        box = st["box"]
        while True:
            self.canvas.set_image(self._annotation_base())
            self._step("标注衣服 / 小物件",
                       "左键沿衣摆 / 袖子 / 挂饰等会飘的轮廓点一圈（第一个顶点=固定端），"
                       "回车或点「闭合衣物」闭合；右键/中键按住可拖动图片；"
                       "可继续画多块，没有未闭合多边形时回车完成；"
                       "u = 撤销顶点，r = 重来，s = 保持已有标注，ESC = 取消")
            res = self._run_phase(
                "cloth",
                "左键沿衣摆 / 小物件轮廓点一圈（第一个顶点=固定端），回车或「闭合衣物」闭合；"
                "右键拖动图片，放大后可以平移；"
                "可继续画下一块，再按回车完成（u 撤销 / r 重来 / s 保持已有）。"
                "只选会飘的衣物边缘，别把整件衣服圈进去",
                allow_skip=True, full_key=False, color="blue",
                hair=st["cloth"])
            if res is None:
                raise Cancelled()
            if res is SKIP:
                print("    未画衣物，保留已有标注")
                self._sync_sway_table()
                self._show_cutout()
                return
            wisps = list(res)
            st["cloth"] = wisps

            self._show_cutout()
            act = self._run_preview(
                self._frames_wisps(wisps),
                f"衣服飘动效果预览（{len(wisps)} 块）",
                back="回退：重画衣物 (u)", ok="保存 (s)")
            if act == "ok":
                x0, y0, x1, y1 = box
                cloth_path = launch.save_hair_polys(
                    st["source_dir"], st["stem"], (x1 - x0, y1 - y0),
                    wisps, (x0, y0), force=True, kind="cloth")
                print(f"    ✓ 衣物标注 {cloth_path.name}（{len(wisps)} 块，"
                      "与头发共用飘动物理）")
                self._sync_sway_table()
                self._show_cutout()
                return
            if act is None:
                raise Cancelled()

    def _apply_plan_levels(self, plan: dict):
        """把时间轴每行的「当前档位 / 眼睛数量」映射回逐只眼。

        auto 不覆盖已有标注（运行时按眼睛层级自动判）；数量决定这一组从第几只
        眼开始、占几只，组号按顺序连续分配。
        """
        st = self._cut
        n = len(st.get("sockets") or [])
        if n == 0:
            return
        groups: dict[int, dict] = {}
        for it in plan.get("items") or []:
            groups.setdefault(int(it.get("group", 1)), it)
        levels = (list(st.get("levels") or []) + ["auto"] * n)[:n]
        start = 0
        for g in sorted(groups):
            it = groups[g]
            cnt = max(1, int(it.get("count", 2)))
            first, last = start + 1, start + cnt
            toks = it.get("levels") or []
            if not toks:
                # 兼容只有单一 level 的旧格式：整组套用
                lv = str(it.get("level") or "auto")
                if lv != "auto":
                    for k in range(first - 1, min(n, last)):
                        levels[k] = lv
            for tok in toks:
                try:
                    eye = int(tok.get("eye", 0))
                    lv = str(tok.get("level") or "auto")
                except (TypeError, ValueError):
                    continue
                # 眼号落在这一组的范围内才生效（如 L1-1、L1-2、L1-3）
                if lv == "auto" or eye < first or eye > last or eye > n:
                    continue
                levels[eye - 1] = lv
            start += cnt
        if levels == list(st.get("levels") or []):
            return
        self._save_eyes(st["sockets"], levels)

    def _blink_num_groups(self, n_eyes: int) -> int:
        """按时间轴的眼睛数量算实际分几组（生成时校验眼组号用）。"""
        if n_eyes <= 0:
            return 0
        blinks, _ = blinks_from_plan(self._blink_plan())
        counts = blink_group_counts(blinks)
        if not counts:
            return (n_eyes + 1) // 2
        total, g = 0, 0
        for c in counts:
            if total >= n_eyes:
                break
            total += max(1, int(c))
            g += 1
        return max(1, g)

    def _build_flow(self):
        """最后一步：把当前剪切结果 + 已有标注 + 眨眼时间轴打包成桌宠素材。"""
        st = self._cut
        plan = self._blink_plan()
        self._apply_plan_levels(plan)
        blink_path = launch.save_blink_json(st["source_dir"], st["stem"], plan)
        print(f"[生成] {st['source_dir'].name}/{st['stem']} → {st['out_dir'].name}")
        print(f"    ✓ 眨眼时间轴 {blink_path.name}（{len(plan['items'])} 个对象，"
              f"周期 {plan['cycle']:.1f}s，"
              f"{'启用' if plan['enabled'] else '未启用·随机眨眼'}）")
        over = [it for it in plan["items"] if it["t"] >= plan["cycle"]]
        if over:
            print(f"    [warn] {len(over)} 个眨眼对象时刻超出循环周期，桌宠会忽略")
        if not (st["source_dir"] / f"{st['stem']}_eyes.json").exists():
            print("    · 未标注眼眶，眼睛位置用自动检测")
        if not (st["source_dir"] / f"{st['stem']}_hair.json").exists():
            print("    · 未标注发缕，不做头发飘动")
        if not (st["source_dir"] / f"{st['stem']}_cloth.json").exists():
            print("    · 未标注衣物，不做衣摆 / 小物件飘动")

        self._step("生成素材…", "裁切、去白边、缩放并写 manifest")
        item = build_one(st["src_png"], st["src_mask"],
                         st["source_dir"] / f"{st['stem']}.json",
                         st["out_dir"], self.sp_size.value(), edge_px=4,
                         margin=8, use_matting=True, preview=True,
                         edge=int(getattr(self, "_sharpen", 0)))
        item["blink"] = plan
        item["anim"] = self._anim_params()   # 动作参数跟着素材走，桌宠本体一致
        # 覆盖保存时保住用户改过的显示名：manifest 是按 stem 整条替换的
        try:
            old_items = json.loads(
                (st["out_dir"] / "manifest.json").read_text(encoding="utf-8")
            ).get("items") or []
        except (OSError, json.JSONDecodeError):
            old_items = []
        old = next((it for it in old_items if it.get("stem") == st["stem"]), None)
        if old and old.get("label"):
            item["label"] = old["label"]
        n_groups = self._blink_num_groups(len(item.get("eyes") or []))
        bad_groups = [it for it in plan["items"] if it["group"] > n_groups]
        if plan["enabled"] and bad_groups:
            print(f"    [warn] {len(bad_groups)} 个眨眼对象的眼组超出范围"
                  f"（当前只有 {n_groups} 组眼，桌宠会忽略）")
        manifest = launch.update_manifest(st["out_dir"], st["sku"], item)
        total = len(json.loads(manifest.read_text(encoding="utf-8"))["items"])
        print(f"    ✓ {st['out_dir'] / (st['stem'] + '.png')}")
        print(f"    ✓ {manifest}（共 {total} 个素材）")
        print(f"    掩膜覆盖率 {item['coverage'] * 100:.1f}%  "
              f"手工眼睛 {len(item.get('eyes') or [])} 个（{n_groups} 组）  "
              f"发缕 {len(item.get('hair') or [])} 缕  "
              f"衣物 {len(item.get('cloth') or [])} 块  "
              f"眨眼对象 {len(plan['items']) if plan['enabled'] else 0} 个")
        self._refresh_space()                 # 新生成的桌宠立刻出现在桌宠空间
        self._step("完成", f"素材已生成：{st['out_dir']}")
        self._log(f"[完成] 素材目录：{st['out_dir']}")

        if self.ck_launch.isChecked():
            print("[启动] 桌宠窗口（立刻在桌面显示最新效果）")
            # 同一只宠物重新生成会自动替换旧桌宠，不叠窗口
            win = self._launch_pet(st["out_dir"], item, self.sp_height.value() or 0)
            print(f"    眼睛 {len(win.asset.eyes)} 个，眨眼帧 {len(win.blink_pixmaps)} 张，"
                  f"眨眼时间轴 {'开' if win.asset.blinks else '关（随机）'}")
            if len(self._pets) > 1:
                print(f"    多只桌宠：{len(self._pets)} 只同屏，已启用相互碰撞")


def run_ui():
    prefer_xcb()   # 必须在 QApplication 之前决定平台插件
    from user_data import ensure_migrated
    ensure_migrated()      # 单独运行 ui_app 时也先迁移旧数据
    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply(app)
    win = LaunchUI()
    win.show()
    app.exec()


def main():
    run_ui()


if __name__ == "__main__":
    main()
