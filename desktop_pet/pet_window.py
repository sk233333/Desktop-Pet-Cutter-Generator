#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PyQt6 透明置顶桌宠窗口。

加载 cutout_to_pet.py 生成的透明素材，按 anim.py 的通用动作层做
呼吸（纵向缩放）、摇摆（绕脚底旋转）和随机眨眼，并支持：

- 视线跟随：眼珠朝鼠标方向偏移（需要眼睛位置）
- 点击反应：单击时弹跳一下并连眨两下
- 拖拽甩动：拖动时记录速度，松手后按惯性滑行
- 落地回弹：松手后受重力落到屏幕底部，触地回弹并轻微压缩；
  关掉落地回弹则原地停住，可以把桌宠摆到任意高度
- 眨眼时间轴：素材标注里的 blink 计划（眼组 + 时刻 + 闭眼时长）按周期循环播放；
  每两只眼一组（眼1+眼2、眼3+眼4…），各组按自己的时刻独立眨眼；
  没有计划时保持原来的随机眨眼

用法：
    python3 desktop_pet/pet_window.py --sku bgy --stem bgy_001_white
    python3 desktop_pet/pet_window.py --asset desktop_pet/assets/bgy/bgy_001_white.png
    python3 desktop_pet/pet_window.py --sku bgy --height 320 --no-blink
    # 多只同屏：同一素材复制 3 只 / 同一 sku 下取多只素材
    python3 desktop_pet/pet_window.py --sku bgy --stem bgy_001_white --count 3
    python3 desktop_pet/pet_window.py --sku bgy --stems bgy_001_white,bgy_002_white

多只时同进程开多个透明窗口，共享一个动画定时器并两两做碰撞分离：
左右相挤会互相推开，从上方砸到另一只会被弹起并滑向一侧，不会叠罗汉。

操作：左键拖动/单击，滚轮缩放（保持脚底位置）；双击暂停；
右键菜单里的「动画」子菜单可暂停、开关眨眼/视线/落地/头发、调摆动幅度与漂移方向；
底部的「关闭桌宠」只关这一只；滚轮缩放。
注意：Wayland 合成器不允许客户端定位窗口，惯性/落地回弹/自由摆放都无法生效；
Wayland 协议也没有 always-on-top，窗口层级由合成器决定，桌宠无法保证永远不被遮挡。
启动时会自动改走 XWayland（xcb）；如需保留原生 Wayland，显式设置
QT_QPA_PLATFORM=wayland（此时拖动退回系统级移动，没有落地回弹，也不保证置顶）。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import random
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PyQt6.QtCore import (QPoint, QPointF, QRect, Qt, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import (QColor, QCursor, QFont, QGuiApplication, QImage,
                         QPainter, QPen, QPixmap, QTransform)
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QGridLayout,
                             QGraphicsDropShadowEffect, QHBoxLayout,
                             QLabel, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

try:
    from .anim import (HairField, PetAsset, blink_group_counts, blink_phases,
                       compose_group_blink, eye_group_bbox, gaze_frame,
                       group_eyes, make_blink_frames, resize_rgba, swing_all)
    from .action_bridge import ActionBridge
    from .arbiter import Arbiter, timeline_phase
    from .ai_expression import fallback_state
    from .chat_contract import (bubble_chars, chat_enabled, derive_allowed,
                                load_agent_config, partial_text)
    from .manifest_io import active_eye_indices, read_manifest
    from .motion_cfg import load_motion, motion_cfg_path, save_motion
    from .mouth_overlay import (MouthOverlay, match_items, mouth_name,
                                warn_files_fallback)
    from .mouth_runtime import cycle_level, load_mouth_set, should_cycle
    from .voice_io import asr_ready, tts_ready
except ImportError:  # 直接以脚本方式运行
    from anim import (HairField, PetAsset, blink_group_counts, blink_phases,
                      compose_group_blink, eye_group_bbox, gaze_frame,
                      group_eyes, make_blink_frames, resize_rgba, swing_all)
    from action_bridge import ActionBridge
    from arbiter import Arbiter, timeline_phase
    from ai_expression import fallback_state
    from chat_contract import (bubble_chars, chat_enabled, derive_allowed,
                               load_agent_config, partial_text)
    from manifest_io import active_eye_indices, read_manifest
    from motion_cfg import load_motion, motion_cfg_path, save_motion
    from mouth_overlay import (MouthOverlay, match_items, mouth_name,
                               warn_files_fallback)
    from mouth_runtime import cycle_level, load_mouth_set, should_cycle
    from voice_io import asr_ready, tts_ready

# 封闭覆盖层键 → 基态绑定；同一基态多张时按元组顺序取第一张。
# 这些键都不是 STATES，只用于渲染取图，不进 derive_allowed()。
_OVERLAY_FOR_STATE = {
    "smile": ("joy", "shy"),
    "half": ("sleepy", "sad"),
    "surprise": ("angry",),
}
_OVERLAY_KEYS = frozenset(k for keys in _OVERLAY_FOR_STATE.values() for k in keys)


class _ExprPort:
    """ActionBridge 的 sm 端口：把 `.set()` 转成 arbiter.request()。

    ActionBridge 不再直写表情状态，只提交一次 interaction 请求；
    由 arbiter 决定是否被时间轴/更高优先级占住。
    """

    def __init__(self, arbiter, enabled=lambda: True):
        self._a = arbiter
        self._enabled = enabled

    def set(self, name, hold_ms=None):
        if self._enabled():
            self._a.request("interaction", "expr", name, hold_ms)
        return name

ROOT = Path(__file__).resolve().parent
_MOUTH_WARNED: set[tuple] = set()
# 语音线程没有可中断的外部子进程；关窗时先脱离父窗口，跑完自行回收，
# 避免 QThread 在窗口销毁时仍处于 running。
_LIVE_VOICE_WORKERS: set = set()


def _keep_voice_worker(w):
    _LIVE_VOICE_WORKERS.add(w)
    w.finished.connect(lambda: _LIVE_VOICE_WORKERS.discard(w))


_WIN32_U32 = None
_WIN32_U32_READY = False


def _win32_user32():
    """Windows user32 句柄（带参数类型）；非 Windows 或加载失败返回 None。"""
    global _WIN32_U32, _WIN32_U32_READY
    if not _WIN32_U32_READY:
        _WIN32_U32_READY = True
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                u = ctypes.WinDLL("user32", use_last_error=True)
                u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
                u.GetWindowLongW.restype = ctypes.c_long
                u.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
                u.GetWindow.restype = wintypes.HWND
                u.IsWindowVisible.argtypes = [wintypes.HWND]
                u.IsWindowVisible.restype = wintypes.BOOL
                u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                                           ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int,
                                           ctypes.c_uint]
                u.SetWindowPos.restype = wintypes.BOOL
                _WIN32_U32 = u
            except Exception:
                _WIN32_U32 = None
    return _WIN32_U32


def win32_keep_topmost(hwnd: int) -> bool:
    """Windows：桌宠被普通窗口盖住时重新置顶，返回是否做了修正。

    桌宠窗口本身带 WS_EX_TOPMOST，但用久了偶尔会被普通窗口压住：
    置顶位被系统清掉，或紧邻上方真的压着一个非置顶窗口。两种情况都在
    这里判断，只在被普通窗口盖住时 SetWindowPos(HWND_TOPMOST)，
    不跟气泡 / 输入框 / 其他置顶窗口抢层级。
    """
    u = _win32_user32()
    if u is None or not hwnd:
        return False
    from ctypes import wintypes
    GWL_EXSTYLE = -20
    WS_EX_TOPMOST = 0x00000008
    GW_HWNDPREV = 3
    # 不缩放 / 不移动 / 不激活 / 不重排 owner：只把窗口抬回置顶层
    SWP_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0200
    h = wintypes.HWND(hwnd)
    try:
        covered = not (u.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TOPMOST)
        if not covered:
            prev = u.GetWindow(h, GW_HWNDPREV)
            while prev:
                if u.IsWindowVisible(prev):
                    covered = not (u.GetWindowLongW(prev, GWL_EXSTYLE)
                                   & WS_EX_TOPMOST)
                    break
                prev = u.GetWindow(prev, GW_HWNDPREV)
        if not covered:
            return False
        u.SetWindowPos(h, wintypes.HWND(-1), 0, 0, 0, 0, SWP_FLAGS)
        return True
    except Exception:
        return False


_X11 = None
_X11_READY = False


class _XClientMessageData(ctypes.Union):
    _fields_ = [("b", ctypes.c_char * 20),
                ("s", ctypes.c_short * 10),
                ("l", ctypes.c_long * 5)]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int),
                ("serial", ctypes.c_ulong),
                ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p),
                ("window", ctypes.c_ulong),
                ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int),
                ("data", _XClientMessageData)]


class _XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int),
                ("xclient", _XClientMessageEvent),
                ("pad", ctypes.c_long * 24)]


def _x11_lib():
    """libX11 句柄（带参数类型）；非 Linux 或加载失败返回 None。"""
    global _X11, _X11_READY
    if not _X11_READY:
        _X11_READY = True
        if sys.platform.startswith("linux"):
            try:
                x = ctypes.CDLL("libX11.so.6")
                x.XOpenDisplay.argtypes = [ctypes.c_char_p]
                x.XOpenDisplay.restype = ctypes.c_void_p
                x.XCloseDisplay.argtypes = [ctypes.c_void_p]
                x.XCloseDisplay.restype = ctypes.c_int
                x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
                x.XDefaultRootWindow.restype = ctypes.c_ulong
                x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                          ctypes.c_int]
                x.XInternAtom.restype = ctypes.c_ulong
                x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                         ctypes.c_int, ctypes.c_long,
                                         ctypes.c_void_p]
                x.XSendEvent.restype = ctypes.c_int
                x.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                x.XRaiseWindow.restype = ctypes.c_int
                x.XGetWindowProperty.argtypes = [
                    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                    ctypes.c_long, ctypes.c_long, ctypes.c_int,
                    ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_ulong),
                    ctypes.POINTER(ctypes.c_ulong),
                    ctypes.POINTER(ctypes.c_void_p)]
                x.XGetWindowProperty.restype = ctypes.c_int
                x.XFree.argtypes = [ctypes.c_void_p]
                x.XFree.restype = ctypes.c_int
                x.XFlush.argtypes = [ctypes.c_void_p]
                x.XFlush.restype = ctypes.c_int
                _X11 = x
            except Exception:
                _X11 = None
    return _X11


def _x11_has_state(x, dpy, win: int, state_atom: int, want_atom: int) -> bool:
    """窗口的 ``_NET_WM_STATE`` 里是否已经有 ``want_atom``。"""
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.c_void_p()
    XA_ATOM = 4
    try:
        status = x.XGetWindowProperty(
            dpy, win, state_atom, 0, 32, 0, XA_ATOM,
            ctypes.byref(actual_type), ctypes.byref(actual_format),
            ctypes.byref(nitems), ctypes.byref(bytes_after),
            ctypes.byref(prop))
        if status != 0 or not prop.value or actual_format.value != 32:
            return False
        arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
        return any(arr[i] == want_atom for i in range(nitems.value))
    except Exception:
        return False
    finally:
        if prop.value:
            try:
                x.XFree(prop)
            except Exception:
                pass


def x11_keep_topmost(win_id: int) -> bool:
    """Linux/X11：重新声明 ``_NET_WM_STATE_ABOVE`` 并抬升窗口，返回是否成功。

    Windows 有 ``win32_keep_topmost``；X11 下 Qt 的 ``WindowStaysOnTopHint``
    只在窗口映射时写入一次 above 状态，窗口管理器重启、全屏窗口出现或
    hide/show 之后可能丢掉这一层，只调 ``raise_()`` 不会再声明 above。
    这里每轮检查属性，缺了就补发 EWMH 请求；仅在 xcb（含 XWayland）下使用。
    """
    x = _x11_lib()
    if x is None or not win_id:
        return False
    dpy = x.XOpenDisplay(None)
    if not dpy:
        return False
    try:
        root = x.XDefaultRootWindow(dpy)
        state_atom = x.XInternAtom(dpy, b"_NET_WM_STATE", False)
        above_atom = x.XInternAtom(dpy, b"_NET_WM_STATE_ABOVE", False)
        if not state_atom or not above_atom:
            return False
        if not _x11_has_state(x, dpy, win_id, state_atom, above_atom):
            ev = _XEvent()
            ev.xclient.type = 33          # ClientMessage
            ev.xclient.send_event = 1
            ev.xclient.display = dpy
            ev.xclient.window = win_id
            ev.xclient.message_type = state_atom
            ev.xclient.format = 32
            ev.xclient.data.l[0] = 1      # _NET_WM_STATE_ADD
            ev.xclient.data.l[1] = above_atom
            ev.xclient.data.l[2] = 0
            ev.xclient.data.l[3] = 1      # source: normal application
            ev.xclient.data.l[4] = 0
            x.XSendEvent(dpy, root, 0,
                         1 << 20 | 1 << 19,   # SubstructureRedirect|Notify
                         ctypes.byref(ev))
        x.XRaiseWindow(dpy, win_id)
        x.XFlush(dpy)
        return True
    except Exception:
        return False
    finally:
        x.XCloseDisplay(dpy)


def prefer_xcb():
    """Wayland 会话下优先切到 XWayland（xcb），必须在 QApplication 之前调用。

    Wayland 合成器不允许客户端自己定位窗口：拖动只能交给 startSystemMove，
    惯性甩动 / 重力下落 / 落地回弹全靠 move()，native wayland 下一个都看不到。
    xcb（XWayland）具备窗口定位能力，这些动作才真的动起来；显式设置过
    QT_QPA_PLATFORM 时保持用户的选择。
    """
    if os.environ.get("QT_QPA_PLATFORM"):
        return
    if ((os.environ.get("XDG_SESSION_TYPE") or "").lower() == "wayland"
            and os.environ.get("DISPLAY")):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        print("[平台] Wayland 会话：改用 XWayland(xcb)，惯性/落地回弹需要窗口定位能力")


def to_qimage(rgba: np.ndarray) -> QImage:
    """numpy RGBA -> QImage；copy() 防止引用悬空。"""
    buf = np.ascontiguousarray(rgba)
    h, w = buf.shape[:2]
    img = QImage(buf.data, w, h, buf.strides[0], QImage.Format.Format_RGBA8888)
    return img.copy()


def to_pixmap(rgba: np.ndarray, height: int | None) -> QPixmap:
    pm = QPixmap.fromImage(to_qimage(rgba))
    if height and pm.height() != height:
        pm = pm.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)
    return pm


class _DirPad(QWidget):
    """九宫格方向盘：点箭头即确认整体漂移方向，中间「默认」不额外整体移动。

    作为 Qt.Popup 弹出，点窗口外自动关闭，不打断后续操作。
    方向用屏幕角度记：0=右、90=上、180=左、270=下（逆时针）。
    这是「来回摆的轴」，不是往单侧飘；与编辑器里逐区域的「摆动轴」是两个概念。
    """

    _CELLS = (
        (0, 0, 135.0, "↖"), (0, 1, 90.0, "↑"), (0, 2, 45.0, "↗"),
        (1, 0, 180.0, "←"), (1, 1, None, "默认"), (1, 2, 0.0, "→"),
        (2, 0, 225.0, "↙"), (2, 1, 270.0, "↓"), (2, 2, 315.0, "↘"),
    )

    def __init__(self, current, on_pick, parent=None):
        super().__init__(parent, Qt.WindowType.Popup
                         | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("dirPad")
        self.setStyleSheet(
            "#dirPad{background:rgba(32,32,32,235);border-radius:12px;}"
            "QPushButton{background:#3d3d3d;color:#eee;border:none;"
            "border-radius:8px;}"
            "QPushButton:hover{background:#555;}"
            "QPushButton:checked{background:#e0a040;color:#222;}")
        lay = QGridLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)
        for r, c, deg, text in self._CELLS:
            b = QPushButton(text)
            b.setFixedSize(42, 42)
            b.setCheckable(True)
            b.setToolTip("整体漂移方向：沿这个轴来回平移，不是往单侧飘")
            b.setChecked(deg == current if current is not None else deg is None)
            f = b.font()
            f.setPointSize(9 if deg is None else 16)
            b.setFont(f)
            b.clicked.connect(lambda _=False, d=deg: self._pick(d, on_pick))
            lay.addWidget(b, r, c)

    def _pick(self, deg, on_pick):
        on_pick(deg)
        self.close()


class _ComposerEdit(QPlainTextEdit):
    """Enter 发送、Shift+Enter 换行；Esc 交给外层对话框关闭。"""

    send = pyqtSignal()

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not (event.modifiers()
                         & Qt.KeyboardModifier.ShiftModifier)):
            self.send.emit()
            return
        super().keyPressEvent(event)


class _ComposerHeader(QWidget):
    """输入框顶部拖动条：无系统边框时也能移动窗口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("拖动这里移动输入框")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.globalPosition().toPoint()
                          - self.window().frameGeometry().topLeft())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self._drag is not None
                and event.buttons() & Qt.MouseButton.LeftButton):
            self.window().move(event.globalPosition().toPoint() - self._drag)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag = None
        super().mouseReleaseEvent(event)


class ChatComposer(QDialog):
    """桌宠旁的小气泡输入框：圆角卡片、无系统边框、Enter 发送。"""

    MAX_CHARS = 200

    # 发送时只带文本；窗口由调用方决定是否复用。
    sent = pyqtSignal(str)

    _QSS = """
    #chatCard {
        background: #ffffff;
        border: 2px solid #ffe0bd;
        border-radius: 20px;
    }
    QLabel#composerTitle {
        color: #9b6a1c; font-weight: 700; font-size: 13px;
    }
    QPushButton#composerClose {
        background: transparent; border: none; color: #a8b6c4;
        font-size: 17px; font-weight: 700; padding: 0;
    }
    QPushButton#composerClose:hover { color: #e2645b; }
    QPlainTextEdit {
        background: #fbfeff; border: 2px solid #e6eef9;
        border-radius: 14px; padding: 6px 8px;
        color: #4a5568; font-size: 14px;
    }
    QPlainTextEdit:focus { border-color: #62cdb8; }
    QLabel#composerHint { color: #a8b6c4; font-size: 11px; }
    QLabel#composerCount { color: #a8b6c4; font-size: 11px; }
    QPushButton#composerSend {
        background: #ffb057; color: #ffffff;
        border: 2px solid #f29a3f; border-radius: 13px;
        padding: 5px 16px; font-weight: 700;
    }
    QPushButton#composerSend:hover { background: #ffa445; }
    QPushButton#composerSend:disabled {
        background: #ffe2c2; border-color: #ffd4a8; color: #fffaf2;
    }
    """

    def __init__(self, title: str = "说句话"):
        super().__init__(None, Qt.WindowType.Tool
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 非模态、无父窗口：避免打开输入框时把桌宠一起藏掉，也方便拖动。
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(title)
        self.setFixedWidth(360)

        card = QWidget(self)
        card.setObjectName("chatCard")
        card.setStyleSheet(self._QSS)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(120, 150, 180, 70))
        card.setGraphicsEffect(shadow)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 14)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)

        head = _ComposerHeader()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("composerTitle")
        close = QPushButton("×")
        close.setObjectName("composerClose")
        close.setFixedSize(22, 22)
        close.setToolTip("关闭（Esc）")
        close.clicked.connect(self.close)
        hl.addWidget(title_lbl)
        hl.addStretch(1)
        hl.addWidget(close)
        lay.addWidget(head)

        self.edit = _ComposerEdit()
        self.edit.setPlaceholderText("想对我说什么？")
        self.edit.setFixedHeight(68)
        self.edit.send.connect(self._submit)
        self.edit.textChanged.connect(self._sync)
        lay.addWidget(self.edit)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        hint = QLabel("Enter 发送 · Shift+Enter 换行")
        hint.setObjectName("composerHint")
        self.count = QLabel(f"0/{self.MAX_CHARS}")
        self.count.setObjectName("composerCount")
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("composerSend")
        self.send_btn.clicked.connect(self._submit)
        foot.addWidget(hint)
        foot.addStretch(1)
        foot.addWidget(self.count)
        foot.addWidget(self.send_btn)
        lay.addLayout(foot)

        self._sync()
        self.edit.setFocus()

    def _sync(self):
        text = self.edit.toPlainText()
        n = len(text)
        body = len(text.strip())
        self.count.setText(f"{n}/{self.MAX_CHARS}")
        self.count.setStyleSheet(
            "color:#e2645b;font-size:11px;" if body > self.MAX_CHARS
            else "color:#a8b6c4;font-size:11px;")
        self.send_btn.setEnabled(0 < body <= self.MAX_CHARS)

    def keyPressEvent(self, event):
        # Esc 走 close()，让 WA_DeleteOnClose 生效，调用方引用也会清空。
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def _submit(self):
        text = self.edit.toPlainText().strip()
        if not text or len(text) > self.MAX_CHARS:
            return
        self.sent.emit(text)
        self.close()

    def show_near(self, anchor: QWidget):
        """贴着桌宠弹出；非模态，桌宠继续显示、可移动。"""
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor.frameGeometry().center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        x = anchor.x() + anchor.width() // 2 - self.width() // 2
        y = anchor.y() - self.height() - 10
        if area is not None:
            if y < area.top() + 8:
                y = anchor.y() + anchor.height() + 10
            x = max(area.left() + 8,
                    min(x, area.right() - self.width() - 8))
            y = max(area.top() + 8,
                    min(y, area.bottom() - self.height() - 8))
        self.move(int(x), int(y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus()


class _BubbleLabel(QLabel):
    """自绘圆角底：顶层透明 QLabel 的 QSS 背景不会落像素，只能自己画。"""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#ffe4b6"), 2))
        painter.setBrush(QColor(255, 255, 255, 242))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        painter.end()
        super().paintEvent(event)


_ZWSP = "\u200b"
_BREAK_AT = set(" \t\n，。！？；：、,.!?;:)]}）】」』")


def _soft_break(text: str, inner: int, fm) -> str:
    """给没有断点的长串按可用宽度插零宽断点，既不溢出也不留大片空白。"""
    out, seg, width = [], "", 0
    for ch in text:
        if ch == "\n" or ch in _BREAK_AT or ord(ch) > 0x2E7F:
            if seg:
                out.append(seg)
                seg, width = "", 0
            out.append(ch)
            continue
        w = fm.horizontalAdvance(ch)
        if seg and width + w > inner:
            out.append(seg + _ZWSP)
            seg, width = "", 0
        seg += ch
        width += w
    out.append(seg)
    return "".join(out)


class PetWindow(QWidget):
    # MCP 的 notify 从 stdio 线程进来；用信号排队到 GUI 线程再碰 arbiter。
    mcp_event = pyqtSignal(object)

    def __init__(self, asset: PetAsset, height: int | None,
                 fps: int = 24, blink: bool = True, animate: bool = True,
                 gaze: bool = True, land: bool = True, hair: bool = True,
                 pack=None, item: dict | None = None, mcp: bool = False):
        super().__init__(None,
                         Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("桌宠")

        self.pack = pack              # PetPack：多只时由它统一驱动与碰撞
        self.asset = asset
        # T-M2：只取 item 并加载覆盖层；T-M3：素材分辨率合成一次，四路共用
        self._mouth = self._load_mouth_overlay(item)
        self._render_rgba = (self._mouth.apply(asset.rgba)
                             if self._mouth is not None else asset.rgba)
        # B-4：同族档位一次性读入并在素材分辨率各合成一次；说话期间只换
        # 已预计算的显示帧，不在帧循环里重做 apply（T-M3 的约束继续成立）。
        self._mouth_set, self._mouth_default = self._load_mouth_set(item)
        self._mouth_levels = tuple(self._mouth_set)
        self._mouth_sources = {
            lvl: (self._render_rgba if lvl == self._mouth_default
                  else ov.apply(asset.rgba))
            for lvl, ov in self._mouth_set.items()}
        self._speak_until = 0.0
        self._tts_worker = None
        self._pending_voice_text = ""   # 等音频开始才弹气泡的回复正文
        self._voice_bubble_shown = False
        self._asr_worker = None
        # B-2：smile 走配置期独立覆盖层，不依赖 ExprBank 贴片
        self._smile = self._load_smile_overlay(item)
        # AI 动作生成：joy / sleepy / angry / sad / shy 也走独立覆盖层
        self._expr_overlays = self._load_expr_overlays(item)
        # 整帧重绘的中间帧：只登记，首次取图时一次性烘焙显示帧
        self._expr_frames = self._load_expr_frames(item)
        self.raw_blink = (self._blink_frames_from(self._render_rgba)
                          if (blink and asset.blink_on) else [])
        self.blink_enabled = blink and bool(self.raw_blink)
        self.animate = animate
        self.paused = False
        self.elapsed = 0.0
        self.blink_start: float | None = None
        self.pending_blinks = 0
        self.next_blink = random.uniform(*asset.motion.blink_interval)
        self.drag = None
        self.current: QPixmap | None = None
        self.margin = 32
        self.display_height = 0
        self.initial_height = height or asset.height

        # 交互增强：视线跟随 / 甩动惯性 / 落地回弹
        self.gaze_enabled = gaze and asset.gaze_on
        self.land_enabled = land
        # 头发飘动：只对画过多边形发缕的素材生效
        self.hair_enabled = hair and bool(asset.hair)
        self.hair_field: HairField | None = None
        self.cloth_enabled = hair and bool(asset.cloth)
        self.cloth_field: HairField | None = None
        self.gaze_cache: dict[tuple[int, int], QPixmap] = {}
        # 头发摆动要与眨眼/视线帧合成，这里缓存显示尺寸的 RGBA
        self.gaze_rgba_cache: dict[tuple[int, int], np.ndarray] = {}
        # 摆动帧缓存：只保留上一帧（源帧标识 + 各发缕角度 + 成品）。
        # 角度变化不足 0.4° 时直接复用，避免每帧重采样与 QImage 转换
        self._swing_cache: tuple | None = None
        self.blink_rgba: list[np.ndarray] = []
        self.gaze_vec = [0.0, 0.0]     # 缓动后的虹膜偏移（素材像素）
        self.gaze_max = 3.0
        self.vel = [0.0, 0.0]          # 松手后的速度（像素/秒）
        self.bounce_start: float | None = None
        self.bounce_amp = 0.0
        self._last_global = None
        self._last_t = 0.0
        self._press_global = None
        self._press_moved = False
        # Wayland 下普通客户端的 move() 会被合成器忽略，拖动要交给
        # 系统级移动（startSystemMove），X11 仍走原来的手动拖动（带惯性）
        self._wayland = QGuiApplication.platformName().startswith("wayland")
        self._sys_moving = False
        self._pointer = None          # 最近一次鼠标事件位置（Wayland 用）
        self.setMouseTracking(True)
        # 置顶兜底：桌宠偶尔会被后开的普通窗口盖住（Windows 上最常见）。
        # 定时检查；Windows 只在真的被普通窗口压住时才重新置顶，
        # Linux/xcb 会补发 above 状态并抬升；都不抢焦点。
        self._top_guard = QTimer(self)
        self._top_guard.setInterval(1200)
        self._top_guard.timeout.connect(self._assert_topmost)
        self._top_guard.start()

        # 每帧唯一状态源：blink / expr / gaze / bubble 都由 arbiter.resolve() 决定，
        # 任何地方都不再直接改表情状态（写入一律走 arbiter.request）。
        self.arbiter = Arbiter()
        self._resolved = self.arbiter.resolve()
        self.mcp_event.connect(self._on_mcp_event)
        self._last_bubble = ""
        self.expr_enabled = True       # 随机表情开关（右键菜单「表情」里可关）

        # 待机效果编排（mood × 表情/视线/气泡）；表缺失时退回纯随机表情
        self.director = None
        try:
            from effect_director import EffectDirector
            self.director = EffectDirector.load(
                cfg=getattr(asset, "effects_cfg", None))
        except Exception:
            self.director = None
        self._expr_rgba: dict[str, np.ndarray] = {}
        self._expr_pixmaps: dict[str, QPixmap] = {}
        self._expr_seq_rgba: dict[str, list[np.ndarray]] = {}
        self._expr_seq_pixmaps: dict[str, list[QPixmap]] = {}
        self._expr_seq_holds: dict[str, list[int]] = {}

        # 摆动幅度 / 整体漂移方向：右键菜单可调（幅度 0 = 静止），按窗口实例生效；
        # 多只共享同一 PetAsset 时也不会互相影响，且不写回素材 manifest；
        # 配置按 SKU 分开记忆（motion.json 的 skus[<sku>]）
        self.motion_scale, self.motion_dir = self._load_motion_cfg()
        self._rebuild(self.initial_height)

        # 本机动作桥：右键可列动作，双击按绑定触发；没有配置时完全静默
        self.actions = None
        self._bubble_lbl = None
        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(self._hide_bubble)
        self._token_lbl = None
        self._token_timer = QTimer(self)
        self._token_timer.setSingleShot(True)
        self._token_timer.timeout.connect(self._hide_token_stats)
        try:
            self.actions = ActionBridge.for_asset(
                asset, _ExprPort(self.arbiter, lambda: self.expr_enabled), self)
            self.actions.feedback.connect(self._feedback_bubble)
        except Exception:
            self.actions = None

        # AI 接入（A1）：配置只在窗口创建时读一次；词表在真实产物之上算一次。
        # 关闭时不加载 ExprBank、不创建 worker，保证零网络。
        self._chat_cfg = load_agent_config()
        self.chat_enabled = chat_enabled(self._chat_cfg)
        self.sku = asset.source.parent.name if getattr(asset, "source", None) else ""
        # 人设 / 接口按「SKU + stem」隔离：同一 SKU 里多只桌宠互不串用
        self.stem = (asset.source.stem
                     if getattr(asset, "source", None) else "")
        self.chat_allowed = {"emotion": ["normal"], "action": []}
        self._chat_history: list[dict] = []
        self._chat_worker = None
        self._composer = None              # 「说句话」非模态输入框
        self._chat_streaming = False
        self._chat_buf = ""
        self._chat_active_until = 0.0      # AI 对话窗口：小对话在此期间让路
        self._chat_bubble_text = ""
        self._start_voice_warmup()     # 召唤即在后台加载 TTS，第一条回话不等模型
        self._overlay_hint = None      # 语义提示：只改取图，不改状态名
        if self.chat_enabled or mcp:
            try:
                try:
                    from .expr_state import STATES
                except ImportError:
                    from expr_state import STATES
                has_bank = asset.expr_bank() is not None
                registry = dict(self.actions.registry) if self.actions else {}
                # 对话默认不碰 launch:*：模型看到「打开计算器」会拿它当答案，
                # 而这条动作 confirm=false，会在用户没同意时直接拉起程序。
                chat_cfg = (self._chat_cfg or {}).get("chat") or {}
                if not chat_cfg.get("allow_launch"):
                    registry = {k: v for k, v in registry.items()
                                if not str(k).startswith("launch:")}
                self.chat_allowed = derive_allowed(
                    self.sku,
                    STATES if has_bank else ("normal",),
                    registry,
                    getattr(asset, "effects_cfg", None),
                )
            except Exception:
                self.chat_allowed = {"emotion": ["normal"], "action": []}
            print(f"[chat] SKU={self.sku or '-'} "
                  f"emotion={self.chat_allowed['emotion']} "
                  f"action={self.chat_allowed['action']}")

        self.fps = max(8, fps)
        if pack is None:
            # 单只：自己驱动；多只时由 PetPack 一个定时器统一驱动，
            # 否则每只各自 tick 会导致碰撞在一帧里被重复求解
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(int(1000 / self.fps))
        else:
            pack.add(self)

        self._place_bottom_right()

    # ---------- 尺寸 ----------
    def _rebuild(self, height: int, keep_anchor: bool = False):
        """按新显示高度重建 pixmap；keep_anchor=True 时保持脚底屏幕位置。"""
        scr = QApplication.primaryScreen()
        limit = int(scr.availableGeometry().height() * 0.9) if scr else 1024
        height = max(72, min(limit, int(height)))

        anchor_screen = None
        if keep_anchor and self.isVisible():
            anchor_screen = (self.x() + self.margin + self.ax,
                             self.y() + self.margin + self.ay)

        self.display_height = height
        self.base = to_pixmap(self._render_rgba, height)
        self._expr_rgba.clear()          # 显示尺寸变了，表情帧缓存作废
        self._expr_pixmaps.clear()
        self._expr_seq_rgba.clear()
        self._expr_seq_pixmaps.clear()
        self._expr_seq_holds.clear()
        self._swing_cache = None         # 摆动帧按旧尺寸烘焙，一并作废
        self.blink_pixmaps = [to_pixmap(f, height) for f in self.raw_blink]
        # 头发飘动要按显示尺寸重采样 RGBA，位移场也按显示尺寸烘焙
        self.base_rgba = resize_rgba(self._render_rgba, self.base.height())
        # B-4：各档位显示帧只在这里烘焙；切档时直接取，不重新合成
        self._mouth_frames: dict[str, tuple[np.ndarray, QPixmap]] = {}
        for lvl, src in self._mouth_sources.items():
            f = resize_rgba(src, self.base.height())
            self._mouth_frames[lvl] = (f, to_pixmap(f, self.base.height()))
        # 碰撞用的主体包围盒（不含窗口透明边距）：按不透明像素算，
        # 再留几像素余量覆盖呼吸/摇摆的轻微形变，避免边缘刚好蹭到
        alpha = self.base_rgba[:, :, 3]
        ys, xs = np.nonzero(alpha > 8)
        if len(xs):
            pad = max(3, int(round(self.base.width() * 0.015)))
            self.body_local = (max(0, int(xs.min()) - pad),
                               max(0, int(ys.min()) - pad),
                               min(self.base.width(), int(xs.max()) + 1 + pad),
                               min(self.base.height(), int(ys.max()) + 1 + pad))
        else:
            self.body_local = (0, 0, self.base.width(), self.base.height())
        # 眨眼帧也要有显示尺寸的 RGBA，才能在头发摆动时继续眨眼
        self.blink_rgba = [resize_rgba(f, self.base.height())
                           for f in self.raw_blink]
        # 每两只眼一个眼组：组内同步眨眼，不同组按各自的时间独立眨眼
        self.group_rgba: dict[int, list[np.ndarray]] = {}
        self.group_rects: dict[int, tuple[int, int, int, int]] = {}
        if self.blink_enabled:
            gf = self.asset.group_blink_frames()
            self.group_rgba = {
                gi: [resize_rgba(f, self.base.height()) for f in frames]
                for gi, frames in gf.items()
            }
            s = self.base.height() / float(max(1, self.asset.height))
            # 分组必须与 group_blink_frames() 用同一套 counts，否则组边界会串位
            for gi, eyes in enumerate(group_eyes(
                    self.asset.eyes,
                    blink_group_counts(self.asset.blinks) or None), 1):
                x0, y0, x1, y1 = eye_group_bbox(eyes)
                self.group_rects[gi] = (
                    max(0, int(x0 * s)), max(0, int(y0 * s)),
                    min(self.base.width(), int(x1 * s) + 1),
                    min(self.base.height(), int(y1 * s) + 1))
        self.hair_field = (HairField(self.asset.hair, self.asset.rgba,
                                     self.base.width(), self.base.height(),
                                     **self.asset.hair_params())
                           if self.hair_enabled else None)
        self.cloth_field = (HairField(self.asset.cloth, self.asset.rgba,
                                      self.base.width(), self.base.height(),
                                      **self.asset.hair_params())
                            if self.cloth_enabled else None)
        # 摆动幅度：只作用于本窗口实例，不改共享的 asset.motion，也不写回 manifest
        self._swing_fields = [f for f in (self.hair_field, self.cloth_field)
                              if f is not None]
        self._base_amps = [f.amp for f in self._swing_fields]
        self._apply_motion_scale(self.motion_scale, persist=False)
        self.ax = self.asset.anchor[0] * self.base.width()
        self.ay = self.asset.anchor[1] * self.base.height()
        self.margin = max(20, min(80, height // 8))
        self.resize(self.base.width() + self.margin * 2,
                    self.base.height() + self.margin * 2)
        self.current = self.base
        self.gaze_cache.clear()  # 尺寸变了，视线帧要重新生成
        self.gaze_rgba_cache.clear()
        # 目标偏移幅度要和每只眼实际能挪的量对齐：以前取眼睛尺寸得到 8~9px，
        # 而 L2 按眼白余量最多只有 2~3px，鼠标一离开就先把每个分量夹死，
        # 再拉远也不会变化，看起来就是「离远了不跟」。这里取各眼单方向
        # 可达幅度（limit_x/limit_y 分开算）的最大值；具体某一眼某个方向
        # 超出自己的余量时由 gaze_frame 按方向等比收回。
        limits = [max(g.limit_x, g.limit_y) for _, g in self._gaze_geo_pairs()
                  if g is not None and getattr(g, "enabled", False)]
        if limits:
            self.gaze_max = max(1.0, float(max(limits)))
        else:
            self.gaze_max = 2.0
        self.gaze_vec = [0.0, 0.0]

        if anchor_screen is not None:
            self.move(int(round(anchor_screen[0] - self.margin - self.ax)),
                      int(round(anchor_screen[1] - self.margin - self.ay)))

    def _scale_by(self, factor: float):
        self._rebuild(int(round(self.display_height * factor)), keep_anchor=True)

    # ---------- 位置 ----------
    @staticmethod
    def _ground(g) -> int:
        return g.bottom() - 8

    def _place_bottom_right(self):
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        g = scr.availableGeometry()
        self.move(g.right() - self.width() - 48,
                  self._ground(g) - self.height())

    def closeEvent(self, event):
        """关闭时从同进程宠物组里摘掉，最后一只关掉后停掉共享定时器。"""
        if self._chat_worker is not None:
            self._chat_worker.requestInterruption()
        # 关闭 / 切换桌宠时立刻掐断朗读，不让旧桌宠把剩下的话读完
        self._interrupt_voice()
        if self._composer is not None:
            self._composer.close()
            self._composer = None
        if self._bubble_lbl is not None:
            self._bubble_lbl.close()
            self._bubble_lbl.deleteLater()
            self._bubble_lbl = None
        super().closeEvent(event)
        if self.pack is not None:
            self.pack.remove(self)

    def body_rect(self) -> QRect:
        """手办主体在屏幕上的包围盒（不带窗口的透明边距）。"""
        x0, y0, x1, y1 = self.body_local
        m = self.margin
        return QRect(self.x() + m + x0, self.y() + m + y0, x1 - x0, y1 - y0)

    def body_width(self) -> int:
        return self.body_local[2] - self.body_local[0]

    def moveEvent(self, event):
        super().moveEvent(event)
        lbl = getattr(self, "_bubble_lbl", None)
        if lbl is not None and not lbl.isHidden():
            self._place_bubble()

    def _movable(self) -> bool:
        """拖动中的窗口视为被抓住，只推开别人；暂停的窗口也不主动挪。"""
        return self.drag is None and not self.paused

    def shift(self, dx: float, dy: float):
        """碰撞分离用：直接挪窗口，并夹在屏幕可用区里。"""
        x = self.x() + dx
        y = self.y() + dy
        scr = QApplication.primaryScreen()
        g = scr.availableGeometry() if scr else None
        if g is not None:
            left = g.left() - self.margin
            right = g.right() - self.width() + self.margin
            x = min(max(left, x), max(left, right))
            y = max(g.top(), y)
        self.move(int(round(x)), int(round(y)))

    def showEvent(self, event):
        super().showEvent(event)
        # 只在窗口落到了屏幕外（换显示器 / 分辨率变化）时重新落地；
        # 设置窗口关闭后恢复显示不能把用户拖到过位置的桌宠挪回右下角。
        scr = QApplication.primaryScreen()
        if scr is not None and not scr.availableGeometry().intersects(
                self.frameGeometry()):
            self._place_bottom_right()
        # hide/show（打开设置时藏起桌宠）之后个别平台会丢掉置顶位，
        # 显示完立刻复核一次，不必等 1.2 秒的定时检查。
        QTimer.singleShot(0, self._assert_topmost)

    def _assert_topmost(self):
        """置顶兜底：被普通窗口盖住时把桌宠重新抬回最上层。

        Windows 用 ``win32_keep_topmost`` 判断「置顶位是否丢失 / 上方是否
        压着非置顶窗口」，只有真被盖住才 SetWindowPos，不打断气泡、输入框
        和其他置顶窗口的层级；Linux/xcb 用 ``x11_keep_topmost`` 补发
        ``_NET_WM_STATE_ABOVE`` 再抬升；其余平台退回不抢焦点的 ``raise_()``。
        重新抬升后把这只桌宠自己的气泡 / token / 输入框再抬回来，
        免得它们被宠物本体挡住。
        """
        if not self.isVisible() or self.isMinimized():
            return
        # 右键菜单 / 下拉框 / 模态对话框是临时置顶层：这期间不抢层级，
        # 否则桌宠会被抬到菜单上面，把用户正在点的菜单挡住。
        app = QApplication.instance()
        if app is not None and (app.activePopupWidget() is not None
                                or app.activeModalWidget() is not None):
            return
        if sys.platform == "win32":
            if not win32_keep_topmost(int(self.winId())):
                return
        elif (sys.platform.startswith("linux")
              and QGuiApplication.platformName() == "xcb"
              and x11_keep_topmost(int(self.winId()))):
            pass
        else:
            self.raise_()
        for w in (getattr(self, "_bubble_lbl", None),
                  getattr(self, "_token_lbl", None),
                  getattr(self, "_composer", None)):
            try:
                if w is not None and w.isVisible():
                    w.raise_()
            except RuntimeError:      # 弹层已经销毁（WA_DeleteOnClose）
                continue

    # ---------- 动画 ----------
    def tick(self):
        dt = 1.0 / self.fps
        now_ms = time.monotonic() * 1000.0
        if not self.paused:
            self.elapsed += dt
            self._step_physics(dt)
            self._update_state(now_ms)
            self._update_gaze(dt)
            self._update_hair(dt)
        self.current = self._pick_frame()
        self.update()

    def _update_state(self, now_ms: float):
        """每帧唯一的状态写入点：时间轴相位 + 待机候选，全部经 arbiter。

        相位只由 `timeline_phase()` 产出后喂 `set_timeline_blink()`；
        待机效果只产 `request()`，不直接改表情状态。
        """
        items = [{"t": b.t * 1000.0, "hold": b.hold * 1000.0,
                  "half": b.half} for b in (self.asset.blinks or [])]
        phase, _ = timeline_phase(self.elapsed * 1000.0,
                                  self.asset.blink_cycle * 1000.0, items,
                                  half_enabled=True)
        self.arbiter.set_timeline_blink(phase, now_ms=now_ms)

        eff = (self.director.tick()
               if self.expr_enabled and self.director is not None else None)
        if eff is not None:
            self.arbiter.request("idle", "expr", eff.get("expr", "normal"),
                                 eff.get("hold_ms"), now_ms)
            # AI 对话等待 / 展示 / 说话期间屏蔽 idle→bubble：
            # 随机小对话优先级低于 AI 对话，不能顶掉聊天气泡。
            if eff.get("bubble") and not self._chat_busy():
                self.arbiter.request("idle", "bubble", eff["bubble"],
                                     eff.get("hold_ms"), now_ms)
            g = self.director.gaze_at(time.monotonic())
            if g is not None:
                self.arbiter.request(
                    "idle", "gaze",
                    (g[0] * self.gaze_max, g[1] * self.gaze_max * 0.7),
                    eff.get("hold_ms"), now_ms)

        self._resolved = self.arbiter.resolve(now_ms)
        bub = self._resolved.get("bubble")
        if bub and bub != self._last_bubble:
            self._last_bubble = bub
            hold = 6000 if bub == self._chat_bubble_text else 2000
            self._bubble(bub, hold_ms=hold)
        elif not bub:
            # 气泡过期后清掉去重标记：否则同一句回复第二次不会显示
            self._last_bubble = ""

    def _timeline_blinks(self, t: float) -> dict[int, int]:
        """按眼组返回当前该显示的相位：{组号: 0 半闭 / 1 全闭}。

        相位统一由 `blink_phases()`（内部走 `arbiter.timeline_phase()`）计算：
        `half:false` 整段全闭；`half:true` 才在前半段出半闭，`dt == hold/2`
        归全闭。
        """
        return blink_phases(self.asset.blinks, self.asset.blink_cycle, t)

    def _manual_blink_index(self) -> int | None:
        """手动/点击/随机眨眼的状态机；时间轴模式下只保留点击连眨。"""
        if not self.blink_enabled or self.paused or not self.blink_rgba:
            return None
        t = self.elapsed
        if self.blink_start is not None:
            dt = t - self.blink_start
            if dt < 0.07:
                return 0
            if dt < 0.15:
                return len(self.blink_rgba) - 1
            self.blink_start = None
            if self.pending_blinks > 0:  # 点击时的连眨
                self.pending_blinks -= 1
                self.blink_start = t
                return 0
            if not self.asset.blinks:
                lo, hi = self.asset.motion.blink_interval
                self.next_blink = t + random.uniform(lo, hi)
            return None
        if self.asset.blinks:      # 时间轴模式不再随机眨眼
            return None
        if t >= self.next_blink:
            self.blink_start = t
            return 0
        return None

    def _compose_group_blink(self, active: dict[int, int]) -> QPixmap:
        """把各组正在眨眼的眼皮贴回基础帧；各组只改自己眼睛的包围盒。

        前段帧的取法：`half:true` 的组用 `ExprBank` 的遮挡式整帧（按包围盒裁剪），
        其余组仍用 `make_blink_frames` 的 0.55 遮挡过渡帧——默认观感不变。
        全闭固定取最后一帧（cover=1.0）。
        """
        front: dict[int, np.ndarray] = {}
        if 0 in active.values() and self.asset.expr_bank() is not None:
            half_groups = {b.group_no for b in self.asset.blinks if b.half}
            if any(gi in half_groups for gi, ph in active.items() if ph == 0):
                half = self._expr_frame('half')[0]
                front = {gi: half for gi, ph in active.items()
                         if ph == 0 and gi in half_groups}
        out = compose_group_blink(self.base_rgba, active, self.group_rgba,
                                  self.group_rects, front)
        return QPixmap.fromImage(to_qimage(out))

    def _pick_frame(self) -> QPixmap:
        """先选源帧（点击眨眼 -> 分组眨眼 -> 视线 -> 基础），再叠加头发摆动。

        头发是常驻的微动，不能像以前那样抢占整帧，否则眨眼和视线跟随
        会被永久压住。
        """
        bi = self._manual_blink_index()
        if bi is not None and bi < len(self.blink_rgba):
            src, pm = self.blink_rgba[bi], self.blink_pixmaps[bi]
            key = ("blink", bi)
        else:
            active = (self._timeline_blinks(self.elapsed)
                      if self.blink_enabled and not self.paused else {})
            if active:
                src, pm = self.base_rgba, self._compose_group_blink(active)
                key = ("gblink", tuple(sorted(active.items())))
            elif self._mouth_speaking():
                level = self._speech_mouth_level()
                src, pm = self._mouth_frames[level]
                key = ("mouth", level)
            elif self._expr_active():
                state = self._resolved.get("expr") or "normal"
                src, pm = self._expr_frame(state)
                key = ("expr", state)
            elif self.gaze_enabled and self._gaze_eyes():
                gx, gy = int(round(self.gaze_vec[0])), int(round(self.gaze_vec[1]))
                if gx or gy:
                    src, pm = self._gaze_rgba(gx, gy), self._gaze_pixmap(gx, gy)
                    key = ("gaze", gx, gy)
                else:
                    src, pm, key = self.base_rgba, self.base, ("base",)
            else:
                src, pm, key = self.base_rgba, self.base, ("base",)
        if self._hair_active():
            return self._hair_pixmap(src, key)
        return pm

    # ---------- 表情差分（半眼 / 惊讶 / 单侧眨眼） ----------
    def _mouth_speaking(self) -> bool:
        """说话中且至少两档可切；音频会话在场时只认播放进度。

        两套驱动不同时生效：注册了 ``playback_gate`` 就完全关闭按文本 chunk
        估算的 ``_speak_until`` 回退，避免同一张嘴被两处改。
        """
        if self.paused:
            return False
        gate = self._playback_gate()
        if gate is not None:
            return bool(self._mouth_levels) and gate.audio_active()
        busy = (self._tts_worker is not None
                or time.monotonic() < self._speak_until)
        return should_cycle(self._mouth_levels, busy)

    @staticmethod
    def _playback_gate():
        """当前进程注册的串行播放门禁；没有则返回 None（走文本回退）。"""
        try:
            from .playback_gate import active_gate
        except ImportError:
            from playback_gate import active_gate
        return active_gate()

    def _speech_mouth_level(self) -> str:
        """音频在场按 ``<mark>`` / 进度取档；否则按文本估算循环。"""
        gate = self._playback_gate()
        if gate is not None:
            level = gate.mouth_level(self._mouth_levels)
            if level in self._mouth_frames:
                return level
        return cycle_level(self._mouth_levels, self.elapsed)

    def _expr_active(self) -> bool:
        """当前是否该显示表情贴片（normal 一律走原路径，保证零重影）。"""
        return (not self.paused and self.expr_enabled
                and (self._resolved.get("expr") or "normal") != "normal"
                and (self.asset.expr_bank() is not None
                     or bool(self._expr_overlays)
                     or bool(self._expr_frames)))

    def _overlay_key_for(self, state: str) -> str:
        """按基态绑定挑覆盖层键；同基态多张时按固定优先级取第一张。

        覆盖层键不是 STATES，只决定取哪张图：joy/shy → smile，
        sleepy/sad → half，angry → surprise。mood_hint 命中候选时优先，
        但 hint 只改变取图，不改变请求的状态名。
        """
        candidates = _OVERLAY_FOR_STATE.get(state, ())
        hint = getattr(self, "_overlay_hint", None)
        if hint in candidates and hint in self._expr_overlays:
            return hint
        for key in candidates:
            if key in self._expr_overlays:
                return key
        return state

    def _set_overlay_hint(self, hint) -> None:
        """记录语义提示（closed key）；换 hint 时作废表情帧缓存。"""
        hint = hint if hint in _OVERLAY_KEYS else None
        if hint == getattr(self, "_overlay_hint", None):
            return
        self._overlay_hint = hint
        self._expr_rgba.clear()
        self._expr_pixmaps.clear()
        self._expr_seq_rgba.clear()
        self._expr_seq_pixmaps.clear()
        self._expr_seq_holds.clear()

    def _expr_frame(self, state: str) -> tuple[np.ndarray, QPixmap]:
        """取该状态的显示尺寸帧；第一次用到才按显示高度重采样并缓存。

        全闭眼只有一份实现：'blink' 统一取 `make_blink_frames` 的 cover=1.0 帧
        （与时间轴 frames[-1] 逐像素相同），不再走 ExprBank 的 blink 贴片。
        预览端（ui_app）仍是另一套，留到 T6 收。
        """
        if state in self._expr_frames:
            return self._expr_seq_frame(state)
        if state not in self._expr_pixmaps:
            # joy/sleepy/angry/sad/shy 不注册 STATES，只挂到已有状态上；
            # 有覆盖层时优先；缺覆盖层则降级到基态（否则 apply 未知键 = no-op）。
            overlay_key = self._overlay_key_for(state)
            render_state = state
            if overlay_key == state:
                render_state = fallback_state(state, self._smile is not None) \
                    or state
            if state == "blink":
                frames = self.raw_blink or self._blink_frames_from(self._render_rgba)
                base = frames[-1] if frames else self._render_rgba
            elif overlay_key in self._expr_overlays:
                base = self._expr_overlays[overlay_key].apply(self._render_rgba)
            elif render_state == "smile" and self._smile is not None:
                base = self._smile.apply(self._render_rgba)
            elif self.asset.expr_bank() is not None:
                base = self.asset.expr_bank().apply(self._render_rgba,
                                                    render_state)
            else:
                base = self._render_rgba
            # 贴片是在素材分辨率上烘焙的，先在原尺寸合成再缩到显示高度
            f = resize_rgba(base, self.base.height())
            self._expr_rgba[state] = f
            self._expr_pixmaps[state] = to_pixmap(f, self.base.height())
        return self._expr_rgba[state], self._expr_pixmaps[state]

    def _gaze_eyes(self) -> list:
        """参与视线跟随的眼睛。

        手工框的眼全部参与（用户自己确认过）；自动检测的逐只过滤掉尺寸
        明显不像眼睛的框——以前要求所有框都合理，多眼组里只要有一个小框
        就把整只宠物的视线跟随关掉了。
        """
        return [e for e, _ in self._gaze_geo_pairs()]

    def _gaze_geo_pairs(self) -> list:
        """(眼睛, 几何) 配对；两个列表必须用同一套过滤，否则几何会串位。

        几何是按 asset.eyes 全量算的；自动检测时部分框会被尺寸过滤掉，
        直接 zip 全量 geos 就会把 A 眼的几何套到 B 眼上。
        """
        geos = self.asset.gaze_geos()
        if self.asset.eyes_trusted:
            return list(zip(self.asset.eyes, geos))
        w, h = self.asset.width, self.asset.height
        # 0.12 这个上限太紧：Q 版大眼的框半径本来就有 0.12~0.15 倍图宽，
        # 被误杀后那只眼就完全不跟视线（左眼不动就是这么来的）。放宽到
        # 0.16 只留下真正离谱的框（整颗脑袋那种，0.18 以上）。
        return [(e, g) for e, g in zip(self.asset.eyes, geos)
                if g is not None
                and 0.01 * w <= e.rx <= 0.16 * w
                and 0.01 * h <= e.ry <= 0.18 * h]

    def _pointer_xy(self) -> tuple[int, int]:
        """全局光标位置：只在这里归一化，gaze 与交互共用同一份读数。

        Wayland 不向普通窗口暴露全局光标位置，用窗口内最近一次鼠标事件。
        """
        cur = (self._pointer if self._wayland and self._pointer is not None
               else QCursor.pos())
        return cur.x(), cur.y()

    def _gaze_target(self) -> tuple[float, float]:
        """鼠标方向 -> 目标偏移（素材像素）。

        距离用 smoothstep 缓入，而不是一过死区就直接给满偏移，
        这样鼠标缓慢移动时虹膜也是缓慢跟着走。
        """
        eyes = self._gaze_eyes()
        if not self.gaze_enabled or not eyes:
            return 0.0, 0.0
        px, py = self._pointer_xy()
        s = self.display_height / max(1, self.asset.height)
        m = self.margin
        ex = sum(e.cx for e in eyes) / len(eyes)
        ey = sum(e.cy for e in eyes) / len(eyes)
        dx = px - (ex * s + m + self.x())
        dy = py - (ey * s + m + self.y())
        mag = math.hypot(dx, dy)
        dead = max(14.0, self.display_height * 0.03)
        if mag <= dead:
            return 0.0, 0.0
        # 眼睛能挪的像素本来就少（1~5px），用「固定缓入距离 + smoothstep」
        # 会把近处压成几乎不动、远处早早顶到饱和，看起来就是「离远了不跟」。
        # 改用指数缓入：整屏范围内都保持单调变化，越远越偏，方向始终指向光标。
        scale = max(110.0, self.display_height * 0.45)
        t = 1.0 - math.exp(-(mag - dead) / scale)
        return ((dx / mag) * t * self.gaze_max,
                (dy / mag) * t * self.gaze_max * 0.7)

    def _update_gaze(self, dt: float):
        """把虹膜偏移按一阶缓动逼近目标，避免一帧内从 0 跳到最大偏移。

        目标来源：arbiter.resolve()['gaze']（效果编排的「瞥一眼」）优先，
        否则用鼠标方向。两者共用 `_pointer_xy()` 的同一份归一化读数。
        """
        ov = self._resolved.get("gaze") or (0.0, 0.0)
        if ov[0] or ov[1]:
            tx, ty = float(ov[0]), float(ov[1])
        else:
            tx, ty = self._gaze_target()
        a = 1.0 - math.exp(-dt / 0.18)       # 时间常数 0.18s
        self.gaze_vec[0] += (tx - self.gaze_vec[0]) * a
        self.gaze_vec[1] += (ty - self.gaze_vec[1]) * a
        for i in (0, 1):
            if abs(self.gaze_vec[i]) < 0.06:
                self.gaze_vec[i] = 0.0

    # ---------- 头发飘动 ----------
    def _hair_active(self) -> bool:
        return (not self.paused
                and ((self.hair_enabled and self.hair_field is not None
                      and self.hair_field.ready)
                     or (self.cloth_enabled and self.cloth_field is not None
                         and self.cloth_field.ready)))

    def _update_hair(self, dt: float):
        """头发 / 衣服都是被动二阶系统：被拖拽速度、身体摇摆和落地冲击带着甩。

        平时由低频微风驱动，所以不发呆也有轻微摆动；拖得越猛，末端滞后越明显。
        """
        if self.paused:
            return
        fields = [f for f in (self.hair_field, self.cloth_field)
                  if f is not None and f.ready]
        if not fields:
            return
        if self.drag is not None and time.monotonic() - self._last_t > 0.08:
            k = math.exp(-dt / 0.12)
            self.vel[0] *= k
            self.vel[1] *= k
        tilt = 0.0
        if self.animate:
            tilt = self._sway_angle()
        for f in fields:
            f.step(dt, self.vel[0], tilt)

    def _hair_pixmap(self, rgba: np.ndarray, key: tuple) -> QPixmap:
        """在传入的源帧上绕发根旋转发缕；眨眼/视线帧不会被头发盖掉。

        头发与衣服合并成一次重采样（swing_all），再按「源帧 + 角度变化量」缓存。
        角度变化不足 0.4° 就复用上一帧成品，微风时约八成帧不必重算。
        """
        fields = [f for f in (self.hair_field, self.cloth_field)
                  if f is not None and f.ready]
        angles = tuple(s.angle for f in fields for s in f.items)
        c = self._swing_cache
        if (c is not None and c[0] == key and len(c[1]) == len(angles)
                and max((abs(a - b) for a, b in zip(angles, c[1])), default=0.0) < 0.4):
            return c[2]
        pm = to_pixmap(swing_all(fields, rgba), None)
        self._swing_cache = (key, angles, pm)
        return pm

    # ---------- 摆动幅度 / 整体漂移方向 ----------
    @staticmethod
    def _motion_cfg() -> Path:
        """幅度设置的落盘位置（跟着 XDG_CONFIG_HOME 走）。"""
        return motion_cfg_path()

    def _sku_key(self) -> str:
        """按素材所在目录名当 SKU（assets/<sku>/<stem>.png）；拿不到就用 default。"""
        src = getattr(self.asset, "source", None)
        if src is not None:
            try:
                p = Path(src)
                return p.parent.name or p.stem or "default"
            except (TypeError, ValueError):
                pass
        return "default"

    def _blink_frames_from(self, rgba: np.ndarray) -> list[np.ndarray]:
        """与 `PetAsset.blink_frames()` 同口径，但用传入的素材分辨率帧。"""
        idx = self.asset.active_eyes
        eyes = self.asset.eyes if idx is None else [
            self.asset.eyes[i] for i in idx if 0 <= i < len(self.asset.eyes)]
        return make_blink_frames(rgba, eyes) if eyes else []

    def _load_mouth_overlay(self, item: dict | None):
        """T-M2：取 manifest item 并只读加载嘴型覆盖层；不在这里合成。

        - 传了 item 就直接用（调用方来自 resolve_asset 的复用路径）；
        - 没传则用 read_manifest() 重读，按 stem 精确匹配，命中多条跳过并 warn；
        - 读不到 / 无匹配 / 无 mouth_dir 一律返回 None，基础帧零变化。
        """
        src = self.asset.source
        if src is None:
            return None
        src = Path(src)
        if not isinstance(item, dict):
            man = src.parent / "manifest.json"
            if not man.is_file():
                return None
            try:
                data = read_manifest(man)
            except Exception:
                return None
            hits, via_files = match_items(data.get("items") or [], src)
            if len(hits) > 1:
                key = (str(man), src.stem, "dup", len(hits))
                if key not in _MOUTH_WARNED:
                    _MOUTH_WARNED.add(key)
                    print(f"[mouth] {man.name}: stem={src.stem} 命中 "
                          f"{len(hits)} 条，跳过", file=sys.stderr)
                return None
            if not hits:
                return None
            if via_files:
                warn_files_fallback(man, src.stem, src.name)
            item = hits[0]
        name = mouth_name(item, src.stem)
        if not name:
            return None
        return MouthOverlay.load(src.parent, name, self.asset.rgba.shape[:2])

    def _load_mouth_set(self, item: dict | None):
        """B-4：按 `mouth_dir` 命名约定加载同族档位；不符合约定返回空。

        与 `_load_mouth_overlay` 共用 item 解析规则；缺档静默、越界/损坏
        仍由 `MouthOverlay.load()` 守卫，不在这里拼路径绕过。
        """
        src = self.asset.source
        if src is None:
            return {}, None
        item = self._resolve_item(item)
        if not isinstance(item, dict):
            return {}, None
        name = mouth_name(item, Path(src).stem)
        if not name:
            return {}, None
        return load_mouth_set(Path(src).parent, name,
                              self.asset.rgba.shape[:2])

    def _resolve_item(self, item: dict | None) -> dict | None:
        """item 优先；否则按 source 在 manifest 里唯一匹配；不唯一 / 失败返回 None。"""
        if isinstance(item, dict):
            return item
        src = self.asset.source
        if src is None:
            return None
        src = Path(src)
        man = src.parent / "manifest.json"
        if not man.is_file():
            return None
        try:
            data = read_manifest(man)
        except Exception:
            return None
        hits, _ = match_items(data.get("items") or [], src)
        if len(hits) > 1:
            key = (str(man), src.stem, "overlay-dup", len(hits))
            if key not in _MOUTH_WARNED:
                _MOUTH_WARNED.add(key)
                print(f"[overlay] {man.name}: stem={src.stem} 命中 "
                      f"{len(hits)} 条，跳过", file=sys.stderr)
            return None
        return hits[0] if hits else None

    def _load_smile_overlay(self, item: dict | None):
        """B-2：读 items[].smile_geometry.overlay；失败一律 None（回退原帧）。

        与嘴型覆盖层同一套加载规则（路径守卫 / 尺寸 / 损坏 / 全透明都返回
        None）；产物来自配置期 B-1，不是 ExprBank 贴片。
        """
        src = self.asset.source
        if src is None:
            return None
        item = self._resolve_item(item)
        if not isinstance(item, dict):
            return None
        slot = item.get("smile_geometry")
        if not isinstance(slot, dict):
            return None
        name = slot.get("overlay")
        if not isinstance(name, str) or not name:
            return None
        return MouthOverlay.load(Path(src).parent, name,
                                 self.asset.rgba.shape[:2])

    def _load_expr_overlays(self, item: dict | None) -> dict:
        """AI 动作生成：读 items[].expr_overlays 的 joy / sleepy 覆盖层。

        状态名是封闭白名单；缺覆盖层、文件损坏、尺寸不符一律跳过并回退原帧。
        """
        src = self.asset.source
        if src is None:
            return {}
        item = self._resolve_item(item)
        if not isinstance(item, dict):
            return {}
        slot = item.get("expr_overlays")
        if not isinstance(slot, dict):
            return {}
        out: dict = {}
        for state in ("joy", "sleepy", "angry", "sad", "shy"):
            entry = slot.get(state)
            name = entry.get("overlay") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not name:
                continue
            ov = MouthOverlay.load(Path(src).parent, name,
                                   self.asset.rgba.shape[:2])
            if ov is not None:
                out[state] = ov
        # B-1 配置期微笑几何没有独立状态；没有 joy 覆盖层时用它兜底，
        # 让「生成微笑覆盖层」在运行时真正可见（含 mouth_dir 时不画嘴弧）。
        if "joy" not in out and getattr(self, "_smile", None) is not None:
            out["joy"] = self._smile
        return out

    def _load_expr_frames(self, item: dict | None) -> dict:
        """读 items[].expr_frames 的中间帧；只认文件名，越界 / 缺帧整状态跳过。"""
        src = self.asset.source
        if src is None:
            return {}
        item = self._resolve_item(item)
        if not isinstance(item, dict):
            return {}
        slot = item.get("expr_frames")
        if not isinstance(slot, dict):
            return {}
        out: dict = {}
        for state, frames in slot.items():
            if not isinstance(frames, list) or not frames:
                continue
            loaded = []
            for f in frames[:8]:
                name = f.get("file") if isinstance(f, dict) else None
                if not isinstance(name, str) or not name:
                    loaded = []
                    break
                ov = MouthOverlay.load(Path(src).parent, name,
                                       self.asset.rgba.shape[:2])
                if ov is None:
                    loaded = []
                    break
                hold = f.get("hold_ms", 120)
                if not isinstance(hold, int) or isinstance(hold, bool):
                    hold = 120
                loaded.append((ov, max(16, min(2000, hold))))
            if loaded:
                out[state] = loaded
        return out

    def _expr_seq_frame(self, state: str) -> tuple[np.ndarray, QPixmap]:
        """按 hold_ms 在已烘焙的帧之间切索引；首次取图时一次性合成。"""
        if state not in self._expr_seq_pixmaps:
            rgba, pms, holds = [], [], []
            for ov, hold in self._expr_frames[state]:
                base = ov.apply(self._render_rgba)
                f = resize_rgba(base, self.base.height())
                rgba.append(f)
                pms.append(to_pixmap(f, self.base.height()))
                holds.append(hold)
            self._expr_seq_rgba[state] = rgba
            self._expr_seq_pixmaps[state] = pms
            self._expr_seq_holds[state] = holds
        rgba = self._expr_seq_rgba[state]
        pms = self._expr_seq_pixmaps[state]
        holds = self._expr_seq_holds[state]
        total = sum(holds)
        t = int(self.elapsed * 1000) % total
        acc = 0
        for i, h in enumerate(holds):
            acc += h
            if t < acc:
                return rgba[i], pms[i]
        return rgba[-1], pms[-1]

    def _load_motion_cfg(self) -> tuple[float, float | None]:
        """读当前 SKU 上次选的幅度倍数与漂移方向；旧扁平配置读时降级、不写回。

        方向用屏幕角度记：0=右、90=上、180=左、270=下；None = 不额外整体移动。
        """
        return load_motion(self._motion_cfg(), self._sku_key())

    def _save_motion_cfg(self):
        try:
            save_motion(self._motion_cfg(), self._sku_key(),
                        self.motion_scale, self.motion_dir)
        except OSError:
            pass

    def _apply_motion_scale(self, scale: float, persist: bool = True):
        """套用幅度倍数：整体摇摆与头发/衣服摆动同步缩放，0 = 完全静止。

        `_base_amps` 是本次重建时的原始幅度，反复调档不会累积放大；
        `asset.motion` 保持原值，倍数只在绘制与推进时相乘。
        """
        scale = min(3.0, max(0.0, float(scale)))
        self.motion_scale = scale
        for f, base in zip(self._swing_fields, self._base_amps):
            f.amp = base * scale
        self._swing_cache = None
        if persist:
            self._save_motion_cfg()
        self.update()

    def _set_motion_dir(self, deg: float | None):
        """箭头盘选中的方向：None = 恢复原来的左右摇摆。"""
        self.motion_dir = None if deg is None else float(deg) % 360.0
        self._save_motion_cfg()
        self.update()

    def _sway_angle(self) -> float:
        """身体摇摆角（度）；选了方向就按箭头做投影（上下 → 不倾斜）。"""
        if not (self.animate and not self.paused):
            return 0.0
        a = self.asset.motion.at(self.elapsed)["angle"] * self.motion_scale
        if self.motion_dir is not None:
            a *= math.cos(math.radians(self.motion_dir))
        return a

    def _sway_offset(self) -> tuple[float, float]:
        """沿箭头方向的整体往返位移（屏幕像素）；没选方向时为 (0, 0)。

        幅度跟「摆动幅度」同一倍数：档位调小整体一起变小，0 档完全不动。
        """
        if self.motion_dir is None or not (self.animate and not self.paused):
            return 0.0, 0.0
        amp = max(2.0, self.base.height() * 0.015) * self.motion_scale
        u = math.sin(2 * math.pi * self.elapsed
                     / max(0.6, self.asset.motion.sway_period))
        r = math.radians(self.motion_dir)
        return amp * u * math.cos(r), -amp * u * math.sin(r)

    def _open_dir_pad(self, pos):
        """弹出九宫格方向盘：点箭头即时生效，中间「默认」回到左右摇摆。"""
        pad = _DirPad(self.motion_dir, self._set_motion_dir, self)
        pad.adjustSize()
        scr = QApplication.screenAt(pos) or QApplication.primaryScreen()
        target = pos + QPoint(12, 12)
        if scr is not None:
            g = scr.availableGeometry()
            target.setX(min(target.x(), g.right() - pad.width()))
            target.setY(min(target.y(), g.bottom() - pad.height()))
        pad.move(target)
        pad.show()
        self._dir_pad = pad           # 持有引用，避免弹窗被回收

    def _gaze_rgba(self, gx: int, gy: int) -> np.ndarray:
        """显示尺寸的视线帧；与 Pixmap 缓存同一套键。

        形变在素材分辨率上做（眼睛几何只算一次，不会因显示尺寸不同而漂移），
        再按显示高度缩放一次，和基础帧走同一条缩放路径。
        """
        key = (gx, gy)
        arr = self.gaze_rgba_cache.get(key)
        if arr is None:
            pairs = self._gaze_geo_pairs()
            arr = resize_rgba(
                gaze_frame(self._render_rgba, [e for e, _ in pairs], gx, gy,
                           geos=[g for _, g in pairs]),
                self.base.height())
            if len(self.gaze_rgba_cache) >= 16:
                self.gaze_rgba_cache.pop(next(iter(self.gaze_rgba_cache)))
            self.gaze_rgba_cache[key] = arr
        return arr

    def _gaze_pixmap(self, gx: int, gy: int) -> QPixmap:
        key = (gx, gy)
        pm = self.gaze_cache.get(key)
        if pm is None:
            if gx == 0 and gy == 0:
                pm = self.base
            else:
                # 复用上面的 RGBA，避免同一偏移算两遍形变
                pm = to_pixmap(self._gaze_rgba(gx, gy), None)
            if len(self.gaze_cache) >= 16:
                self.gaze_cache.pop(next(iter(self.gaze_cache)))  # 丢最老的
            self.gaze_cache[key] = pm
        return pm

    # ---------- 物理：甩动惯性 + 落地回弹 ----------
    def _step_physics(self, dt: float):
        if self.drag is not None:
            return
        if self._wayland:
            # Wayland 合成器忽略客户端的 move()：惯性/重力只会让内部坐标空转，
            # 与屏幕上的真实位置错开，下一次拖动算出的位移就全偏了
            self.vel = [0.0, 0.0]
            return
        vx, vy = self.vel
        # 关闭落地回弹 = 原地摆放：松手后不再有任何惯性滑行，
        # 否则轻放时的残余速度仍会把窗口带偏，做不到精确摆放。
        if not self.land_enabled:
            self.vel = [0.0, 0.0]
            return
        vy += 1500.0 * dt          # 重力
        vx *= math.exp(-2.4 * dt)      # 水平阻尼
        x = self.x() + vx * dt
        y = self.y() + vy * dt

        scr = QApplication.primaryScreen()
        g = scr.availableGeometry() if scr else None
        if g is not None:
            left = g.left() - self.margin
            right = g.right() - self.width() + self.margin
            ground = self._ground(g)
            if x < left:
                x, vx = left, -vx * 0.45
            elif x > right:
                x, vx = right, -vx * 0.45
            if y + self.height() >= ground:
                y = ground - self.height()
                if vy > 80:                       # 触地回弹
                    vy = -vy * 0.45
                    self._bounce(0.7)
                else:
                    vy = 0.0
                if abs(vx) < 20:
                    vx = 0.0
            if y < g.top():
                y, vy = g.top(), abs(vy) * 0.3

        self.vel = [vx, vy]
        self.move(int(round(x)), int(round(y)))

    def _bounce(self, amp: float = 1.0):
        if self.paused:  # 暂停时 elapsed 不推进，弹跳会卡在半途
            return
        self.bounce_start = self.elapsed
        self.bounce_amp = amp
        if self.hair_field is not None:
            self.hair_field.kick(7.0 * amp)

    def _bounce_scale(self) -> tuple[float, float]:
        """点击/落地时的挤压-拉伸，绕脚底锚点缩放。"""
        if self.bounce_start is None or self.paused:
            return 1.0, 1.0
        dt = self.elapsed - self.bounce_start
        if dt > 0.7:
            self.bounce_start = None
            return 1.0, 1.0
        w = self.bounce_amp * math.exp(-dt * 5.5) * math.cos(dt * 20.0)
        return 1.0 + 0.12 * w, 1.0 - 0.22 * w

    def paintEvent(self, _event):
        m = self.margin
        scale_y, angle = 1.0, 0.0
        if self.animate and not self.paused:
            scale_y = self.asset.motion.at(self.elapsed)["scale_y"]
            angle = self._sway_angle()
        ox, oy = self._sway_offset()
        sx, sy = self._bounce_scale()

        tr = QTransform()
        # 位移写在最外层：直接按屏幕像素平移整只桌宠，不随缩放/摇摆放大
        tr.translate(ox, oy)
        tr.translate(m + self.ax, m + self.ay)
        tr.scale(sx, scale_y * sy)
        tr.rotate(angle)
        tr.translate(-(m + self.ax), -(m + self.ay))

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setTransform(tr)
        # Source：整帧替换而不是叠加，否则上一帧残留会和当前帧混在一起越积越脏
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawPixmap(QPointF(m, m), self.current)
        painter.end()

    # ---------- 交互 ----------
    def mousePressEvent(self, event):
        if self.director is not None:
            self.director.touch()      # 刚被摸过：待机效果先安静 3 秒
        self.arbiter.touch()           # 仲裁层同样进入 3 秒 idle guard
        if event.button() == Qt.MouseButton.LeftButton:
            gp = event.globalPosition().toPoint()
            self.drag = gp - self.frameGeometry().topLeft()
            self.vel = [0.0, 0.0]
            self._last_global = gp
            self._last_t = time.monotonic()
            self._press_global = gp
            self._press_moved = False
            self._sys_moving = False
            self.pending_blinks = 0
            event.accept()

    def mouseMoveEvent(self, event):
        gp = event.globalPosition().toPoint()
        self._pointer = gp       # Wayland 拿不到全局光标，只能用窗口内事件
        if self.drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            now = time.monotonic()
            dt = max(1e-3, now - self._last_t)
            if self._last_global is not None:
                vx = (gp.x() - self._last_global.x()) / dt
                vy = (gp.y() - self._last_global.y()) / dt
                self.vel[0] = 0.75 * self.vel[0] + 0.25 * vx
                self.vel[1] = 0.75 * self.vel[1] + 0.25 * vy
            self._last_global = gp
            self._last_t = now
            if self._press_global is not None:
                d = gp - self._press_global
                if abs(d.x()) + abs(d.y()) > 6:
                    self._press_moved = True
            if self._wayland:
                # Wayland 不接受客户端自己 move()：越过拖动阈值后交给合成器
                if self._sys_moving:
                    return
                wh = self.windowHandle()
                if wh is not None and wh.startSystemMove():
                    self._sys_moving = True
                    self.drag = None
                    self.vel = [0.0, 0.0]
                    self._last_global = None
                    event.accept()
                    return
            self.move(gp - self.drag)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.drag = None
        moved = self._press_moved
        self._sys_moving = False
        self._press_global = None
        self._last_global = None
        if not moved:
            # 单击：先打断正在朗读的语音并收起气泡（「知道了」），再跳一下
            self._interrupt_voice()
            self._ack_bubble()
            self._bounce(1.0)
            if self.blink_enabled:
                self.blink_start = self.elapsed
                self.pending_blinks = 1
            self.vel = [0.0, 0.0]
        else:
            if self.land_enabled:
                # 松手：保留甩动速度，交给惯性 + 重力
                self.vel[0] = max(-1600.0, min(1600.0, self.vel[0]))
                self.vel[1] = max(-1600.0, min(1600.0, self.vel[1]))
            else:
                # 关闭落地回弹：精确摆放，松手即停，不留惯性位移
                self.vel = [0.0, 0.0]
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._press_moved:      # 拖动误触：两次按下之间动过就不算连击
                return
            aid = self.actions.binding("double_tap") if self.actions else None
            if aid:
                self.actions.dispatch(aid)
            # 没绑动作就什么都不做：暂停/继续在右键菜单里选，不再占用双击
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    # ---------- 动作气泡 ----------
    def _feedback_bubble(self, text: str, state: str = "normal"):
        """动作反馈气泡；AI 对话进行中直接让路，不顶掉聊天气泡。"""
        if self._chat_busy():
            return
        self._bubble(text, state)

    def _bubble(self, text: str, state: str = "normal", hold_ms: int = 2000):
        """桌宠头顶的小气泡：动作反馈 / 聊天流式文本（表情由状态机自己管）。"""
        if not text:
            return
        if self._bubble_lbl is None:
            # 独立置顶小窗：长回复可以换行、加宽，不会被桌宠窗口裁掉。
            lbl = _BubbleLabel(None, Qt.WindowType.Tool
                               | Qt.WindowType.FramelessWindowHint
                               | Qt.WindowType.WindowStaysOnTopHint
                               | Qt.WindowType.WindowDoesNotAcceptFocus)
            lbl.setStyleSheet(
                "QLabel{color:#4a5568;padding:6px 12px;font-size:13px;}")
            lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            lbl.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                             True)
            lbl.setWordWrap(True)
            lbl.hide()
            self._bubble_lbl = lbl
        lbl = self._bubble_lbl
        lbl.ensurePolished()               # 先套上 QSS 的 13px 字号再量
        fm = lbl.fontMetrics()
        pad_x = 24 + 4                     # QSS 左右内边距 + 2px 边框
        ideal = max((fm.horizontalAdvance(line)
                     for line in text.split("\n")) or [0]) + pad_x + 4
        width = int(max(48, min(320, ideal)))
        inner = max(1, width - pad_x)
        shown = _soft_break(text, inner, fm)
        lbl.setText(shown)
        # 高度按换行后的实际行数算，不依赖 heightForWidth（它会沿用上一次
        # 固定尺寸的缓存，长回复之后再说短句，框缩不回去）。
        height = 12 + 4
        for line in shown.split("\n"):
            rect = fm.boundingRect(QRect(0, 0, inner, 100000),
                                   int(Qt.TextFlag.TextWordWrap),
                                   line or " ")
            height += max(fm.height(), rect.height())
        lbl.setFixedSize(width, height)
        self._place_bubble()
        lbl.show()
        lbl.raise_()
        if hold_ms and int(hold_ms) > 0:
            self._bubble_timer.start(max(800, int(hold_ms)))
        else:
            self._bubble_timer.stop()   # 0 = 常驻，等语音结束再收

    def _place_bubble(self):
        """把气泡放到主体上方；顶部放不下就翻到下方，并夹在屏幕内。"""
        lbl = self._bubble_lbl
        if lbl is None:
            return
        body = self.body_rect()
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        x = body.center().x() - lbl.width() // 2
        y = body.top() - lbl.height() - 6
        if area is not None:
            if y < area.top() + 4:
                y = body.bottom() + 6
            x = max(area.left() + 4, min(x, area.right() - lbl.width() - 4))
            y = max(area.top() + 4,
                    min(y, area.bottom() - lbl.height() - 4))
        lbl.move(int(x), int(y))

    def _hide_bubble(self):
        if self._bubble_lbl is not None:
            self._bubble_lbl.hide()

    def _ack_bubble(self):
        """点一下 = 知道了：只本地收起，不回传外部（Q4a 不回传）。"""
        if self._bubble_lbl is None or self._bubble_lbl.isHidden():
            return
        self._hide_bubble()
        self._chat_bubble_text = ""
        self._last_bubble = ""
        self.arbiter.request("interaction", "bubble", "", 0)

    def show_token_stats(self, stats: dict, hold_ms: int = 8000):
        """头顶浮层：只显 TTFT / 前 5s / 全程估算，不露 URL、key、图名。"""
        if not isinstance(stats, dict):
            return
        ttft = max(0, int(stats.get("ttft_ms") or 0))
        first5 = max(0, int(stats.get("first5s") or 0))
        total = max(0, int(stats.get("total") or 0))
        if self._token_lbl is None:
            lbl = QLabel(self)
            lbl.setStyleSheet(
                "QLabel{background:rgba(255,255,255,225);color:#6b7a8c;"
                "border:1px solid #e3ecf9;border-radius:8px;"
                "padding:2px 6px;font-size:10px;}")
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                             True)
            self._token_lbl = lbl
        lbl = self._token_lbl
        head = f"{ttft / 1000:.1f}s" if ttft else "—"
        lbl.setText(f"TTFT {head} · 5s≈{first5} · 总≈{total}（估算）")
        lbl.adjustSize()
        lbl.move(max(0, self.width() - lbl.width() - 4), 2)
        lbl.show()
        lbl.raise_()
        self._token_timer.start(int(hold_ms))

    def _hide_token_stats(self):
        if self._token_lbl is not None:
            self._token_lbl.hide()

    # ---------- 本地 MCP / 办公事件桥（默认关） ----------
    def build_mcp_host(self):
        """stdio 适配层：只注入只读查询与 notify，不暴露任何写盘入口。"""
        try:
            from .mcp_office import OfficeHost
        except ImportError:
            from mcp_office import OfficeHost
        src = getattr(self.asset, "source", None)
        src = Path(src) if src else None
        return OfficeHost(
            allowed=self.chat_allowed, sku=self.sku,
            manifest_path=(src.parent / "manifest.json") if src else None,
            stem=src.stem if src else "",
            notify=self._mcp_notify,
            ask=self._mcp_ask,
            health={"chat_enabled": self.chat_enabled,
                    "voice": {"tts": tts_ready(self._chat_cfg),
                              "asr": asr_ready(self._chat_cfg)}},
        )

    def _mcp_notify(self, text: str, emotion: str, mood_hint):
        """stdio 线程调用：排队到 GUI 线程写 arbiter，2 秒不达即视为未送达。"""
        done, box = threading.Event(), {}
        try:
            self.mcp_event.emit({"text": text, "emotion": emotion,
                                 "mood_hint": mood_hint,
                                 "done": done, "box": box})
        except RuntimeError:
            return False
        done.wait(2.0)
        return bool(box.get("ok"))

    def _mcp_ask(self, question: str, timeout_ms: int) -> dict:
        """stdio 线程同步询问：读最新 agent.json → 人设 prompt → 收集全文。"""
        try:
            from .chat_contract import (build_system_prompt, load_agent_config,
                                        mcp_ask_enabled, resolve_persona)
            from .chat_history_store import append_turn, pet_key
            from .chat_provider import stream_chat
            from .persona_card import guard_reply, persona_block
            from .usage_meter import record_usage
        except ImportError:
            from chat_contract import (build_system_prompt, load_agent_config,
                                       mcp_ask_enabled, resolve_persona)
            from chat_history_store import append_turn, pet_key
            from chat_provider import stream_chat
            from persona_card import guard_reply, persona_block
            from usage_meter import record_usage
        cfg = load_agent_config()
        if not mcp_ask_enabled(cfg):
            return {"ok": False,
                    "error": "ask_pet 未开启：需要 mcp.allow_ask=true"
                             " 且 chat.enabled=true"}
        persona = resolve_persona(cfg, self.sku, self.stem)
        sys_msg = build_system_prompt(
            persona, self.chat_allowed,
            persona_block=persona_block(self.sku, cfg, mode="task",
                                        stem=self.stem))
        messages = [{"role": "user", "content": question}]
        box: dict = {}

        def _run():
            try:
                box["text"] = "".join(
                    t for t in stream_chat(cfg, sys_msg, messages,
                                           sku=self.sku, stem=self.stem) if t)
            except Exception as exc:      # 网络 / 解析错误都回给调用方
                box["error"] = str(exc)

        th = threading.Thread(target=_run, daemon=True)
        th.start()
        th.join(max(1.0, float(timeout_ms) / 1000.0))
        if th.is_alive():
            return {"ok": False, "error": "询问超时，模型暂未返回"}
        if box.get("error"):
            return {"ok": False, "error": box["error"]}
        answer = guard_reply(str(box.get("text") or ""), self.sku, cfg,
                             stem=self.stem).strip()
        if not answer:
            return {"ok": False, "error": "模型没有返回内容"}
        append_turn(pet_key(self.sku, self.stem), question, answer)
        record_usage(cfg, "chat", question, answer)
        self._mcp_notify(answer[:200], "normal", None)
        return {"ok": True, "sku": self.sku, "stem": self.stem,
                "answer": answer}

    def _on_mcp_event(self, item):
        """GUI 线程唯一落点：气泡 + 表情仍只经 arbiter.request。"""
        text = str(item.get("text") or "")[:200]
        emotion = str(item.get("emotion") or "normal")
        self._set_overlay_hint(item.get("mood_hint"))
        expr_ok = self.arbiter.request("interaction", "expr", emotion, 3000)
        bubble_ok = self.arbiter.request("interaction", "bubble", text, 6000)
        if text:
            self._chat_bubble_text = text
        item["box"]["ok"] = bool(text) and bool(expr_ok or bubble_ok)
        item["done"].set()

    def _open_usage_panel(self):
        """用量统计：只读类别累计；默认关时给开启提示。"""
        try:
            from .chat_contract import load_agent_config
            from .usage_meter import ledger_enabled, ledger_lines
        except ImportError:
            from chat_contract import load_agent_config
            from usage_meter import ledger_enabled, ledger_lines
        cfg = load_agent_config()
        lines = ledger_lines()
        if not lines:
            if ledger_enabled(cfg):
                msg = "暂无用量记录；发起一轮对话后再看。"
            else:
                msg = ("用量记录默认关闭。\n"
                       "在 agent.json 设 chat.usage_log=true 后，每轮对话只按"
                       "类别累计。\n记录不含正文 / URL / key / 原图名。")
            QMessageBox.information(self, "用量统计", msg)
            return
        QMessageBox.information(
            self, "用量统计",
            "\n".join(lines) + "\n\n只按类别估算，不含正文 / URL / key / 图名。")

    # ---------- AI 对话（A1） ----------
    def _chat_busy(self) -> bool:
        """AI 对话占用的窗口：请求中 / 气泡展示 / 说话中。

        随机小对话（idle bubble）与动作反馈在此期间一律让路，避免顶掉对话。
        """
        return (self._chat_worker is not None
                or self._tts_worker is not None
                or time.monotonic() < self._chat_active_until
                or time.monotonic() < self._speak_until)

    def _voice_reply_on(self) -> bool:
        """AI 回复是否朗读：``agent.json`` 的 ``chat.voice``，默认关。"""
        chat = self._chat_cfg.get("chat") if isinstance(self._chat_cfg, dict) else {}
        return isinstance(chat, dict) and chat.get("voice") is True

    def _hold_chat_window(self, seconds: float = 6.5):
        """把 AI 对话窗口向后推；与 6s 聊天气泡对齐并留一点余量。"""
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            return
        if seconds > 0:
            self._chat_active_until = max(self._chat_active_until,
                                          time.monotonic() + seconds)

    def _chat_prompt(self):
        if self._chat_worker is not None:
            self._bubble("等我回完这句…", "surprise", 1600)
            return
        if self._composer is not None:
            self._composer.show()
            self._composer.raise_()
            self._composer.activateWindow()
            self._composer.edit.setFocus()
            return
        dlg = ChatComposer()
        dlg.sent.connect(lambda text: self._chat_send(text[:200]))
        dlg.destroyed.connect(self._composer_closed)
        self._composer = dlg
        dlg.show_near(self)

    def _composer_closed(self, *_):
        self._composer = None

    def _pet_label(self) -> str:
        """这张素材在人设里改过的显示名（manifest ``label``）；读不到就用 stem。"""
        try:
            src = getattr(self.asset, "source", None)
            if src is not None:
                mp = Path(src).parent / "manifest.json"
                data = json.loads(mp.read_text(encoding="utf-8"))
                for it in data.get("items") or []:
                    if str(it.get("stem") or "") == self.stem:
                        return str(it.get("label") or self.stem)
        except (OSError, ValueError, TypeError):
            pass
        return str(self.stem or "桌宠")

    def _open_chat_history(self):
        """打开这只桌宠的聊天记录窗口（窗口模块单独放，避免循环导入）。"""
        try:
            from .chat_history_store import pet_key
        except ImportError:
            from chat_history_store import pet_key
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
        key = pet_key(self.sku, self.stem)
        if win is None:
            win = ChatHistoryWindow(self, [key], key,
                                    labels={key: self._pet_label()})
            self._history_win = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _open_memory(self):
        """打开这只桌宠的长期记忆窗口；只操作同一份 0600 文件，不扩状态源。"""
        try:
            from .memory_store import pet_key
        except ImportError:
            from memory_store import pet_key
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
        key = pet_key(self.sku, self.stem)
        if win is None:
            win = MemoryWindow(self, [key], key,
                               labels={key: self._pet_label()})
            self._memory_win = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _chat_send(self, text: str):
        if not self.chat_enabled or self._chat_worker is not None:
            return
        try:
            from .chat_worker import ChatWorker
        except ImportError:
            from chat_worker import ChatWorker
        chat = self._chat_cfg.get("chat") or {}
        try:
            keep = max(0, int(chat.get("history") or 10)) * 2
        except (TypeError, ValueError):
            keep = 20
        history = self._chat_history[-keep:] if keep else []
        # 每次发送重读 agent.json：在桌宠空间改完 SKU 人设无需重启桌宠
        try:
            from .chat_contract import (load_agent_config, model_history,
                                        resolve_persona)
        except ImportError:
            from chat_contract import (load_agent_config, model_history,
                                       resolve_persona)
        # assistant 历史要按模型要求的 JSON 形态回传，纯文本会带坏格式
        messages = model_history(history) + [{"role": "user", "content": text}]
        self._chat_cfg = load_agent_config()
        persona = resolve_persona(self._chat_cfg, self.sku, self.stem)
        try:
            from .memory_store import load_memory, memory_lines, pet_key
        except ImportError:
            from memory_store import load_memory, memory_lines, pet_key
        memories = memory_lines(load_memory(pet_key(self.sku, self.stem)))
        self._chat_user_text = text
        self._chat_buf = ""
        self._chat_streaming = False
        w = ChatWorker(self._chat_cfg, persona, self.chat_allowed, messages,
                       sku=self.sku, stem=self.stem, memories=memories)
        w.chunk.connect(self._chat_on_chunk)
        w.done.connect(self._chat_on_done)
        w.failed.connect(self._chat_on_failed)
        w.finished.connect(self._chat_on_finished)
        w.finished.connect(w.deleteLater)
        self._chat_worker = w
        w.start()

    def _chat_on_chunk(self, token: str):
        if not token:
            return
        self._chat_streaming = True
        self._chat_buf += token
        self._hold_chat_window()
        self._mark_speaking(0.8)
        # 流式内容是 JSON 原文，只把 text 字段的已到达部分冒进气泡
        if self._voice_reply_on():
            # 语音模式：文字先出（气泡常驻到朗读结束），音频在后台按句合成，
            # 不让合成那几秒看起来像卡死
            text = partial_text(self._chat_buf)
            if text:
                self._bubble(text[:bubble_chars(self._chat_cfg)], hold_ms=0)
            return
        text = partial_text(self._chat_buf) or "…"
        # 从头显示、按 bubble_chars 截断；用尾部切片会让前面的字不断被顶掉。
        self._bubble(text[:bubble_chars(self._chat_cfg)], hold_ms=2000)

    def _chat_on_done(self, reply: dict):
        r = reply if isinstance(reply, dict) else {}
        text = str(r.get("text") or "")
        emotion = str(r.get("emotion") or "normal")
        self._set_overlay_hint(r.get("mood_hint"))
        self.arbiter.request("interaction", "expr", emotion, 3000)
        if text:
            self._pending_voice_text = text
            self._voice_bubble_shown = False
            if not (self._voice_reply_on() and self._start_speak(text)):
                # 语音关 / 没装好 / 没有音色：照旧直接弹文字气泡
                self._pending_voice_text = ""
                self._show_reply_bubble(text)
        self._chat_streaming = False
        action = str(r.get("action") or "none")
        if action != "none" and self.actions is not None:
            self.actions.dispatch(action)
        if text:
            self._chat_history.extend([
                {"role": "user", "content": getattr(self, "_chat_user_text", "")},
                {"role": "assistant", "content": text},
            ])
            chat = self._chat_cfg.get("chat") or {}
            try:
                keep = max(0, int(chat.get("history") or 10)) * 2
            except (TypeError, ValueError):
                keep = 20
            if keep and len(self._chat_history) > keep:
                self._chat_history = self._chat_history[-keep:]
        if text:
            self._mark_speaking(min(12.0, 0.06 * len(text) + 0.6))

    def _show_reply_bubble(self, text: str):
        """把一条回复文字放进气泡；时长按 ``bubble_hold_ms`` 或字数。"""
        chat = self._chat_cfg.get("chat") or {}
        try:
            fixed = int(chat.get("bubble_hold_ms") or 0)
        except (TypeError, ValueError):
            fixed = 0
        # 0 = 按字数自动：短句 3s 起，长回复最多 12s。
        hold = fixed if fixed > 0 else min(
            12000, max(3000, 2000 + 90 * len(text)))
        self.arbiter.request("interaction", "bubble", text, hold)
        self._chat_bubble_text = text
        # 先占住对话窗口，再做动作：动作反馈不能把这句话顶掉
        self._hold_chat_window(hold / 1000.0 + 0.5)

    def _mark_speaking(self, seconds: float):
        """把说话窗口向后推；chunk / done / TTS 都只延长，不提前截断。"""
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            return
        if seconds > 0:
            self._speak_until = max(self._speak_until,
                                    time.monotonic() + seconds)

    def _start_voice_warmup(self):
        """召唤时预热语音：后台拉起常驻子进程并加载该音档所需的模型。

        只做加载，不出声、不生成音频；没开朗读或本机没装好 TTS 时直接跳过。
        """
        if not (self.chat_enabled and self._voice_reply_on()):
            return
        try:
            from .voice_card import load_voice_card
        except ImportError:
            from voice_card import load_voice_card
        card = (load_voice_card(self.sku, stem=getattr(self, "stem", ""))
                if self.sku else None)
        if not card:
            return               # 没有音档就走外部 TTS/无声，不用预热 Qwen
        try:
            from . import tts_adapter
        except ImportError:
            import tts_adapter
        if not tts_adapter.QwenTTSPlayer.available():
            return
        threading.Thread(
            target=tts_adapter.QwenTTSPlayer(card).warm,
            name="pet-tts-warm", daemon=True).start()

    def _start_speak(self, text: str) -> bool:
        """说话放后台线程：优先用这张 SKU 的音档，没音档时回退外部 TTS。

        只有 ``chat.voice=true`` 才会朗读；返回是否真的启动了朗读线程。
        """
        if not self._voice_reply_on() or self._tts_worker is not None:
            return False
        try:
            from .voice_card import load_voice_card
        except ImportError:
            from voice_card import load_voice_card
        card = (load_voice_card(self.sku, stem=getattr(self, "stem", ""))
                if self.sku else None)
        if card is None and not tts_ready(self._chat_cfg):
            return False
        try:
            from .chat_worker import SpeakWorker
        except ImportError:
            from chat_worker import SpeakWorker
        w = SpeakWorker(self._chat_cfg, text, card=card)
        w.started.connect(self._on_speak_started)
        w.done.connect(self._on_speak_done)
        self._tts_worker = w
        _keep_voice_worker(w)
        w.start()
        return True

    def _on_speak_started(self):
        """音频真正开始：这时才弹出回复气泡，并常驻到语音结束。"""
        text = self._pending_voice_text
        if not text:
            return
        self._voice_bubble_shown = True
        self._chat_bubble_text = text
        self._bubble(text, hold_ms=0)

    def _on_speak_done(self, ok: bool):
        worker = self.sender()
        if self._tts_worker is worker or self._tts_worker is None:
            self._tts_worker = None
        text, self._pending_voice_text = self._pending_voice_text, ""
        if not text:
            return                     # 已被左键打断
        if self._voice_bubble_shown:
            if ok:
                QTimer.singleShot(500, self._end_voice_bubble)
            else:
                # 出过声但中途失败：转成普通气泡，别让它 0.5s 就消失
                self._end_voice_bubble()
                self._show_reply_bubble(text)
        else:
            # 没能出声（没装好 / 没播放器）：退回普通文字气泡
            self._show_reply_bubble(text)

    def _end_voice_bubble(self):
        """语音结束 0.5s 后收起回复气泡。"""
        self._voice_bubble_shown = False
        self._chat_bubble_text = ""
        self._last_bubble = ""
        self._arbiter_bubble_clear()

    def _arbiter_bubble_clear(self):
        self.arbiter.request("interaction", "bubble", "", 0)
        self._hide_bubble()

    def _interrupt_voice(self):
        """打断朗读（左键单击 / 关闭窗口）：停掉语音并收起回复气泡。"""
        worker, self._tts_worker = self._tts_worker, None
        if worker is not None:
            try:
                worker.stop()
            except Exception:          # noqa: BLE001 —— 打断失败不影响关框
                pass
        self._pending_voice_text = ""
        self._voice_bubble_shown = False

    # ---------- 语音输入（ASR，默认关） ----------
    def _asr_prompt(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择语音文件", "",
            "音频 (*.wav *.mp3 *.m4a *.flac *.ogg);;所有文件 (*)")
        if path:
            self._asr_start(path)

    def _asr_start(self, path: str):
        """识别走后台线程；结果复用 `_chat_send`，不另开一条发话通道。"""
        if self._asr_worker is not None:
            return
        try:
            from .chat_worker import AsrWorker
        except ImportError:
            from chat_worker import AsrWorker
        w = AsrWorker(self._chat_cfg, path)
        w.done.connect(self._asr_on_done)
        w.finished.connect(self._asr_on_finished)
        self._asr_worker = w
        self._bubble("正在识别…", hold_ms=3000)
        _keep_voice_worker(w)
        w.start()

    def _asr_on_done(self, text: str):
        text = (text or "").strip()
        if text:
            self._chat_send(text[:200])
        else:
            self._bubble("没听清…", hold_ms=1500)

    def _asr_on_finished(self):
        self._asr_worker = None

    def _chat_on_failed(self, reason: str = ""):
        """请求失败：清流式标记，并把原因显示在气泡里（不再静默）。"""
        self._chat_streaming = False
        if reason:
            self._bubble(f"连不上：{reason}"[:80], hold_ms=5000)

    def _chat_on_finished(self):
        self._chat_worker = None

    def wheelEvent(self, event):
        """滚轮调整大小：向上放大、向下缩小，保持脚底位置。"""
        dy = event.angleDelta().y()
        if dy == 0:
            return
        self._scale_by(1.08 if dy > 0 else 0.92)
        event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        # 动作桥注册表里的动作排在最前（没有配置时这里是空的）
        bound = {}
        for label, aid in (self.actions.menu_items() if self.actions else []):
            bound[menu.addAction(label)] = aid
        if bound:
            menu.addSeparator()
        act_asr = None
        if self.chat_enabled:
            act_chat = menu.addAction("AI 对话…")
            act_chat.setToolTip("和这只桌宠说一句话（chat.enabled=true）")
            act_asr = menu.addAction("语音输入…")
            if not asr_ready(self._chat_cfg):
                act_asr.setEnabled(False)
                act_asr.setToolTip(
                    "需要 agent.json 的 voice.enabled=true 且填了 voice.asr")
        else:
            act_chat = menu.addAction("AI 对话…（未启用）")
            act_chat.setEnabled(False)
            act_chat.setToolTip(
                "在编辑器 AI 图标里填模型并勾选「对话」，或改 agent.json")
        act_history = menu.addAction("聊天记录…")
        act_history.setToolTip("查看这只桌宠的本地聊天记录（只读，可清空）")
        act_memory = menu.addAction("长期记忆…")
        act_memory.setToolTip("查看 / 编辑 / 删除这只桌宠的本地长期记忆")
        act_usage = menu.addAction("用量统计…（默认关）")
        act_usage.setToolTip("只显示类别与估算 token；不含正文 / URL / key / 图名")
        menu.addSeparator()

        # 动画相关的开关与参数收进二级菜单，右键菜单只保留一个入口
        sub_anim = menu.addMenu("动画")
        act_pause = sub_anim.addAction("继续动画" if self.paused else "暂停动画")

        # 表情：随机开关 + 手动试一个；缺眼眶 mask 时给出启用提示而不是整项消失
        has_bank = self.asset.expr_bank() is not None
        sub_expr = sub_anim.addMenu("表情")
        act_expr_rand = None
        act_expr_help = None
        expr_try = {}
        if has_bank:
            act_expr_rand = sub_expr.addAction("随机表情（半眼 / 惊讶 / 单侧眨眼）")
            act_expr_rand.setCheckable(True)
            act_expr_rand.setChecked(self.expr_enabled)
            sub_expr.addSeparator()
            for label, st in (("半眼", "half"), ("惊讶", "surprise"),
                              ("左眼眨一下", "wink_l"), ("右眼眨一下", "wink_r")):
                expr_try[sub_expr.addAction(label)] = st
        else:
            hint = sub_expr.addAction("半眼 / 惊讶 / 单侧眨眼（需先标眼眶）")
            hint.setEnabled(False)
            hint.setToolTip("这些表情来自眼眶遮罩；只自动检测眼球位置不足以生成贴片")
            act_expr_help = sub_expr.addAction("如何启用表情…")
        act_blink = None
        if self.raw_blink:
            act_blink = sub_anim.addAction(
                "关闭眨眼" if self.blink_enabled else "开启眨眼")
        act_gaze = sub_anim.addAction(
            "关闭视线跟随" if self.gaze_enabled else "开启视线跟随")
        act_land = sub_anim.addAction(
            "关闭落地回弹" if self.land_enabled else "开启落地回弹")
        act_hair = None
        if self.hair_field is not None and self.hair_field.ready:
            act_hair = sub_anim.addAction(
                "关闭头发飘动" if self.hair_enabled else "开启头发飘动")
        # 摆动幅度：整体摇摆 + 头发/衣服同步缩放，0 档等于完全静止
        motion_actions = {}
        if self.animate or self._swing_fields:
            sub_motion = sub_anim.addMenu("摆动幅度")
            for label, sc in (("静止", 0.0), ("小", 0.5), ("标准", 1.0),
                              ("大", 1.5), ("更大", 2.0), ("夸张", 3.0)):
                a = sub_motion.addAction(label)
                a.setCheckable(True)
                a.setChecked(abs(sc - self.motion_scale) < 1e-6)
                motion_actions[a] = sc
        act_dir = sub_anim.addAction("整体漂移方向…")
        act_dir.setToolTip("整只桌宠沿箭头方向往返平移；是「来回摆的轴」，不是往单侧飘")
        menu.addSeparator()
        act_quit = menu.addAction("关闭桌宠")
        act = menu.exec(event.globalPos())

        if act is not None and act in bound:
            self.actions.dispatch(bound[act])
        elif act is not None and act in expr_try:
            self.arbiter.request("interaction", "expr", expr_try[act], 2500)
        elif act is not None and act == act_expr_rand:
            self.expr_enabled = act_expr_rand.isChecked()
            if not self.expr_enabled:
                self.arbiter.request("interaction", "expr", "normal", 1)
        elif act is not None and act == act_expr_help:
            QMessageBox.information(
                self, "启用表情",
                "半眼 / 惊讶 / 单侧眨眼来自眼眶遮罩，需要先标眼眶：\n\n"
                "1. 打开素材编辑器（python3 desktop_pet/launch.py）\n"
                "2. 选这张图，在「眼睛」面板沿眼眶点一圈\n"
                "3. 保存后重新「生成素材并启动桌宠」\n\n"
                "标完后这只桌宠的表情菜单就会自动出现。")
        elif act is not None and act == act_chat:
            self._chat_prompt()
        elif act == act_history:
            self._open_chat_history()
        elif act == act_memory:
            self._open_memory()
        elif act is not None and act == act_asr:
            self._asr_prompt()
        elif act is not None and act == act_usage:
            self._open_usage_panel()
        elif act == act_pause:
            self.paused = not self.paused
            self.update()
        elif act is not None and act == act_blink:
            self.blink_enabled = not self.blink_enabled
            if not self.blink_enabled:
                self.blink_start = None
        elif act == act_gaze:
            self.gaze_enabled = not self.gaze_enabled
            self.update()
        elif act == act_land:
            self.land_enabled = not self.land_enabled
        elif act is not None and act == act_hair:
            self.hair_enabled = not self.hair_enabled
            self.update()
        elif act is not None and act in motion_actions:
            self._apply_motion_scale(motion_actions[act])
        elif act == act_dir:
            self._open_dir_pad(event.globalPos())
        elif act == act_quit:
            self.close()              # 只关这一只，其他桌宠继续留着


class PetPack:
    """同进程多只桌宠：一个定时器驱动全部，每帧动画做完后再两两碰撞分离。

    碰撞按手办主体（不透明像素包围盒）判断，不按整窗矩形——窗口留了透明
    边距，按窗口算会让两只明明没碰到就互相弹开。接触后沿较小的重叠轴分开：
    左右相挤互相推开并交换一点弹性；从上方砸下来则把上面那只顶回并横向
    带一点速度滑走，不允许站在对方头顶叠罗汉。拖动中的窗口视为被抓住，
    只推开别人，自己不被推开。
    """

    def __init__(self):
        self.windows: list[PetWindow] = []
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.started = False

    def add(self, w: PetWindow):
        w.pack = self
        self.windows.append(w)

    def remove(self, w: PetWindow):
        """关掉一只（比如重新生成后替换旧桌宠），不影响其他桌宠。"""
        if w in self.windows:
            self.windows.remove(w)
        if not self.windows:
            self.timer.stop()
            self.started = False

    def start(self):
        if not self.windows:
            return
        if not self.started:
            self.started = True
            self.place_all()
        # 全部关掉后定时器会停，再启动新宠物时要能重新拉起来
        self.timer.start(int(1000 / max(8, max(w.fps for w in self.windows))))

    def place_new(self, w: PetWindow):
        """运行中再加入一只：贴着现有队伍的空位落地，不挪动已有宠物。"""
        if not self.started or len(self.windows) <= 1:
            return
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        g = scr.availableGeometry()
        others = [x for x in self.windows if x is not w]
        if not others:
            return
        gap = 10
        right = max(others, key=lambda x: x.body_rect().right())
        left = min(others, key=lambda x: x.body_rect().left())
        bw = max(1, w.body_width())
        x = right.body_rect().right() + gap
        if x + bw > g.right() - 16:                     # 右边放不下就放左边
            x = left.body_rect().left() - gap - bw
        if x < g.left() + 16:                           # 两边都放不下就居中落地
            x = g.left() + max(16, int((g.width() - bw) / 2))
        w.move(int(round(x - w.margin - w.body_local[0])), int(self._ground_y(g, w)))
        w.vel = [0.0, 0.0]

    def place_all(self):
        """初始沿地面横向铺开，避免出生就叠在同一个位置。"""
        scr = QApplication.primaryScreen()
        if scr is None or not self.windows:
            return
        g = scr.availableGeometry()
        n = len(self.windows)
        if n == 1:
            self.windows[0]._place_bottom_right()
            return
        gap = 10
        widths = [max(1, w.body_width()) for w in self.windows]
        total = sum(widths) + gap * (n - 1)
        x = g.left() + max(16, int((g.width() - total) / 2))
        for w, bw in zip(self.windows, widths):
            # body_rect() 里加了窗口透明边距 margin，落位也要减掉，
            # 否则每只都会往右偏 margin，刚铺开就互相压上
            w.move(int(round(x - w.margin - w.body_local[0])),
                   int(self._ground_y(g, w)))
            w.vel = [0.0, 0.0]
            x += bw + gap

    @staticmethod
    def _ground_y(g, w: PetWindow) -> int:
        return PetWindow._ground(g) - w.height()

    def tick(self):
        # 只驱动可见窗口，但不要把隐藏的窗口从名单里删掉：
        # 打开设置 / 模态窗时桌宠会被临时隐藏，关掉后还要恢复动画。
        visible = [w for w in self.windows if w.isVisible()]
        if not visible:
            self.timer.stop()
            return
        for w in visible:
            w.tick()
        self.resolve(visible)

    def resolve(self, windows=None):
        wins = [w for w in (self.windows if windows is None else windows)
                if w.isVisible()]
        if len(wins) < 2:
            return
        # 原生 Wayland 下合成器不接受客户端定位窗口，碰撞推不动，直接跳过
        if any(w._wayland for w in wins):
            return
        for _ in range(2):          # 两轮，三只挤在一起时也能分开
            moved = False
            for i in range(len(wins) - 1):
                for j in range(i + 1, len(wins)):
                    moved |= self._pair(wins[i], wins[j])
            if not moved:
                break

    def _pair(self, a: PetWindow, b: PetWindow) -> bool:
        ra, rb = a.body_rect(), b.body_rect()
        if not ra.intersects(rb):
            return False
        ox = min(ra.right(), rb.right()) - max(ra.left(), rb.left()) + 1
        oy = min(ra.bottom(), rb.bottom()) - max(ra.top(), rb.top()) + 1
        if ox <= 0 or oy <= 0:
            return False
        ma, mb = a._movable(), b._movable()
        if not ma and not mb:
            return False
        if ox < oy:
            self._split_x(a, b, ox, ma, mb)
        else:
            self._split_y(a, b, ox, oy)
        return True

    @staticmethod
    def _split_x(a: PetWindow, b: PetWindow, ox: int,
                 ma: bool, mb: bool):
        """左右相撞：沿水平方向分开，并把接近速度换成弹开速度。"""
        ca = a.body_rect().center().x()
        cb = b.body_rect().center().x()
        d = 1 if cb >= ca else -1       # b 在右侧时 d=+1
        push = ox + 1
        if ma and mb:
            a.shift(-d * push * 0.5, 0)
            b.shift(d * push * 0.5, 0)
        elif ma:
            a.shift(-d * push, 0)
        else:
            b.shift(d * push, 0)
        closing = (a.vel[0] - b.vel[0]) * d
        if closing > 30:
            k = min(1200.0, closing * 0.45)
            if ma:
                a.vel[0] = -d * k
            if mb:
                b.vel[0] = d * k

    def _split_y(self, a: PetWindow, b: PetWindow, ox: int, oy: int):
        """上下相压：上面的弹回上方并横向滑走，下面那只只做挤压反馈。"""
        upper, lower = (a, b) if a.body_rect().center().y() <= b.body_rect().center().y() else (b, a)
        mu, ml = upper._movable(), lower._movable()
        ru, rl = upper.body_rect(), lower.body_rect()
        if mu:
            # 抬到对方顶面之上，并给一次向上的弹跳
            upper.shift(0, rl.top() - ru.bottom() - 1)
            upper.vel[1] = -max(140.0, abs(upper.vel[1]) * 0.6)
            # 顺着两只已有的左右偏移方向滑开；完全居中时往屏幕空的一侧滑
            dx = ru.center().x() - rl.center().x()
            if dx == 0:
                scr = QApplication.primaryScreen()
                mid = scr.availableGeometry().center().x() if scr else 0
                dx = 1 if ru.center().x() < mid else -1
            sx = 1 if dx > 0 else -1
            upper.shift(sx * 4, 0)
            upper.vel[0] = sx * 260.0
            upper._bounce(0.5)
            lower._bounce(0.35)
        elif ml:
            # 被拖着的宠物压在别人头上：把下面那只横向推开
            dx = rl.center().x() - ru.center().x()
            sx = 1 if dx >= 0 else -1
            lower.shift(sx * (ox + 2), 0)
            lower.vel[0] = sx * 220.0
            lower._bounce(0.35)


def resolve_asset(path: str | None, sku: str | None, stem: str | None):
    """返回 (图片路径, manifest 条目或 None)。"""
    if path:
        return Path(path), None
    if not sku:
        raise SystemExit("需要 --asset 或 --sku")

    man_path = ROOT / "assets" / sku / "manifest.json"
    folder = man_path.parent
    if not man_path.exists():
        raise SystemExit(f"找不到 manifest：{man_path}")

    # 统一走 read_manifest：group 归一化 + v2 派生视图都在这层完成，
    # 后面的渲染代码照旧读 eyes / blink / eyes_mask 这些键。
    items = read_manifest(man_path).get("items", [])
    if stem:
        hit = [it for it in items if it["stem"] == stem]
        if not hit:
            raise SystemExit(f"{sku} 里没有 stem={stem}")
        item = hit[0]
    else:
        item = items[0]
        print(f"未指定 --stem，使用 {item['stem']}（共 {len(items)} 个可选）")

    name = next((f for f in item.get("files", []) if f.endswith(".png")), None)
    if name is None:
        raise SystemExit(f"{item['stem']} 没有 PNG 产物")
    return folder / name, item


def main():
    ap = argparse.ArgumentParser(description="PyQt6 透明置顶桌宠")
    ap.add_argument("--asset", type=str, default=None, help="直接指定透明 PNG")
    ap.add_argument("--sku", type=str, default=None, help="素材包目录名，如 bgy")
    ap.add_argument("--stem", type=str, default=None, help="素材文件名（不含扩展名）")
    ap.add_argument("--stems", type=str, default=None,
                    help="同一 sku 下多只素材，逗号分隔（与 --count 二选一）")
    ap.add_argument("--count", type=int, default=1,
                    help="同一素材复制几只在屏幕上（默认 1）")
    ap.add_argument("--height", type=int, default=0, help="显示高度（像素），0 用 manifest 值")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--no-blink", action="store_true", help="关闭眨眼（检测不到眼睛时自动关闭）")
    ap.add_argument("--no-anim", action="store_true", help="关闭呼吸与摇摆")
    ap.add_argument("--no-gaze", action="store_true", help="关闭视线跟随")
    ap.add_argument("--no-land", action="store_true", help="关闭落地回弹（松手后原地停住，不再有惯性）")
    ap.add_argument("--mcp-stdio", action="store_true",
                    help="启动本地 MCP stdio 服务（默认关；stdout 只走协议）")
    args = ap.parse_args()

    proto_out = None
    if args.mcp_stdio:
        # stdout 留给协议；所有 print / 警告改走 stderr，避免污染 JSONL
        sys.stdout.flush()
        proto_out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
        os.dup2(2, 1)

    if args.stems and args.count != 1:
        raise SystemExit("--stems 与 --count 只能用一个")
    if args.stems and not args.sku:
        raise SystemExit("--stems 需要配合 --sku 使用")
    count = max(1, min(8, args.count))
    if count != args.count:
        print(f"--count {args.count} 超出范围，按 {count} 只启动")

    if args.stems:
        specs = []
        for stem in (s.strip() for s in args.stems.split(",")):
            if stem:
                specs.append(resolve_asset(None, args.sku, stem))
        if not specs:
            raise SystemExit("--stems 里没有有效的素材名")
    else:
        specs = [resolve_asset(args.asset, args.sku, args.stem)]

    loaded = []
    for png, item in specs:
        eyes = (item or {}).get("eyes")
        mask_names = (item or {}).get("eyes_mask") or []
        asset = PetAsset.load(png, eyes=eyes, blink=(item or {}).get("blink"),
                              eye_masks=[png.parent / n for n in mask_names],
                              eye_level=(item or {}).get("eye_level"),
                              active_eyes=active_eye_indices(item or {}),
                              anim=(item or {}).get("anim"))
        if item:
            a = item.get("anchor") or {}
            asset.anchor = (float(a.get("x", 0.5)), float(a.get("y", 0.99)))
        # 逐素材覆盖待机效果：{enabled:[效果id...], mood:"sleepy"}，缺省回落全局表
        asset.effects_cfg = (item or {}).get("effects")
        height = args.height or (item or {}).get("display_height_px") or 0
        loaded.append((png, eyes, asset, height, item))
    if count > 1:
        loaded = loaded * count          # 同一素材复用，只加载一次

    prefer_xcb()
    app = QApplication(sys.argv)
    pack = PetPack() if len(loaded) > 1 else None
    wins = []
    for png, eyes, asset, height, item in loaded:
        # 逐素材也可以关掉视线（manifest 里 "gaze": false），眨眼不受影响
        gaze_ok = (item or {}).get("gaze", True) is not False
        win = PetWindow(asset, height, fps=args.fps,
                        blink=not args.no_blink, animate=not args.no_anim,
                        gaze=(not args.no_gaze) and gaze_ok,
                        land=not args.no_land, pack=pack,
                        mcp=args.mcp_stdio)
        win.show()
        wins.append((win, png, eyes))
    if pack:
        pack.start()

    win, png, eyes = wins[0]
    print(f"素材 {png.name}  {asset.width}×{asset.height}  显示高度 {win.display_height}px")
    src = "自动检测" if eyes is None else ("手工标注" if eyes else "手工标注·不眨眼")
    print(f"眼睛 {len(asset.eyes)} 个（{src}），"
          f"眨眼帧 {len(win.blink_pixmaps)} 张，"
          f"视线跟随 {'开' if win.gaze_enabled else '关'}，"
          f"落地回弹 {'开' if win.land_enabled else '关'}，"
          f"眨眼时间轴 {'开' if asset.blinks else '关（随机）'}")
    if pack:
        names = "、".join(p.name for _, p, _ in wins)
        print(f"多只桌宠：{len(wins)} 只同屏（{names}），已启用相互碰撞")
        if QGuiApplication.platformName().startswith("wayland"):
            print("[平台] 原生 Wayland 下窗口无法自定位，多只桌宠不会散开也不会碰撞；"
                  "去掉 QT_QPA_PLATFORM=wayland 即可自动改走 XWayland")
    print("左键单击 = 跳一下，拖动甩出 = 惯性+落地回弹，滚轮缩放，双击暂停，右键菜单")
    if args.mcp_stdio and proto_out is not None:
        try:
            from .mcp_stdio import run_stdio
        except ImportError:
            from mcp_stdio import run_stdio
        host = win.build_mcp_host()
        threading.Thread(target=run_stdio,
                         args=(host, sys.stdin, proto_out),
                         daemon=True).start()
        print("[mcp] stdio 服务已启动（默认只读 + propose；无网络 socket）",
              file=sys.stderr)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
