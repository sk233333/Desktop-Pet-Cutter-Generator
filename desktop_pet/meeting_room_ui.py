"""开会场景：左边桌宠围桌，右边添加桌宠 + 提问。

参会者来自「已单独接入 API」的桌宠（1~4 只），每只保持自己的人设；
桌宠名字在上、所用接口名在下。只读展示，不写盘、不自动执行。
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QKeySequence, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog,
                             QFrame, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QTextBrowser,
                             QVBoxLayout, QWidget)

try:
    from .chat_provider import search_host_supported
    from .doc_reader import (DEFAULT_LIMIT, EXCERPT_LIMIT, MAX_FILE_MB, DocError,
                             read_document, select_document_excerpt)
    from .meeting_history_store import (build_session, delete_session,
                                        load_sessions, save_session)
    from .token_limit_ui import TokenLimitPicker
except ImportError:
    from chat_provider import search_host_supported
    from doc_reader import (DEFAULT_LIMIT, EXCERPT_LIMIT, MAX_FILE_MB, DocError,
                            read_document, select_document_excerpt)
    from meeting_history_store import (build_session, delete_session,
                                       load_sessions, save_session)
    from token_limit_ui import TokenLimitPicker

AVATAR_COLORS = ("#e8a87c", "#8fb9d9", "#a9c9a4", "#d9a4c0", "#c9b98f")
MAX_PETS = 4


def _short_stem(stem: str) -> str:
    s = str(stem or "").replace("_pet", "").strip("_")
    return (s[:12] + "…") if len(s) > 12 else (s or "桌宠")


def _asset_pets() -> list[dict]:
    """扫描桌宠空间：每只桌宠的 sku / stem / PNG / manifest label。"""
    try:
        from .user_data import assets_root
    except ImportError:
        from user_data import assets_root
    root = Path(assets_root())
    out: list[dict] = []
    if not root.is_dir():
        return out
    for mp in sorted(root.glob("*/manifest.json")):
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        sku = mp.parent.name
        for it in data.get("items") or []:
            stem = str(it.get("stem") or "")
            png = mp.parent / f"{stem}.png"
            if not stem or not png.exists():
                continue
            out.append({"sku": sku, "stem": stem, "png": png,
                        "label": str(it.get("label") or "")})
    return out


def _api_label(chat: dict, profiles: dict) -> str:
    url = str(chat.get("base_url") or "").rstrip("/")
    model = str(chat.get("model") or "")
    for name, entry in profiles.items():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("base_url") or "").rstrip("/") == url \
                and str(entry.get("model") or "") == model:
            return str(name)
    return model


def load_pets() -> list[dict]:
    """所有桌宠 + 是否已单独接入 API；未接入/缺密钥的不可参会。"""
    try:
        from . import chat_contract as cc
        from .model_profiles import load_profiles
        from .secrets_store import resolve_key
    except ImportError:
        import chat_contract as cc
        from model_profiles import load_profiles
        from secrets_store import resolve_key

    cfg = cc.load_agent_config()
    try:
        profiles = load_profiles()
    except Exception:                         # noqa: BLE001 —— 读不到就当没有
        profiles = {}

    out = []
    for pet in _asset_pets():
        sku, stem = pet["sku"], pet["stem"]
        own = cc.pet_entry(cfg, sku, stem).get("chat")
        chat = dict(own) if isinstance(own, dict) else {}
        explicit = bool(chat.get("base_url")) and bool(chat.get("model"))
        persona = cc.resolve_persona(cfg, sku, stem) or {}

        ready = False
        if explicit:
            probe = dict(cfg)
            probe["chat"] = dict(cfg.get("chat") or {}, **chat)
            try:
                ready = bool(resolve_key(probe))
            except Exception:                 # noqa: BLE001 —— 钥匙串异常当未配置
                ready = False

        name = str(persona.get("name") or "").strip()
        if not name or name == stem:
            name = pet.get("label") or _short_stem(stem)
        out.append({
            **pet,
            "name": name,
            "persona": str(persona.get("persona") or ""),
            "chat": chat,
            "api_name": _api_label(chat, profiles) or "未接入 API",
            "eligible": explicit and ready,
            "reason": "" if explicit and ready else (
                "未接入 API" if not explicit else "缺少密钥"),
        })
    out.sort(key=lambda p: (not p["eligible"], p["name"]))
    return out


def _session_line(session: dict) -> str:
    """历史列表里的一行：时间、问题、主持人、轮数与结束状态。"""
    question = " ".join(str(session.get("question") or "").split())
    if len(question) > 36:
        question = question[:36] + "…"
    rounds = len(session.get("rounds_data") or [])
    if session.get("stopped"):
        tail = "已停止"
    elif session.get("converged"):
        tail = "达成共识"
    else:
        tail = "已完成"
    stamp = str(session.get("at") or "").replace("T", " ")
    host = str(session.get("host") or "主持人")
    return (f"{stamp} · {question or '（无问题）'}\n"
            f"主持人：{host} · {rounds} 轮 · {tail}")


class MeetingHistoryDialog(QDialog):
    """会议历史：载入查看 / 继续讨论 / 删除；只读本地 0600 文件。"""

    def __init__(self, parent=None, sessions=None, *, meeting_type="pet"):
        super().__init__(parent)
        self._meeting_type = meeting_type
        self.setWindowTitle("专家会议历史" if meeting_type == "expert" else "会议历史")
        self.resize(720, 520)
        self.setMinimumSize(520, 380)
        self.chosen: dict | None = None
        self.action = ""                  # load / continue
        self._sessions = list(sessions or [])

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)
        head = QLabel("会议历史")
        head.setStyleSheet("font-size:18px;font-weight:800;color:#3c332b;")
        root.addWidget(head)
        sub = QLabel("只存在本机（0600）；可载入查看、在原对话上继续，或删除。")
        sub.setStyleSheet("color:#8a7f72;")
        sub.setWordWrap(True)
        root.addWidget(sub)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self._pick("load"))
        root.addWidget(self.list, 1)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#8a7f72;")
        root.addWidget(self.status)

        btns = QHBoxLayout()
        self.btn_load = QPushButton("载入查看")
        self.btn_load.clicked.connect(lambda: self._pick("load"))
        self.btn_continue = QPushButton("继续讨论")
        self.btn_continue.setObjectName("primary")
        self.btn_continue.clicked.connect(lambda: self._pick("continue"))
        self.btn_delete = QPushButton("删除")
        self.btn_delete.clicked.connect(self._delete)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_delete)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        btns.addWidget(self.btn_load)
        btns.addWidget(self.btn_continue)
        root.addLayout(btns)

        self._refresh()

    def _refresh(self):
        self.list.clear()
        for index, session in enumerate(self._sessions):
            item = QListWidgetItem(_session_line(session))
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.list.addItem(item)
        has = bool(self._sessions)
        if has:
            self.list.setCurrentRow(0)
        for btn in (self.btn_load, self.btn_continue, self.btn_delete):
            btn.setEnabled(has)
        self.status.setText(
            f"共 {len(self._sessions)} 条会议记录，最新的在最上面。"
            if has else "还没有会议记录；开一次会就会自动存下来。")

    def _selected(self) -> dict | None:
        item = self.list.currentItem()
        if item is None:
            return None
        try:
            index = int(item.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return None
        if 0 <= index < len(self._sessions):
            return self._sessions[index]
        return None

    def _pick(self, action: str):
        session = self._selected()
        if session is None:
            self.status.setText("先选一条会议记录。")
            return
        self.chosen = session
        self.action = action
        self.accept()

    def _delete(self):
        session = self._selected()
        if session is None:
            self.status.setText("先选一条会议记录。")
            return
        if QMessageBox.question(
                self, "删除会议记录",
                f"确定删除「{str(session.get('question') or '')[:30]}」"
                "这条本地记录？") != QMessageBox.StandardButton.Yes:
            return
        delete_session(session.get("id"), meeting_type=self._meeting_type)
        self._sessions = [s for s in self._sessions
                          if s.get("id") != session.get("id")]
        self._refresh()


class OfficeScene(QWidget):
    """一面墙、一张桌、几把椅子，桌宠围着桌子坐。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 460)
        self._agents: list[dict] = []
        self._active = -1
        self._pixmaps: list[QPixmap] = []

    def set_agents(self, agents: list[dict], pixmaps: list[QPixmap] | None = None):
        self._agents = list(agents or [])[:MAX_PETS]
        self._pixmaps = list(pixmaps or [])
        self._active = -1
        self.update()

    def set_active(self, index: int):
        self._active = index
        self.update()

    def _seat_pos(self, i: int, n: int, w: int, h: int) -> QPointF:
        """主持人永远坐桌子正中（i=0），其他人分坐两侧。"""
        cx, cy = w * 0.5, h * 0.66
        if i <= 0 or n <= 1:
            return QPointF(cx, cy)
        offsets = (50.0, -50.0, 100.0)      # 右、左、最右
        deg = offsets[min(i - 1, len(offsets) - 1)]
        rad = math.radians(270.0 + deg)
        return QPointF(cx + w * 0.32 * math.cos(rad),
                       cy + h * 0.27 * math.sin(rad))

    def paintEvent(self, _event):
        w, h = max(1, self.width()), max(1, self.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 墙与地板
        wall = QLinearGradient(0, 0, 0, h)
        wall.setColorAt(0.0, QColor("#fbf6ee"))
        wall.setColorAt(1.0, QColor("#f1e6d6"))
        p.fillRect(0, 0, w, h, QBrush(wall))
        p.fillRect(0, int(h * 0.74), w, h, QColor("#e2d0b8"))
        p.setPen(QPen(QColor("#d3bda0"), 3))
        p.drawLine(0, int(h * 0.74), w, int(h * 0.74))

        # 窗
        win = QRectF(w * 0.07, h * 0.07, w * 0.30, h * 0.24)
        sky = QLinearGradient(win.topLeft(), win.bottomLeft())
        sky.setColorAt(0.0, QColor("#cfe8f7"))
        sky.setColorAt(1.0, QColor("#eaf5fc"))
        p.setBrush(QBrush(sky))
        p.setPen(QPen(QColor("#c2cfd8"), 4))
        p.drawRoundedRect(win, 10, 10)
        p.setPen(QPen(QColor("#c2cfd8"), 2))
        p.drawLine(int(win.center().x()), int(win.top()),
                   int(win.center().x()), int(win.bottom()))
        p.drawLine(int(win.left()), int(win.center().y()),
                   int(win.right()), int(win.center().y()))

        # 墙上挂画
        pic = QRectF(w * 0.68, h * 0.09, w * 0.22, h * 0.15)
        p.setBrush(QColor("#f4e7cf"))
        p.setPen(QPen(QColor("#a8875f"), 3))
        p.drawRoundedRect(pic, 6, 6)
        p.setBrush(QColor("#cfe0c7"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(pic.adjusted(pic.width() * 0.18, pic.height() * 0.28,
                                   -pic.width() * 0.18, -pic.height() * 0.28))

        # 盆栽（右下角；坐满 4 只时让位给名牌）
        if len(self._agents) < MAX_PETS:
            cx = w * 0.90
            top = h * 0.77
            pot = QPainterPath()
            pot.moveTo(cx - w * 0.048, top)
            pot.lineTo(cx + w * 0.048, top)
            pot.lineTo(cx + w * 0.032, top + h * 0.082)
            pot.lineTo(cx - w * 0.032, top + h * 0.082)
            pot.closeSubpath()
            p.setBrush(QColor("#c98b62"))
            p.setPen(QPen(QColor("#a86f4a"), 2))
            p.drawPath(pot)
            p.setPen(QPen(QColor("#5f8a58"), 3))
            base = QPointF(cx, top + 2)
            leaves = ((cx - w * 0.032, top - h * 0.052, 0.048, 0.034),
                      (cx, top - h * 0.082, 0.056, 0.042),
                      (cx + w * 0.034, top - h * 0.048, 0.048, 0.032))
            for lx, ly, _rw, _rh in leaves:
                p.drawLine(base, QPointF(lx, ly))
            p.setPen(Qt.PenStyle.NoPen)
            for lx, ly, rw, rh in leaves:
                p.setBrush(QColor("#7fae76"))
                p.drawEllipse(QRectF(lx - w * rw / 2, ly - h * rh / 2,
                                     w * rw, h * rh))

        # 桌子
        table = QRectF(w * 0.20, h * 0.66, w * 0.60, h * 0.20)
        p.setBrush(QColor(70, 45, 30, 40))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(table.translated(0, h * 0.018))
        wood = QLinearGradient(table.topLeft(), table.bottomLeft())
        wood.setColorAt(0.0, QColor("#c99566"))
        wood.setColorAt(1.0, QColor("#a97247"))
        p.setBrush(QBrush(wood))
        p.setPen(QPen(QColor("#8b5e3c"), 3))
        p.drawEllipse(table)
        p.setBrush(QColor(255, 255, 255, 28))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(table.adjusted(w * 0.03, h * 0.015,
                                     -w * 0.03, -h * 0.06))
        p.setBrush(QColor("#f3f0ea"))
        p.setPen(QPen(QColor("#c9c2b6"), 1))
        p.drawRoundedRect(QRectF(w * 0.44, h * 0.695, w * 0.075, h * 0.035), 4, 4)
        p.setBrush(QColor("#fffdf8"))
        p.drawRoundedRect(QRectF(w * 0.53, h * 0.705, w * 0.055, h * 0.025), 2, 2)

        if not self._agents:
            p.setPen(QColor("#8a7f72"))
            f = QFont()
            f.setPointSize(11)
            p.setFont(f)
            p.drawText(QRectF(0, h * 0.40, w, 40),
                       Qt.AlignmentFlag.AlignCenter,
                       "点「＋ 添加桌宠」邀请同桌")

        n = len(self._agents)
        for i in range(n):
            pos = self._seat_pos(i, n, w, h)
            back = QRectF(pos.x() - w * 0.065, pos.y() - h * 0.02,
                          w * 0.13, h * 0.09)
            p.setBrush(QColor("#8d7b6a"))
            p.setPen(QPen(QColor("#6f6052"), 2))
            p.drawRoundedRect(back, 8, 8)
            self._draw_avatar(p, i, pos, w, h)

        p.end()

    def _draw_avatar(self, p: QPainter, i: int, pos: QPointF,
                     w: int, h: int):
        d = max(52.0, min(w * 0.16, h * 0.14))
        rect = QRectF(pos.x() - d / 2, pos.y() - d / 2, d, d)
        active = i == self._active
        if active:
            p.setBrush(QColor(255, 196, 120, 90))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rect.adjusted(-8, -8, 8, 8))
        clip = QPainterPath()
        clip.addEllipse(rect)
        p.save()
        p.setClipPath(clip)
        pm = self._pixmaps[i] if i < len(self._pixmaps) else None
        if pm is not None and not pm.isNull():
            scaled = pm.scaled(int(d), int(d), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(rect.center().x() - scaled.width() / 2),
                         int(rect.center().y() - scaled.height() / 2), scaled)
        else:
            p.fillRect(rect, QColor(AVATAR_COLORS[i % len(AVATAR_COLORS)]))
            p.setPen(QColor("#ffffff"))
            f = QFont()
            f.setPointSizeF(max(12.0, d * 0.32))
            f.setBold(True)
            p.setFont(f)
            name = str(self._agents[i].get("name") or "?")
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name[:1])
        p.restore()
        is_host = i == 0
        p.setBrush(Qt.BrushStyle.NoBrush)
        edge = QColor("#f0a05a") if active else (
            QColor("#e8b84a") if is_host else QColor("#ffffff"))
        p.setPen(QPen(edge, 3.5 if is_host else 3))
        p.drawEllipse(rect)
        if is_host:
            badge = QRectF(rect.right() - 15, rect.top() - 4, 19, 19)
            p.setBrush(QColor("#e8b84a"))
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.drawEllipse(badge)
            p.setPen(QColor("#ffffff"))
            fb = QFont()
            fb.setPointSize(7)
            fb.setBold(True)
            p.setFont(fb)
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, "主")

        # 名牌：第一行名字，第二行接口
        name = str(self._agents[i].get("name") or "桌宠")
        api = str(self._agents[i].get("api") or "")
        f = QFont()
        f.setPointSize(9)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        f2 = QFont()
        f2.setPointSize(8)
        p.setFont(f2)
        fm2 = p.fontMetrics()
        n = max(1, len(self._agents))
        frac = 0.34 if n <= 2 else (0.27 if n == 3 else 0.22)
        seats = [self._seat_pos(j, n, w, h).x() for j in range(n)]
        gap = min((abs(seats[i] - seats[j])
                   for j in range(n) if j != i), default=w)
        tw = min(w * frac, max(70.0, gap - 8),
                 max(70.0, fm.horizontalAdvance(name) + 18,
                     fm2.horizontalAdvance(api) + 18))
        left = min(max(4.0, pos.x() - tw / 2), w - tw - 4)
        tag = QRectF(left, rect.bottom() + 5, tw, 38)
        p.setBrush(QColor("#fffdf8"))
        p.setPen(QPen(QColor("#e0d3c0"), 1))
        p.drawRoundedRect(tag, 9, 9)

        p.setFont(f)
        p.setPen(QColor("#5b4a3a"))
        name_rect = QRectF(tag.left() + 5, tag.top() + 2, tag.width() - 10, 17)
        p.drawText(name_rect, Qt.AlignmentFlag.AlignCenter,
                   fm.elidedText(name, Qt.TextElideMode.ElideRight,
                                 int(name_rect.width())))
        p.setFont(f2)
        p.setPen(QColor("#9a8b7a"))
        api_rect = QRectF(tag.left() + 5, tag.top() + 19, tag.width() - 10, 15)
        p.drawText(api_rect, Qt.AlignmentFlag.AlignCenter,
                   fm2.elidedText(api, Qt.TextElideMode.ElideRight,
                                  int(api_rect.width())))

        if active:
            bubble = QRectF(pos.x() - 34, rect.top() - 30, 68, 24)
            p.setBrush(QColor("#fff3d9"))
            p.setPen(QPen(QColor("#e8b06a"), 1))
            p.drawRoundedRect(bubble, 10, 10)
            p.setPen(QColor("#8a5a1f"))
            f3 = QFont()
            f3.setPointSize(8)
            p.setFont(f3)
            p.drawText(bubble, Qt.AlignmentFlag.AlignCenter, "发言中…")


class MeetingRoomDialog(QDialog):
    """办公桌开会：左边场景，右边添加桌宠、提问与讨论记录。"""

    def __init__(self, parent=None, *, expert=False):
        super().__init__(parent)
        self._expert = expert
        self._meeting_type = "expert" if expert else "pet"
        self._title = "办公专家开会" if expert else "桌宠开会"
        self._last_seats = []
        self.setWindowTitle(self._title)
        self.resize(1080, 700)
        self.setMinimumSize(860, 560)
        self._worker = None
        self._all_pets = [] if expert else load_pets()
        self._picked: list[dict] = []
        self._host_key: tuple[str, str] | None = None
        # 当前对话：session_id 非空表示已存进历史（继续时更新同一条）
        self._session_id: str | None = None
        self._last_result: dict | None = None
        self._last_question = ""
        self._last_mode = "rounds"
        self._last_rounds = 1
        self._doc: dict | None = None      # 本地资料：只读、只存在内存
        self._round_offset = 0        # 继续讨论时，已显示过的轮次不再重复渲染
        self._shown_round = 0         # 增量显示用：已经画到第几轮

        try:
            from .multi_agent_ui import DiscussWorker
        except ImportError:
            from multi_agent_ui import DiscussWorker
        self._worker_cls = DiscussWorker

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)

        head = QLabel(self._title)
        head.setStyleSheet("font-size:20px;font-weight:800;color:#3c332b;")
        root.addWidget(head)
        sub = QLabel("添加 1~4 只已接入 API 的桌宠；默认第一只是主持人，"
                     "坐正中并在最后总结（总结的 token 记在主持人）。"
                     "可选固定轮数或「讨论到底」，随时可停止、继续或删除。"
                     "会议记录只存本机（0600），不自动执行。Ctrl+Enter 发送。")
        if expert:
            sub.setText("每席选择 API 和专业身份。先独立研判，再交叉质询，由主持席给出建议和下一步。"
                        "资料只随本次议题发送，不自动联网检索或执行工具。")
        sub.setStyleSheet("color:#8a7f72;")
        sub.setWordWrap(True)
        root.addWidget(sub)

        self._bar = QWidget()
        bar = QHBoxLayout(self._bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        bar.addWidget(QLabel("参会桌宠"))
        self._chip_lay = QHBoxLayout()
        self._chip_lay.setSpacing(6)
        bar.addLayout(self._chip_lay)
        bar.addStretch(1)
        bar.addWidget(QLabel("主持人"))
        self.cb_host = QComboBox()
        self.cb_host.setMinimumWidth(120)
        self.cb_host.setToolTip("主持人坐正中，讨论结束后由它总结")
        self.cb_host.currentIndexChanged.connect(self._on_host_changed)
        bar.addWidget(self.cb_host)
        self.btn_add = QPushButton("＋ 添加桌宠")
        self.btn_add.setObjectName("primary")
        self.btn_add.clicked.connect(self._open_add_menu)
        bar.addWidget(self.btn_add)
        root.addWidget(self._bar)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.scene = OfficeScene() if not expert else None
        if expert:
            body.addWidget(self._make_expert_panel(), 4)
        else:
            body.addWidget(self.scene, 6)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setStyleSheet("color:#e2d6c4;")
        body.addWidget(line)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        self.chat.setStyleSheet(
            "QTextBrowser{background:#fffdf9;border:1px solid #e6dccd;"
            "border-radius:12px;padding:10px;color:#3c332b;}")
        right.addWidget(self.chat, 1)

        self.ed_question = QPlainTextEdit()
        self.ed_question.setPlaceholderText(
            "例如：今天先做哪件事？这个功能要不要默认开启？")
        self.ed_question.setFixedHeight(74)
        self.ed_question.setStyleSheet(
            "QPlainTextEdit{background:#fffdf9;border:1px solid #e0d3c0;"
            "border-radius:10px;padding:8px;color:#3c332b;}")
        right.addWidget(self.ed_question)

        doc_row = QHBoxLayout()
        self.lbl_doc = QLabel("未选择资料")
        self.lbl_doc.setStyleSheet("color:#8a7f72;")
        doc_row.addWidget(self.lbl_doc, 1)
        self.btn_doc = QPushButton("资料…")
        self.btn_doc.setToolTip(
            "选一个本地 .txt / .md / .docx 当会议参考资料；只读，"
            f"文件最大 {MAX_FILE_MB} MB，最多读取 {DEFAULT_LIMIT:,} 字符。"
            f"默认按议题在本地选段，最多 {EXCERPT_LIMIT:,} 字符；"
            "找不到匹配时只发送一小段开头。原文件不会上传。")
        self.btn_doc.clicked.connect(self._pick_document)
        doc_row.addWidget(self.btn_doc)
        self.btn_doc_clear = QPushButton("清除")
        self.btn_doc_clear.setEnabled(False)
        self.btn_doc_clear.clicked.connect(self._clear_document)
        doc_row.addWidget(self.btn_doc_clear)
        right.addLayout(doc_row)
        self.cb_doc_full = QCheckBox("发送全部已读取正文")
        self.cb_doc_full.setEnabled(False)
        self.cb_doc_full.setToolTip(
            f"用于通读或审稿；最多发送 {DEFAULT_LIMIT:,} 字符。"
            "如果资料已截断，不包含未读取部分。")
        right.addWidget(self.cb_doc_full)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#8a7f72;")
        self.status.setWordWrap(True)
        right.addWidget(self.status)
        if expert:
            self._expert_anonymous = False
            self._expert_search = False
            self._receipt_confirmed = False
            self.btn_confirm_receipt = QPushButton("确认回执")
            self.btn_confirm_receipt.setEnabled(False)
            self.btn_confirm_receipt.clicked.connect(self._confirm_expert_receipt)
            right.addWidget(self.btn_confirm_receipt)

        row = QHBoxLayout()
        row.addWidget(QLabel("轮数"))
        self.cb_rounds = QComboBox()
        for label, data in (("1 轮", 1), ("2 轮", 2), ("3 轮", 3),
                            ("讨论到底", 0)):
            if not expert or data in (2, 3):
                self.cb_rounds.addItem(f"最多 {label}" if expert else label, data)
        self.cb_rounds.setToolTip(
            "讨论到底：最多 8 轮，各方达成统一结论时提前停止")
        row.addWidget(self.cb_rounds)
        row.addWidget(QLabel("Token 上限"))
        self.token_picker = TokenLimitPicker()
        self.token_picker.combo.setToolTip(
            "每只桌宠单次发言最多生成多少 token；常用档位或自定义")
        row.addWidget(self.token_picker)
        self.cb_search = QCheckBox("联网")
        self.cb_search.setToolTip(
            "勾上后先用本地搜索查一次，结果共享给所有参与者；"
            "支持服务端联网的接口另带搜索字段，不支持的自动跳过")
        row.addWidget(self.cb_search)
        row.addStretch(1)
        self.btn_history = QPushButton("历史记录…")
        self.btn_history.setToolTip("查看、载入、继续或删除本机会议记录")
        self.btn_history.clicked.connect(self._open_history)
        row.addWidget(self.btn_history)
        self.btn_continue = QPushButton("继续")
        self.btn_continue.setToolTip("在已有发言的基础上再讨论一轮")
        self.btn_continue.setEnabled(False)
        self.btn_continue.clicked.connect(self._continue)
        row.addWidget(self.btn_continue)
        self.btn_delete = QPushButton("删除对话")
        self.btn_delete.setToolTip("删除当前对话及其本机会议记录")
        self.btn_delete.setEnabled(False)
        self.btn_delete.clicked.connect(self._delete_conversation)
        row.addWidget(self.btn_delete)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setToolTip("立刻切断当前请求并停止后续发言，不再消耗 token")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._cancel)
        row.addWidget(self.btn_stop)
        self.btn_send = QPushButton("提问")
        self.btn_send.setObjectName("primary")
        self.btn_send.clicked.connect(self._ask)
        row.addWidget(self.btn_send)
        right.addLayout(row)
        body.addLayout(right, 5)
        root.addLayout(body, 1)

        if expert:
            self._bar.hide()
            self.cb_search.hide()
            self.cb_rounds.setToolTip("首轮独立研判，其余轮次评审上一轮观点")
            self.btn_send.setText("开始会议")
            self.ed_question.setPlaceholderText("例如：评审这个上线方案，找出主要风险并给出上线条件。")
            self.token_picker.combo.setToolTip("每次专家发言及主持总结的输出 token 上限")
            self.token_picker.set_value(2048)
            self.cb_rounds.currentIndexChanged.connect(self._update_expert_plan)
            self.token_picker.changed.connect(self._update_expert_plan)
            self._update_expert_plan()
            self._say("system", self._title, "为至少两个席位选定 API 配置，再输入议题。")
        else:
            self._say("system", "会议桌已就位",
                      "从上方「＋ 添加桌宠」邀请已接入 API 的桌宠，最多 4 只。")
            self._refresh_participants()
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._ask)

    # ---------------- 参会者 ----------------
    def _make_expert_panel(self):
        try:
            from .model_profiles import load_profiles
            from .multi_agent_runtime import EXPERT_ROLES
        except ImportError:
            from model_profiles import load_profiles
            from multi_agent_runtime import EXPERT_ROLES
        self._roles = EXPERT_ROLES
        self._load_profiles = load_profiles
        self._expert_panel = QWidget()
        layout = QVBoxLayout(self._expert_panel)
        layout.addWidget(QLabel("专家席位 · 选择 2–4 个 API 配置"))
        profiles = load_profiles()
        self._expert_rows = []
        for i, default in enumerate(self._roles, 1):
            label = QLabel(f"{i} 号席")
            layout.addWidget(label)
            api, role = QComboBox(), QComboBox()
            api.addItem("不参会 · 选择已保存的 API", "")
            for name, cfg in profiles.items():
                api.addItem(f"{name} · {cfg.get('model', '未设置模型')}", name)
            for key, (title, detail) in self._roles.items():
                role.addItem(title, key)
                role.setItemData(role.count() - 1, detail, Qt.ItemDataRole.ToolTipRole)
            role.setCurrentIndex(role.findData(default))
            detail = QLabel(self._roles[default][1])
            detail.setWordWrap(True)
            role.currentIndexChanged.connect(
                lambda _, r=role, d=detail: d.setText(self._roles[r.currentData()][1]))
            api.currentIndexChanged.connect(self._update_expert_plan)
            layout.addWidget(api)
            layout.addWidget(role)
            layout.addWidget(detail)
            self._expert_rows.append((api, role))
            if i == 4:
                break
        layout.addWidget(QLabel("主持席"))
        self._expert_host = QComboBox()
        layout.addWidget(self._expert_host)
        self._expert_devil = QLabel()
        layout.addWidget(self._expert_devil)
        self._expert_host.currentIndexChanged.connect(self._show_expert_devil)
        self.cb_anonymous = QCheckBox("匿名质证")
        self.cb_anonymous.setToolTip("只在交叉质询时隐藏署名；本机历史和回执仍保留席位归属。")
        layout.addWidget(self.cb_anonymous)
        try:
            from . import chat_contract as cc
            from . import web_search as ws
        except ImportError:
            import chat_contract as cc
            import web_search as ws
        try:
            self._expert_search_ready = bool(ws.ready(cc.load_agent_config()))
        except Exception:                # noqa: BLE001 —— 配置坏了就当不可用
            self._expert_search_ready = False
        self.cb_expert_search = QCheckBox("主持席联网检索")
        self.cb_expert_search.setToolTip(
            "用本机联网搜索配置，在主持总结前补一份资料；只给主持席，"
            "不共享给其他席位。"
            if self._expert_search_ready else
            "未配置本机联网搜索（web_search / BOCHA_API_KEY），暂不可用。")
        self.cb_expert_search.setEnabled(self._expert_search_ready)
        self.cb_expert_search.toggled.connect(self._update_expert_plan)
        layout.addWidget(self.cb_expert_search)
        self._expert_plan = QLabel()
        self._expert_plan.setWordWrap(True)
        layout.addWidget(self._expert_plan)
        if not profiles:
            tip = QLabel("暂无已保存 API。请到「AI 助手 → 对话模型」保存为配置，再重新打开会议。")
            tip.setWordWrap(True)
            layout.addWidget(tip)
        layout.addStretch(1)
        return self._expert_panel

    def _update_expert_plan(self, *_):
        active = [i for i, (api, _) in enumerate(self._expert_rows, 1) if api.currentData()]
        old_host = self._expert_host.currentData()
        self._expert_host.clear()
        for i in active:
            self._expert_host.addItem(f"{i} 号席", i)
        idx = self._expert_host.findData(old_host)
        if idx >= 0:
            self._expert_host.setCurrentIndex(idx)
        self._show_expert_devil()
        rounds = int(self.cb_rounds.currentData())
        calls = len(active) * rounds + 1
        if len(active) < 2:
            self._expert_plan.setText("请选择至少 2 个席位的 API。")
            return
        search = (getattr(self, "cb_expert_search", None) is not None
                  and self.cb_expert_search.isChecked()
                  and self._expert_search_ready)
        self._expert_plan.setText(
            f"最多 {calls} 次模型调用（{len(active)} 席 × {rounds} 轮 + 1 次总结）；"
            f"每次输出最多 {self.token_picker.value():,} token。"
            + ("主持总结前会先联网检索一次。" if search else ""))

    def _show_expert_devil(self, *_):
        host = self._expert_host.currentData()
        devil = next((i for i, (api, _) in enumerate(self._expert_rows, 1)
                      if api.currentData() and i != host), None)
        self._expert_devil.setText(f"固定反方：{devil} 号席" if devil else "固定反方：待选席")

    def _expert_agents(self, continuing):
        try:
            from .chat_contract import load_agent_config
            from .secrets_store import resolve_key
        except ImportError:
            from chat_contract import load_agent_config
            from secrets_store import resolve_key
        usage_log = (load_agent_config().get("chat") or {}).get("usage_log") is True
        profiles = self._load_profiles()
        if continuing:
            seats = []
            for old in self._last_seats:
                seat = dict(old)
                if seat["profile"] not in profiles:
                    replacement = self._expert_rows[seat["seat"] - 1][0].currentData()
                    if replacement in profiles:
                        seat["profile"] = replacement
                seats.append(seat)
        else:
            seats = [{"seat": i, "profile": api.currentData(), "expert_role": role.currentData(),
                      "name": f"{i} 号席 · {role.currentText()}"}
                     for i, (api, role) in enumerate(self._expert_rows, 1) if api.currentData()]
            seats.sort(key=lambda p: p["seat"] != self._expert_host.currentData())
        if not 2 <= len(seats) <= 4:
            raise ValueError("请选择 2–4 个专家席位。")
        agents = []
        for seat in seats:
            name = seat["profile"]
            entry = profiles.get(name)
            if not entry:
                raise ValueError(f"API 配置「{name}」已失效。请重新选择席位配置。")
            if not entry.get("base_url") or not entry.get("model"):
                raise ValueError(f"API 配置「{name}」缺少地址或模型。")
            if seat["expert_role"] not in self._roles:
                raise ValueError("历史中的专家身份已失效，请重新选择席位身份。")
            chat = dict(entry, enabled=True, json_mode="off", search=False,
                        profile_key_only=True, usage_log=usage_log)
            cfg = {"chat": chat}
            if not resolve_key(cfg):
                raise ValueError(f"API 配置「{name}」没有可用的密钥，请在模型设置里检查。")
            agents.append({"name": seat["name"], "expert_role": seat["expert_role"],
                           "cfg": cfg, "task": "chat"})
        return seats, agents

    def _restore_expert_seats(self, session, host_name):
        self._last_seats = sorted(
            (p for p in session.get("participants") or []
             if p.get("seat") in range(1, len(self._expert_rows) + 1)
             and p.get("profile") and p.get("expert_role")),
            key=lambda p: p["name"] != host_name)
        for api, _ in self._expert_rows:
            api.setCurrentIndex(0)
        missing = []
        profiles = self._load_profiles()
        for p in self._last_seats:
            api, role = self._expert_rows[p["seat"] - 1]
            name = p["profile"]
            if name not in profiles:
                missing.append(name)
            else:
                api.setCurrentIndex(api.findData(name))
            idx = role.findData(p["expert_role"])
            if idx >= 0:
                role.setCurrentIndex(idx)
        if self._last_seats:
            idx = self._expert_host.findData(self._last_seats[0]["seat"])
            if idx >= 0:
                self._expert_host.setCurrentIndex(idx)
        return missing

    @staticmethod
    def _key(pet: dict) -> tuple[str, str]:
        return (str(pet.get("sku") or ""), str(pet.get("stem") or ""))

    def _host_pet(self) -> dict | None:
        """当前主持人；未指定时默认第一只（最先添加）。"""
        if not self._picked:
            return None
        for pet in self._picked:
            if self._key(pet) == self._host_key:
                return pet
        return self._picked[0]

    def _ordered(self) -> list[dict]:
        """主持人排第一（坐正中），其余保持加入顺序。"""
        host = self._host_pet()
        if host is None:
            return []
        return [host] + [p for p in self._picked if p is not host]

    def _on_host_changed(self, _index: int = 0):
        data = self.cb_host.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            self._host_key = (str(data[0]), str(data[1]))
            self._refresh_participants()

    def _refresh_participants(self):
        while self._chip_lay.count():
            item = self._chip_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()                          # 防止残留几何被裁成背景条
                w.setParent(None)
                w.deleteLater()
        if not self._picked:
            tip = QLabel("还没有桌宠")
            tip.setStyleSheet("color:#a2957f;")
            self._chip_lay.addWidget(tip)

        host = self._host_pet()
        host_key = self._key(host) if host is not None else None
        for index, pet in enumerate(self._picked):
            mark = "（主持）" if self._key(pet) == host_key else ""
            chip = QPushButton(f"{pet['name']}{mark}  ×")
            chip.setToolTip(f"{pet['name']}\nAPI：{pet['api_name']}"
                            + ("\n主持人：坐正中，最后总结" if mark else ""))
            chip.setStyleSheet(
                "QPushButton{background:#fff3d9;border:1px solid #e8b06a;"
                "border-radius:11px;padding:3px 10px;color:#8a5a1f;}"
                "QPushButton:hover{background:#ffe8bd;}")
            chip.clicked.connect(lambda _=False, i=index: self._remove(i))
            self._chip_lay.addWidget(chip)

        # 主持人下拉：与参会者同步，选中即改变谁坐正中
        self.cb_host.blockSignals(True)
        self.cb_host.clear()
        ordered = self._ordered()
        for pet in ordered:
            self.cb_host.addItem(pet["name"], self._key(pet))
        if ordered and host_key is not None:
            self.cb_host.setCurrentIndex(0)
            self._host_key = host_key
        self.cb_host.setEnabled(bool(ordered))
        self.cb_host.blockSignals(False)

        agents, pixmaps = [], []
        for pet in ordered:
            agents.append({"name": pet["name"], "api": pet["api_name"]})
            pm = QPixmap(str(pet["png"])) if pet.get("png") else QPixmap()
            pixmaps.append(pm)
        self.scene.set_agents(agents, pixmaps)

        full = len(self._picked) >= MAX_PETS
        self.btn_add.setEnabled(not full)
        self.btn_add.setToolTip("最多 4 只" if full else "只列出已接入 API 的桌宠")
        if not full:
            self.status.setText(
                f"已添加 {len(self._picked)}/{MAX_PETS} 只。"
                if self._picked else "先添加 1~4 只已接入 API 的桌宠。")

    def _open_add_menu(self):
        self._all_pets = load_pets()
        menu = QMenu(self)
        eligible = [p for p in self._all_pets if p["eligible"]]
        picked = {(p["sku"], p["stem"]) for p in self._picked}
        if not eligible:
            act = menu.addAction("没有已接入 API 的桌宠")
            act.setEnabled(False)
            menu.addSeparator()
            act = menu.addAction("先到桌宠空间给桌宠绑定接口")
            act.setEnabled(False)
        for pet in eligible:
            key = (pet["sku"], pet["stem"])
            act = menu.addAction(f"{pet['name']}  ·  {pet['api_name']}")
            act.setEnabled(key not in picked and len(self._picked) < MAX_PETS)
            if key in picked:
                act.setText(act.text() + "（已在桌）")
            act.triggered.connect(lambda _=False, p=pet: self._add(p))
        missing = [p for p in self._all_pets if not p["eligible"]]
        if missing:
            menu.addSeparator()
            act = menu.addAction(f"另有 {len(missing)} 只未接入 API")
            act.setEnabled(False)
        menu.exec(self.btn_add.mapToGlobal(
            self.btn_add.rect().bottomLeft()))

    def _add(self, pet: dict):
        if len(self._picked) >= MAX_PETS:
            return
        if any(p["sku"] == pet["sku"] and p["stem"] == pet["stem"]
               for p in self._picked):
            return
        self._picked.append(pet)
        if self._host_key is None:            # 默认第一只（最先添加）当主持人
            self._host_key = self._key(pet)
        role = "（主持人）" if self._key(pet) == self._host_key else ""
        self._say("system", "已入座",
                  f"{pet['name']}{role}（API：{pet['api_name']}）")
        self._refresh_participants()

    def _remove(self, index: int):
        if 0 <= index < len(self._picked):
            pet = self._picked.pop(index)
            if self._key(pet) == self._host_key:
                self._host_key = None         # 主持人离座，回落到剩余第一只
            self._say("system", "已离座", pet["name"])
            self._refresh_participants()

    # ---------------- 交互 ----------------
    def _say(self, kind: str, name: str, text: str):
        color = {"user": "#2f6f9f", "agent": "#8a5a1f",
                 "system": "#8a7f72", "error": "#b23a3a"}.get(kind, "#3c332b")
        body = html.escape(text or "").replace("\n", "<br>")
        self.chat.append(
            f'<div style="margin:8px 0;">'
            f'<span style="color:{color};font-weight:700;">{html.escape(name)}</span>'
            f'<div style="margin-top:3px;">{body}</div></div>')
        bar = self.chat.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _pick_document(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择会议资料", str(Path.home()),
            "文档 (*.txt *.md *.markdown *.json *.csv *.log *.py *.docx);;"
            "所有文件 (*)")
        if not path:
            return
        try:
            doc = read_document(path)
        except DocError as exc:
            QMessageBox.warning(self, "读取资料", str(exc))
            return
        self._doc = doc
        tail = f"，原文 {doc['total']} 字已截断" if doc["truncated"] else ""
        self.lbl_doc.setText(f"资料：{doc['name']}（{doc['chars']} 字{tail}）")
        self.btn_doc_clear.setEnabled(True)
        self.cb_doc_full.setChecked(False)
        self.cb_doc_full.setEnabled(True)
        self.status.setText("资料已载入；默认按议题在本地选段，全桌使用同一份摘录。")

    def _clear_document(self):
        self._doc = None
        self.lbl_doc.setText("未选择资料")
        self.btn_doc_clear.setEnabled(False)
        self.cb_doc_full.setChecked(False)
        self.cb_doc_full.setEnabled(False)

    def _question_with_doc(self, question: str) -> str:
        doc = self._doc
        if not doc:
            return question
        if self.cb_doc_full.isChecked():
            text = doc["text"]
            scope = "全部已读取正文"
        else:
            text, matched = select_document_excerpt(doc, question)
            scope = "按议题选取的摘录" if matched else "无关键词命中，仅附开头摘录"
        tail = "；原文读取已截断" if doc["truncated"] else ""
        return (f"{question}\n\n参考资料（本地文件《{doc['name']}》，"
                f"{scope}，{len(text):,} 字符{tail}）：\n{text}")

    def _ask(self, *_):
        self._start_discussion()

    def _continue(self):
        self._start_discussion(continue_mode=True)

    def _resume_point(self, prior: list[dict]):
        """继续讨论的落点：(轮号, 从第几只开始, 该轮已有发言, 是否同轮续写)。"""
        names = [p["name"] for p in (self._last_seats if self._expert else self._ordered())]
        if not prior or not names:
            return 0, 0, [], False
        last = prior[-1] if isinstance(prior[-1], dict) else {}
        replies = [r for r in (last.get("replies") or [])
                   if isinstance(r, dict)]
        try:
            round_no = int(last.get("round") or 0)
        except (TypeError, ValueError):
            round_no = 0

        def text_of(reply):
            return str(reply.get("text") or "").strip()

        pause = next((i for i, r in enumerate(replies) if not text_of(r)),
                     None)
        if pause is not None and pause == len(replies) - 1:
            # 最后一位被打断 / 失败：从这一位的同一轮续写
            name = str(replies[pause].get("agent") or "")
            index = names.index(name) if name in names else 0
            return (round_no, index,
                    self._carry_before(replies, names, index), True)

        if len(replies) < len(names):
            # 一轮中间被停下：从还没开口的那位续写同一轮
            spoken = {str(r.get("agent") or "") for r in replies}
            todo = [i for i, name in enumerate(names) if name not in spoken]
            index = todo[0] if todo else 0
            return (round_no, index,
                    self._carry_before(replies, names, index), True)

        # 上一轮已经走完：开下一轮，上一轮的发言作为上下文
        return (round_no + 1, 0,
                self._carry_before(replies, names, len(names)), False)

    @staticmethod
    def _carry_before(replies: list[dict], names: list[str],
                      index: int) -> list[dict]:
        """按当前座位顺序保留 index 之前的发言，并带上位置。"""
        carry = []
        for reply in replies:
            name = str(reply.get("agent") or "")
            if name not in names:
                continue
            pos = names.index(name)
            if pos >= index:
                continue
            text = str(reply.get("text") or "").strip()
            if not text:
                continue
            carry.append({**reply, "index": pos})
        carry.sort(key=lambda item: item["index"])
        return carry

    def _start_discussion(self, continue_mode: bool = False):
        if self._worker is not None and self._worker.isRunning():
            return
        if continue_mode:
            last = self._last_result or {}
            prior = [r for r in (last.get("rounds") or [])
                     if isinstance(r, dict)]
            if not prior:
                self.status.setText("还没有可继续的对话；先提问一次。")
                return
            question = (self._last_question.strip()
                        or self.ed_question.toPlainText().strip())
            if not question:
                self.status.setText("还没有可继续的问题。")
                return
        else:
            prior = []
            question = self.ed_question.toPlainText().strip()
            if not question:
                self.status.setText("先写一个问题。")
                return
        if self._expert:
            try:
                ordered, expert_agents = self._expert_agents(continue_mode)
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self._last_seats = ordered
            self._expert_search = (self._expert_search_ready
                                   and self.cb_expert_search.isChecked())
            if not continue_mode:
                self._expert_anonymous = self.cb_anonymous.isChecked()
                self._session_id = None
                self._last_result = None
                self.chat.clear()
            elif self._receipt_confirmed:
                self._session_id = None  # 保留已确认的历史版本
            self._receipt_confirmed = False
            self.btn_confirm_receipt.setEnabled(False)
        else:
            if not self._picked:
                QMessageBox.information(
                    self, "桌宠开会",
                    "先点「＋ 添加桌宠」。只有已接入 API 的桌宠才能参会。")
                return
            ordered = self._ordered()  # 主持人排第一，负责总结

        resume_round = resume_index = 0
        carry: list[dict] = []
        same_round = False
        if continue_mode and self._expert:
            last_round = prior[-1]
            complete = {r.get("agent") for r in last_round.get("replies", [])
                        if r.get("text") and not r.get("error")}
            same_round = any(p["name"] not in complete for p in ordered)
            resume_round = int(last_round["round"]) + int(not same_round)
            self._say("system", "继续讨论", f"从第 {resume_round} 轮继续，沿用原席位和匿名设置。")
            context = ""
        elif continue_mode:
            resume_round, resume_index, carry, same_round = \
                self._resume_point(prior)
            who = (ordered[resume_index]["name"]
                   if ordered and resume_index < len(ordered) else "下一只")
            where = (f"第 {resume_round} 轮" if same_round
                     else f"第 {resume_round} 轮（新一轮）")
            self._say("system", "继续讨论",
                      f"从{where}的「{who}」接着往下说，已说过的不再重复。")
            context = ""
        else:
            self._say("user", "你", question)
            self.ed_question.clear()
            context = ""
        self._round_offset = len(prior) if continue_mode else 0
        # 同轮续写时不再重复画轮次标题；新开一轮则照常画
        self._shown_round = (resume_round if (same_round and carry)
                             else max(0, resume_round - 1)) if continue_mode else 0

        self.btn_send.setEnabled(False)
        self.btn_continue.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.btn_history.setEnabled(False)
        self.btn_delete.setEnabled(False)
        self._bar.setEnabled(False)
        if self._expert:
            self._expert_panel.setEnabled(False)
        self.cb_rounds.setEnabled(False)
        self.token_picker.setEnabled(False)
        self.cb_search.setEnabled(False)
        mode = int(self.cb_rounds.currentData())
        until = mode == 0
        rounds = 1 if until else mode
        tokens = self.token_picker.value()
        self._last_question = question
        prompt_question = self._question_with_doc(question)
        prompt_question += (
            "\n\n实时信息：涉及天气、新闻、股价等会变化的内容，"
            "有搜索结果就只依据结果，忽略黄历、万年历、星座、广告等无关条目；"
            "没有来源就直接说不知道，"
            "不要给具体数值或编造引用。引用了资料时，在发言末尾保留"
            "对应的来源链接。")
        self._last_mode = "until_done" if until else "rounds"
        self._last_rounds = rounds

        want_search = not self._expert and self.cb_search.isChecked()
        search_on: list[str] = []
        expert_search = self._expert and self._expert_search
        search_skip: list[str] = []
        if self._expert:
            agents = expert_agents
        else:
            try:
                from . import chat_contract as cc, web_search as ws
            except ImportError:
                import chat_contract as cc
                import web_search as ws
            base = cc.load_agent_config()
            local_search_ready = ws.ready(base)
            agents = []
            for pet in ordered:
                cfg = dict(base)
                chat = dict(base.get("chat") or {})
                chat.update(pet["chat"])
                chat["json_mode"] = "off"
                if want_search:
                    if search_host_supported(chat.get("base_url")):
                        chat["search"] = True
                        search_on.append(pet["name"])
                    else:
                        search_skip.append(pet["name"])
                cfg["chat"] = chat
                agents.append({"name": pet["name"], "persona": pet["persona"],
                               "cfg": cfg, "sku": pet["sku"], "task": "chat"})
        host_name = ordered[0]["name"] if ordered else "主持人"
        plan = "讨论到底（达成统一结论即停，最多 8 轮）" if until \
            else f"{rounds} 轮"
        verb = "继续" if continue_mode else "开始"
        search_note = ""
        if expert_search:
            search_note = "联网：主持总结前检索本机配置，资料只给主持席。"
        elif want_search:
            local = ("已启用（主持人按需多轮检索，全桌共享）"
                     if local_search_ready
                     else "未配置（缺 web_search / key）")
            search_note = f"联网：本地检索{local}，服务端字段 {len(search_on)} 只已开"
            if search_skip:
                search_note += f"（{len(search_skip)} 只接口不支持已跳过）"
            search_note += "。"
        unit = "席专家" if self._expert else "只桌宠"
        self.status.setText(
            f"{verb}：{len(agents)} {unit} × {plan} × ≤{tokens} token；"
            f"主持人：{host_name}，结束后由它总结（token 记主持人）。"
            f"{search_note}正在依次发言…")
        self._worker = self._worker_cls(
            agents, prompt_question, rounds=rounds, max_chars=1200 if self._expert else 400,
            max_tokens=tokens, host=True, until_done=until,
            prior_rounds=prior, context=context,
            resume_round=resume_round, resume_index=resume_index,
            carry_replies=carry, web_search=want_search or expert_search,
            search_query=question, parent=self,
            **({"expert": True, "expert_review": True, "anonymous": self._expert_anonymous}
               if self._expert else {}))
        self._worker.step.connect(self._on_step)
        self._worker.reply.connect(self._on_reply)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_step(self, count: int, name: str):
        names = [p["name"] for p in (self._last_seats if self._expert else self._ordered())]
        index = names.index(name) if name in names else 0
        if self.scene is not None:
            self.scene.set_active(index)
        self.status.setText(f"第 {count} 次调用：{name} 正在说…")

    def _on_reply(self, reply: dict):
        """每只桌宠一说完就画到右边（不等整场结束）。"""
        if not isinstance(reply, dict):
            return
        try:
            round_no = int(reply.get("round") or 1)
        except (TypeError, ValueError):
            round_no = 1
        if round_no != self._shown_round:
            if round_no >= 2:
                self._say("system", f"第 {round_no} 轮", "")
            self._shown_round = round_no
        self._say_reply(reply)

    def _say_reply(self, reply: dict):
        name = str(reply.get("agent") or "桌宠")
        if reply.get("error"):
            detail = str(reply.get("error_msg") or "").strip()
            if detail == "已取消":
                self._say("system", name, "（已停止，这句没说完）")
            else:
                self._say("error", name,
                          f"（失败：{detail}）" if detail else "（空 / 失败）")
        else:
            self._say("agent", name, str(reply.get("text") or "（空）"))

    def _on_done(self, result: dict):
        if self.scene is not None:
            self.scene.set_active(-1)
        # 发言已经随 reply 信号逐条画过；这里只补主持人总结与状态
        self._render_result(result, render_rounds=False)
        self._last_result = result
        if self._expert:
            if result.get("rounds"):
                try:
                    self._save_expert_receipt(confirmed=False)
                except OSError:
                    self.status.setText(self.status.text() + " 本机草稿保存失败。")
        if not self._expert and result.get("rounds"):
            participants = [{"name": p["name"], "sku": p["sku"], "stem": p["stem"]}
                            for p in self._ordered()]
            host = self._host_pet()
            try:
                saved = save_session(build_session(
                    result, question=self._last_question,
                    participants=participants,
                    host=(host or {}).get("name") or "",
                    mode=self._last_mode, rounds=self._last_rounds,
                    session_id=self._session_id or "", meeting_type=self._meeting_type),
                    meeting_type=self._meeting_type)
            except Exception:                # noqa: BLE001 —— 存历史失败不影响开会
                saved = None
            if saved:
                self._session_id = saved["id"]
        self.btn_continue.setEnabled(
            bool(result.get("rounds")) and bool(self._last_seats if self._expert else self._picked))
        self.btn_delete.setEnabled(True)
        self._round_offset = 0

    def _save_expert_receipt(self, *, confirmed):
        result = self._last_result
        record = build_session(
            result, question=self._last_question, participants=self._last_seats,
            host=self._last_seats[0]["name"], mode=self._last_mode,
            rounds=self._last_rounds, session_id=self._session_id or "",
            meeting_type="expert", anonymous=self._expert_anonymous,
            review=result.get("review"), confirmed=confirmed)
        saved = save_session(record, meeting_type="expert", strict=True)
        self._session_id = saved["id"]

    def _refresh_receipt_button(self):
        review = (self._last_result or {}).get("review") or {}
        self.btn_confirm_receipt.setText("回执已确认" if self._receipt_confirmed else "确认回执")
        self.btn_confirm_receipt.setEnabled(
            self._worker is None and not self._receipt_confirmed
            and bool(review.get("ready_for_human_review")))

    def _confirm_expert_receipt(self):
        if not self.btn_confirm_receipt.isEnabled():
            return
        if QMessageBox.question(self, "确认回执",
                                "确认已审阅建议和异议？只保存本机回执，不执行建议。",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self._save_expert_receipt(confirmed=True)
        except OSError:
            self.status.setText("确认失败：无法写入本机历史。回执仍未确认。")
            return
        self._receipt_confirmed = True
        self._refresh_receipt_button()
        self.status.setText("回执已确认并保存到本机，未执行任何办公动作。")

    def _render_result(self, result: dict, render_rounds: bool = True):
        """把一次讨论（或载入的历史）画到右侧；继续时跳过已显示轮次。"""
        stopped = bool(result.get("stopped"))
        rounds = result.get("rounds") or []
        if render_rounds:
            offset = self._round_offset
            for index, rnd in enumerate(rounds):
                if index < offset or not isinstance(rnd, dict):
                    continue
                if len(rounds) > 1:
                    self._say("system", f"第 {rnd.get('round')} 轮", "")
                for reply in rnd.get("replies") or []:
                    if isinstance(reply, dict):
                        self._say_reply(reply)

        host_summary = str(result.get("host_summary") or "").strip()
        host_error = str(result.get("host_error") or "").strip()
        if host_summary:
            who = str(result.get("host_name") or "主持人")
            self._say("agent", f"主持人 · {who}", host_summary)
        elif host_error and not stopped:
            self._say("error", "主持人总结", host_error)

        consensus = str(result.get("consensus") or "").strip()
        if (consensus and not stopped and not result.get("converged")
                and not host_summary):
            # 被停止的那一轮不完整，不展示「末轮共识」
            self._say("system", "末轮共识", consensus)
        for item in result.get("conflicts") or []:
            if isinstance(item, dict):
                variants = " / ".join(str(v) for v in item.get("variants") or [])
                self._say("system", "分歧", variants)

        if self._expert and (review := result.get("review")):
            ready = review.get("ready_for_human_review")
            title = "已确认回执" if self._receipt_confirmed else ("待人审回执" if ready else "讨论草稿")
            details = [f"明确支持：{review.get('agrees', 0)} 席",
                       f"固定反方：{review.get('devil') or '未指定'}"
                       f"（{'已质询' if review.get('challenged') else '未完成质询'}）"]
            if review.get("hollow"):
                details.append("疑似空洞共识：缺少实质论据。")
            for item in review.get("dissents") or []:
                confidence = item.get("confidence")
                details.append(f"第 {item['round']} 轮 · {item['agent']} · "
                               f"{'反对' if item['stance'] == 'oppose' else '保留'}："
                               f"{item['reason'] or '未说明理由'}"
                               f"（置信度：{confidence if confidence is not None else '未提供'}）")
            self._say("system", title, "\n".join(details))
            if not stopped and result.get("ok"):
                self.status.setText(title)
                return

        rounds_done = len(rounds)
        if result.get("timed_out") and self._expert:
            self.status.setText("专家会议达到时限，已停止；可继续未完成的讨论。")
        elif stopped and self._expert:
            self._say("system", "已停止", "不会发起剩余请求。已发出的请求仍可能由 API 服务商计费。")
            self.status.setText("已停止。可点「继续」接着讨论。")
        elif stopped:
            self._say("system", "已停止",
                      "已严格停止：当前请求被切断，剩余发言不再发起，"
                      "不会再消耗 token。")
            self.status.setText("已停止：不再消耗 token。可点「继续」接着讨论。")
        elif result.get("ok") is not True:
            self._say("error", "未完成", str(result.get("reason") or "unknown"))
            self.status.setText("未完成：" + str(result.get("reason") or ""))
        else:
            tail = "，已达成统一结论并提前停止" if result.get("converged") else ""
            self.status.setText(
                f"完成：{rounds_done} 轮{tail}，"
                f"{result.get('errors', 0)} 条空/失败。"
                "总结 token 已记在主持人；会议已存本机历史。")

    def _on_failed(self, msg: str):
        if self.scene is not None:
            self.scene.set_active(-1)
        self._say("error", "失败", msg)
        self.status.setText("失败：" + msg)

    def _on_finished(self):
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.btn_send.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_history.setEnabled(True)
        self.btn_delete.setEnabled(True)
        self._bar.setEnabled(True)
        if self._expert:
            self._expert_panel.setEnabled(True)
            self.cb_expert_search.setEnabled(self._expert_search_ready)
            self._refresh_receipt_button()
        self.cb_rounds.setEnabled(True)
        self.token_picker.setEnabled(True)
        self.cb_search.setEnabled(True)
        self.btn_continue.setEnabled(
            bool((self._last_result or {}).get("rounds")) and bool(self._last_seats if self._expert else self._picked))
        self.btn_delete.setEnabled(bool(self._last_result))
        self._round_offset = 0

    # ---------------- 历史 / 继续 / 删除 ----------------
    def _open_history(self):
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            sessions = load_sessions(meeting_type=self._meeting_type)
        except Exception:                    # noqa: BLE001 —— 历史坏了不影响开会
            sessions = []
        dlg = MeetingHistoryDialog(self, sessions, meeting_type=self._meeting_type)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return
        self._load_session(dlg.chosen)
        if dlg.action == "continue" and self._last_result:
            self._continue()

    def _load_session(self, session: dict):
        host_name = str(session.get("host") or "")
        if self._expert:
            missing = self._restore_expert_seats(session, host_name)
            self._expert_anonymous = bool(session.get("anonymous"))
            self.cb_anonymous.setChecked(self._expert_anonymous)
            self._receipt_confirmed = bool(session.get("confirmed"))
        else:
            self._all_pets = load_pets()
            by_key = {self._key(p): p for p in self._all_pets}
            picked, missing = [], []
            for item in session.get("participants") or []:
                if not isinstance(item, dict):
                    continue
                key = (str(item.get("sku") or ""), str(item.get("stem") or ""))
                pet = by_key.get(key)
                if pet is not None and pet.get("eligible"):
                    picked.append(pet)
                else:
                    missing.append(str(item.get("name") or key[1] or "桌宠"))
            self._picked = picked[:MAX_PETS]
            self._host_key = next(
                (self._key(p) for p in self._picked if p["name"] == host_name),
                None)
            self._refresh_participants()

        rounds = [r for r in (session.get("rounds_data") or [])
                  if isinstance(r, dict)]
        result = {
            "ok": True,
            "rounds": rounds,
            "stopped": bool(session.get("stopped")),
            "converged": bool(session.get("converged")),
            "host_summary": str(session.get("host_summary") or ""),
            "host_name": host_name or "主持人",
            "errors": sum(1 for rnd in rounds
                          for rep in rnd.get("replies") or []
                          if isinstance(rep, dict) and rep.get("error")),
        }
        if self._expert:
            result["review"] = session.get("review") or {}
        question = str(session.get("question") or "")
        self.chat.clear()
        self._round_offset = 0
        self._shown_round = max(
            (int(r.get("round") or 0) for r in rounds), default=0)
        stamp = str(session.get("at") or "").replace("T", " ")
        self._say("system", "已载入历史", stamp or "（无时间）")
        if question:
            self._say("user", "你", question)
        self._render_result(result)
        self.ed_question.setPlainText(question)
        self._clear_document()

        if session.get("mode") == "until_done":
            self.cb_rounds.setCurrentIndex(self.cb_rounds.count() - 1)
        else:
            idx = self.cb_rounds.findData(int(session.get("rounds") or 1))
            if idx >= 0:
                self.cb_rounds.setCurrentIndex(idx)

        self._session_id = str(session.get("id") or "") or None
        self._last_result = result
        self._last_question = question
        self._last_mode = str(session.get("mode") or "rounds")
        self._last_rounds = int(session.get("rounds") or 1)
        ok = bool(rounds) and bool(self._last_seats if self._expert else self._picked)
        self.btn_continue.setEnabled(ok)
        self.btn_delete.setEnabled(True)
        if self._expert:
            self._refresh_receipt_button()
            if missing:
                self.status.setText("已载入；请为缺少 API 的原席位重新选择配置再继续：" + "、".join(missing))
            else:
                self.status.setText(f"已载入：{len(rounds)} 轮。续会沿用原席位与身份，附件需重新选择。")
            return
        tail = ("；缺少参会桌宠：" + "、".join(missing)) if missing else ""
        self.status.setText(
            (f"已载入：{len(rounds)} 轮。可点「继续」在原对话上再讨论。"
             if ok else "已载入：只能查看，没有可继续的参会桌宠。") + tail)

    def _delete_conversation(self):
        if self._worker is not None and self._worker.isRunning():
            self.status.setText("先「停止」当前讨论，再删除对话。")
            return
        if not self._session_id and not self._last_result:
            self.status.setText("当前没有可删除的对话。")
            return
        if QMessageBox.question(
                self, "删除对话",
                "确定删除当前对话？本机会议记录也会一并删除。") \
                != QMessageBox.StandardButton.Yes:
            return
        if self._session_id:
            delete_session(self._session_id, meeting_type=self._meeting_type)
        self._session_id = None
        self._last_result = None
        self._last_question = ""
        self._round_offset = 0
        self._shown_round = 0
        self.chat.clear()
        if self._expert:
            self._last_seats = []
            self._receipt_confirmed = False
            self._refresh_receipt_button()
            self._say("system", self._title, "可重新选择席位并输入新议题。")
        else:
            self._say("system", "会议桌已就位",
                      "从上方「＋ 添加桌宠」邀请已接入 API 的桌宠，最多 4 只。")
        self.ed_question.clear()
        self._clear_document()
        self.btn_continue.setEnabled(False)
        self.btn_delete.setEnabled(False)
        self.status.setText("已删除当前对话。")

    def _cancel(self):
        """严格停止：切断当前请求，剩余发言与主持人总结都不再发起。"""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.btn_stop.setEnabled(False)
            self.status.setText("正在严格停止：已切断当前请求，不再消耗 token…")

    def _halt_worker(self):
        """取消 + 等线程退出，超时强制终止，绝不留后台请求。"""
        worker = self._worker
        if worker is None or not worker.isRunning():
            return
        try:
            worker.cancel()
        except Exception:                        # noqa: BLE001 —— 关窗优先
            pass
        if not worker.wait(2000):
            worker.terminate()
            worker.wait(500)
        self._worker = None

    def reject(self):
        """Esc / 关闭都先严格停掉讨论，再退出窗口。"""
        self._halt_worker()
        super().reject()

    def closeEvent(self, event):
        """关窗即停：取消 + 等线程退出，超时强制终止，不再消耗 token。"""
        self._halt_worker()
        super().closeEvent(event)
