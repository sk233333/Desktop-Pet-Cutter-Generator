#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""娱乐讨论（语音）：左侧桌宠场景，右侧聊天框；5 个内置场景。

场景：单人 / 双人 / 三人 / 六人 / 十二人。候选池与「办公桌开会」共用
桌宠空间名单（最多 12 只）；席位不足时用「嘉宾」补位（无音档，开语音会
回退文本）。功能默认开启、没有开关；检测不到 Qwen3-TTS / 播放依赖时
不下载权重、不联网。
"""

from __future__ import annotations

import html
import json
import math
import queue
import threading
import time
from pathlib import Path

from PyQt6.QtCore import (QPointF, QRectF, Qt, QThread, QTimer, QUrl,
                          pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QCursor, QFont, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap)
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog,
                             QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QTextBrowser,
                             QVBoxLayout, QWidget)

try:
    from . import entertainment_policy as policy
    from . import tts_adapter, voice_card
    from .chat_contract import clamp_max_tokens, load_agent_config
    from .chat_provider import (CancelToken, complete_once,
                                search_host_supported, stream_chat)
    from .token_limit_ui import TokenLimitPicker
    from .meeting import role_config
    from .meeting_history_store import (build_session, load_sessions,
                                        save_session)
    from .multi_agent_runtime import _stance, discuss, now_line
    from .persona_card import guard_reply, load_persona
    from .persona_context import (context_blocks, mutual_exposure_block)
    from . import memory_writer
    from .relation_store import (apply_affinity_delta, apply_familiarity,
                                 claim_signal, conflict_signal,
                                 ensure_relations, hearts_of, load_relations,
                                 note_calm, peer_line, relation_enabled,
                                 save_relations, set_hearts, set_impression,
                                 target_key, unlock_lore)
    from .persona_lore import load_lore
    from .playback_gate import (PlaybackGate, clear_active, set_active)
    from .usage_meter import record_usage
except ImportError:  # 平铺 sys.path
    import entertainment_policy as policy
    import tts_adapter
    import voice_card
    from chat_contract import clamp_max_tokens, load_agent_config
    from chat_provider import (CancelToken, complete_once, search_host_supported,
                               stream_chat)
    from token_limit_ui import TokenLimitPicker
    from meeting import role_config
    from meeting_history_store import (build_session, load_sessions,
                                       save_session)
    from multi_agent_runtime import _stance, discuss, now_line
    from persona_card import guard_reply, load_persona
    from persona_context import context_blocks, mutual_exposure_block
    import memory_writer
    from relation_store import (apply_affinity_delta, apply_familiarity,
                                claim_signal, conflict_signal,
                                ensure_relations, hearts_of, load_relations,
                                note_calm, peer_line, relation_enabled,
                                save_relations, set_hearts, set_impression,
                                target_key, unlock_lore)
    from persona_lore import load_lore
    from playback_gate import PlaybackGate, clear_active, set_active
    from usage_meter import record_usage

AVATAR_COLORS = ("#e8b06a", "#7fae76", "#7aa6c2", "#c98b62", "#b08ac2",
                 "#d08a8a", "#8aa6d0", "#c2a86a", "#88b8a0", "#b48aa0",
                 "#96a8b8", "#c0a080")
MAX_SCENE_SEATS = voice_card.POOL_LIMIT
# 关闭窗口时线程可能还没退出：先脱离父窗口，避免窗口销毁把运行中的
# QThread 一起删掉（Qt 会直接 abort）。等它自己 finished 再移除。
_ORPHAN_WORKERS: set = set()


def _seat_name(cfg: dict, sku: str) -> str:
    card = load_persona(sku) or {}
    name = str(card.get("name") or "").strip()
    if name:
        return name
    entry = (cfg.get("skus") or {}).get(sku) or {}
    return str(entry.get("name") or sku).strip() or sku


def _assets_root() -> Path:
    """桌宠空间根目录：与桌宠空间、「办公桌开会」同一份数据。"""
    try:
        from .user_data import assets_root
    except ImportError:
        from user_data import assets_root
    return Path(assets_root())


def _manifest_pets(cfg: dict, cards: dict) -> list[dict]:
    """候选池直接复用「办公桌开会」的桌宠空间名单。"""
    try:
        from .meeting_room_ui import load_pets
    except ImportError:
        from meeting_room_ui import load_pets
    out: list[dict] = []
    for pet in load_pets():
        sku = str(pet.get("sku") or "")
        stem = str(pet.get("stem") or "")
        # 音档按安全化后的 stem 命名（32 位哈希会截掉 _pet 后缀），
        # 这里用同一规则归一化后再查，避免有专属音档却回落到 SKU 级。
        card = (cards.get(f"{sku}::{voice_card.safe_stem(stem)}")
                or cards.get(sku))
        out.append({
            "sku": sku,
            "stem": stem,
            "key": f"{sku}::{stem}",
            "name": str(pet.get("name") or stem),
            "png": str(pet.get("png") or ""),
            "card": card,
            # 接口 / 密钥状态直接沿用「办公桌开会」的扫描结果，只做展示；
            # 真正的配置在桌宠空间里改，娱乐讨论不再提供二次选择。
            "chat": dict(pet.get("chat") or {}),
            "api_name": str(pet.get("api_name") or ""),
            "eligible": bool(pet.get("eligible")),
            "reason": str(pet.get("reason") or ""),
        })
    return out


def build_pool(cfg: dict, selected=None) -> list[dict]:
    """候选池：桌宠空间里的每只形象；``entertainment.pool`` 非空时只留这些。"""
    # 每个形象一张卡，可能超过池上限；这里读全量，席位上限另有约束
    cards = {voice_card.card_key(c): c
             for c in voice_card.load_pool(limit=64)}
    pets = _manifest_pets(cfg, cards)
    if isinstance(selected, list) and selected:
        wanted = [str(x) for x in selected]
        by_key = {p["key"]: p for p in pets}
        by_name = {}
        for p in pets:
            by_name.setdefault(p["name"], p)
        out = []
        for key in wanted:
            hit = by_key.get(key) or by_name.get(key)
            if hit is not None and hit not in out:
                out.append(hit)
    else:
        out = list(pets)
    if not out:
        # 还没有素材时退回 SKU 级候选，至少能先配好音色和接口
        skus = sorted(set((cfg.get("skus") or {}).keys()) | set(cards.keys()))
        out = [{"sku": s, "stem": "", "key": s, "name": _seat_name(cfg, s),
                "png": _pet_png(s), "card": cards.get(s)} for s in skus]
    return out[:voice_card.POOL_LIMIT]


def _pet_png(sku: str) -> str:
    """从桌宠空间 ``assets/<sku>/manifest.json`` 找第一张 PNG；找不到返回空串。"""
    base = _assets_root() / str(sku or "")
    try:
        data = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    for item in data.get("items") or []:
        stem = str(item.get("stem") or "")
        png = base / f"{stem}.png"
        if stem and png.exists():
            return str(png)
    return ""


class EntertainmentScene(QWidget):
    """一张桌、几把椅子；按 1/2/3/6/12 人围桌排位。"""

    seat_clicked = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(380, 430)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "点击头像：静音 / 调音量 / 试听；接口与音色在桌宠空间配置")
        self._seats: list[dict] = []
        self._pixmaps: list[QPixmap] = []
        self._active = -1
        self._active_label = "发言中…"

    def set_seats(self, seats: list[dict]):
        self._seats = list(seats or [])[:MAX_SCENE_SEATS]
        self._pixmaps = []
        for seat in self._seats:
            path = str(seat.get("png") or "")
            pm = QPixmap(path) if path else QPixmap()
            self._pixmaps.append(pm)
        self._active = -1
        self.update()

    def set_active(self, index: int, label: str = "发言中…"):
        """高亮某席；label 区分「准备中」和真正开始「发言中」。"""
        self._active = int(index)
        self._active_label = str(label or "发言中…")
        self.update()

    def _positions(self, w: int, h: int) -> list[QPointF]:
        n = len(self._seats)
        if n <= 0:
            return []                       # 空桌：没有席位，别画也不要点
        if n == 1:
            # 单人坐在桌子后沿，不要压到桌面
            return [QPointF(w * 0.5, h * 0.55)]
        cx, cy = w * 0.5, h * 0.50
        rx, ry = w * 0.33, h * 0.25
        shift = math.pi / n if n % 2 == 0 else 0.0
        return [QPointF(cx + rx * math.cos(-math.pi / 2 + 2 * math.pi * i / n + shift),
                        cy + ry * math.sin(-math.pi / 2 + 2 * math.pi * i / n + shift))
                for i in range(n)]

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._seats:
            pos = event.position()
            n = len(self._seats)
            reach = (66.0 if n <= 3 else (54.0 if n <= 6 else 40.0)) / 2 + 10
            for i, center in enumerate(
                    self._positions(max(1, self.width()), max(1, self.height()))):
                dx, dy = pos.x() - center.x(), pos.y() - center.y()
                if dx * dx + dy * dy <= reach * reach:
                    self.seat_clicked.emit(i)
                    return
        super().mousePressEvent(event)

    def paintEvent(self, _event):
        w, h = max(1, self.width()), max(1, self.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        wall = QLinearGradient(0, 0, 0, h)
        wall.setColorAt(0.0, QColor("#fbf6ee"))
        wall.setColorAt(1.0, QColor("#f1e6d6"))
        p.fillRect(0, 0, w, h, QBrush(wall))
        p.fillRect(0, int(h * 0.74), w, h, QColor("#e2d0b8"))
        p.setPen(QPen(QColor("#d3bda0"), 3))
        p.drawLine(0, int(h * 0.74), w, int(h * 0.74))

        win = QRectF(w * 0.06, h * 0.07, w * 0.28, h * 0.22)
        sky = QLinearGradient(win.topLeft(), win.bottomLeft())
        sky.setColorAt(0.0, QColor("#cfe8f7"))
        sky.setColorAt(1.0, QColor("#eaf5fc"))
        p.setBrush(QBrush(sky))
        p.setPen(QPen(QColor("#c2cfd8"), 4))
        p.drawRoundedRect(win, 10, 10)

        table = QRectF(w * 0.18, h * 0.60, w * 0.64, h * 0.20)
        p.setBrush(QColor(70, 45, 30, 40))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(table.translated(0, h * 0.016))
        wood = QLinearGradient(table.topLeft(), table.bottomLeft())
        wood.setColorAt(0.0, QColor("#c99566"))
        wood.setColorAt(1.0, QColor("#a97247"))
        p.setBrush(QBrush(wood))
        p.setPen(QPen(QColor("#8b5e3c"), 3))
        p.drawEllipse(table)

        if not self._seats:
            p.setPen(QColor("#8a7f72"))
            f = QFont()
            f.setPointSize(11)
            p.setFont(f)
            p.drawText(QRectF(0, h * 0.36, w, 40),
                       Qt.AlignmentFlag.AlignCenter, "点「＋ 添加桌宠」选择桌宠")

        positions = self._positions(w, h)
        for i, pos in enumerate(positions):
            if i >= len(self._seats):
                break
            self._draw_seat(p, i, pos, w, h)
        p.end()

    def _draw_seat(self, p: QPainter, i: int, pos: QPointF, w: int, h: int):
        n = len(self._seats)
        d = 66.0 if n <= 3 else (54.0 if n <= 6 else 40.0)
        rect = QRectF(pos.x() - d / 2, pos.y() - d / 2, d, d)
        active = i == self._active
        if active:
            p.setBrush(QColor(255, 196, 120, 100))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rect.adjusted(-7, -7, 7, 7))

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
            f.setPointSizeF(max(10.0, d * 0.34))
            f.setBold(True)
            p.setFont(f)
            name = str(self._seats[i].get("name") or "?")
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name[:1])
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#f0a05a") if active else QColor("#ffffff"),
                      3.5 if active else 2.5))
        p.drawEllipse(rect)

        name = str(self._seats[i].get("name") or "桌宠")
        f = QFont()
        f.setPointSize(9 if n <= 6 else 7)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = max(56.0, min(w * 0.24, fm.horizontalAdvance(name) + 12))
        left = min(max(2.0, pos.x() - tw / 2), w - tw - 2)
        tag = QRectF(left, rect.bottom() + 4, tw, 18 if n <= 6 else 15)
        p.setBrush(QColor("#fffdf8"))
        p.setPen(QPen(QColor("#e0d3c0"), 1))
        p.drawRoundedRect(tag, 7, 7)
        p.setPen(QColor("#5b4a3a"))
        p.drawText(tag.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter,
                   fm.elidedText(name, Qt.TextElideMode.ElideRight,
                                 int(tag.width() - 8)))

        if active:
            bubble = QRectF(pos.x() - 32, rect.top() - 26, 64, 21)
            p.setBrush(QColor("#fff3d9"))
            p.setPen(QPen(QColor("#e8b06a"), 1))
            p.drawRoundedRect(bubble, 9, 9)
            p.setPen(QColor("#8a5a1f"))
            f3 = QFont()
            f3.setPointSize(8)
            p.setFont(f3)
            p.drawText(bubble, Qt.AlignmentFlag.AlignCenter, self._active_label)


class SeatPickerDialog(QDialog):
    """从候选池里为当前场景精确挑 N 席。"""

    def __init__(self, pool: list[dict], needed: int, selected_skus,
                 voice: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择席位")
        self.resize(520, 520)
        self.needed = max(1, int(needed))
        self.voice = bool(voice)
        self.selected: list[dict] = []
        chosen = {str(x) for x in (selected_skus or [])}
        lay = QVBoxLayout(self)
        tip = QLabel(
            f"本场需要 {self.needed} 席。"
            + ("席位数不足时会自动补「嘉宾」。" if self.needed > len(pool) else ""))
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#7b8798;")
        lay.addWidget(tip)
        hint = QLabel(
            "接口与音色直接沿用桌宠空间里的配置，选中即生效；"
            "要改请到桌宠空间统一修改。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9b7a4a;")
        lay.addWidget(hint)
        self.list_pool = QListWidget()
        if not pool:
            empty = QLabel(
                "候选池是空的：先在桌宠空间生成/保存一只桌宠，"
                "或直接选场景让它自动补嘉宾。")
            empty.setWordWrap(True)
            empty.setStyleSheet("color:#b0604a;")
            lay.addWidget(empty)
        for i, item in enumerate(pool):
            api = str(item.get("api_name") or "")
            if not item.get("chat"):
                api = "跟随全局"
            elif item.get("reason") == "缺少密钥":
                api = f"{api}（缺密钥）"
            voice_text = (str(item["card"].get("speaker_id") or "自定义音色")
                          if item.get("card") else "无音档")
            text = (f"{item['name']}  ·  {item['sku']}"
                    f"  ·  接口：{api}  ·  音色：{voice_text}")
            row = QListWidgetItem(text)
            row.setData(Qt.ItemDataRole.UserRole, item)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = ((item.get("key") or item["sku"]) in chosen
                       if chosen else i < self.needed)
            row.setCheckState(Qt.CheckState.Checked if checked
                              else Qt.CheckState.Unchecked)
            self.list_pool.addItem(row)
        self.list_pool.itemChanged.connect(self._refresh)
        lay.addWidget(self.list_pool, 1)
        self.count = QLabel("")
        lay.addWidget(self.count)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("确定")
        ok.setObjectName("primary")
        ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        self._refresh()

    def _picked(self) -> list[dict]:
        out = []
        for i in range(self.list_pool.count()):
            item = self.list_pool.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                data = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(data, dict):
                    out.append(data)
        return out

    def _refresh(self):
        picked = self._picked()
        self.count.setText(f"已选 {len(picked)}/{self.needed} 席")

    def _accept(self):
        picked = self._picked()
        if len(picked) > self.needed:
            QMessageBox.warning(self, "选择席位", f"最多选 {self.needed} 席。")
            return
        self.selected = picked
        self.accept()


class EntertainmentWorker(QThread):
    """复用 runtime.discuss；语音按席串行播，生成最多提前半轮。"""

    step = pyqtSignal(int, str)
    speech = pyqtSignal(dict)      # 每句语音开始播放：界面按进度显示文字
    reply = pyqtSignal(dict)
    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, agents, question, rounds, *, voice=False,
                 gate: PlaybackGate | None = None, players=None,
                 avg_audio_seconds: float = 6.0,
                 max_tokens: int | None = None, until_done: bool = False,
                 until_rounds: int | None = None, start_round: int = 1,
                 carry=None, web_search: bool = False, parent=None):
        super().__init__(parent)
        self.agents = list(agents)
        self.question = question
        self.rounds = max(1, min(policy.MAX_ROUNDS, int(rounds or 1)))
        self.until_rounds = until_rounds
        self.start_round = max(1, int(start_round or 1))
        self.carry = list(carry or [])
        self.voice = bool(voice)
        self.gate = gate
        self.players = dict(players or {})
        self.avg_audio_seconds = avg_audio_seconds
        # 允许提前生成的条数：最多半轮（不含正在播的那条）。
        # 名额在生成前占用、播完释放，所以「已生成 + 正在生成」的提前量
        # 严格不超过半轮；中途停止不会把整场都跑完、白烧 token。
        self.play_window = max(1, len(self.agents) // 2)
        self._pending = 0
        self._pending_cv = threading.Condition()
        self._play_q: queue.Queue = queue.Queue(maxsize=self.play_window)
        self._play_thread: threading.Thread | None = None
        # 蒸馏会额外调用一次模型；放到后台串行做，不能卡住生成/播放。
        self._distill_q: queue.Queue = queue.Queue()
        self._distill_thread: threading.Thread | None = None
        # 同一条文本只预热一次，避免多次入队时反复起线程。
        self._prewarm_lock = threading.Lock()
        self._prewarm_inflight: set[tuple[int, str]] = set()
        self.max_tokens = clamp_max_tokens(max_tokens) if max_tokens else None
        self.until_done = bool(until_done)
        self.web_search = bool(web_search)
        self._search_block = ""
        self._stop = False
        self._cancel = CancelToken()
        # 散会写印象用：不依赖记忆开关，本场每条实际发言都留一份。
        self._turns: list[dict] = []
        self._index = 0
        self._last_agent: dict | None = None
        self._session_id = f"ent-{id(self)}-{self.start_round}"
        self._slot_count = 0
        self._topic = memory_writer.redact(question, 80)

    def _agent_id(self, agent: dict | None) -> tuple[str, str]:
        if not isinstance(agent, dict):
            return "", ""
        return (str(agent.get("sku") or ""), str(agent.get("stem") or ""))

    def _name_map(self) -> dict[str, str]:
        """内部 id → 显示名：蒸馏 prompt 与散会摘要都用这个名字。"""
        out: dict[str, str] = {}
        for agent in self.agents:
            sku, stem = self._agent_id(agent)
            if not sku:
                continue
            name = str(agent.get("name") or sku)
            out[sku] = name
            out[f"{sku}::{stem}"] = name
            out[f"{sku}--{stem}"] = name
        return out

    def _remember_meeting(self) -> None:
        """散会兜底：不调模型，也给每只参会桌宠留一条会议摘要。"""
        try:
            self._write_impressions()
        except Exception:          # noqa: BLE001 —— 印象失败不影响散会
            pass
        try:
            agents = [a for a in self.agents
                      if memory_writer.auto_write_enabled(a.get("cfg") or {})]
            if not agents:
                return
            memory_writer.write_meeting_digest(
                self._session_id, agents, topic=self._topic,
                names=self._name_map())
        except Exception:          # noqa: BLE001 —— 记忆失败不影响散会
            pass

    def _peer_context(self, agent: dict, previous: dict | None) -> str:
        """把「上一位说话者」的心数、口吻与印象注入到本轮提问。

        这样桌宠下次遇到对方时，会按上次留下的印象决定怎么开口；
        首位发言者没有「上一位」，就把同场其他人的档案一起带上。
        """
        cfg = agent.get("cfg") or {}
        if not relation_enabled(cfg):
            return ""
        sku, stem = self._agent_id(agent)
        if not sku:
            return ""
        if previous is not None and self._agent_id(previous)[0]:
            peers = [previous]
        else:
            peers = [a for a in self.agents
                     if self._agent_id(a)[0]
                     and self._agent_id(a) != (sku, stem)]
        if not peers:
            return ""
        data = ensure_relations(
            sku, stem, [self._agent_id(p) for p in peers])
        hearts = data.get("hearts") or {}
        lines = []
        for peer in peers:
            tkey = target_key(*self._agent_id(peer))
            if not tkey or tkey not in hearts:
                continue
            name = str(peer.get("name") or tkey)
            block = peer_line(data, tkey, name=name)
            if block:
                lines.append(block)
        return "\n".join(lines)

    @staticmethod
    def _first_clause(text: str, limit: int = 26) -> str:
        value = str(text or "").strip()
        for mark in "。！？!?；;\n":
            if mark in value:
                value = value.split(mark, 1)[0]
        return value.strip()[:limit]

    def _impression_text(self, agent: dict, peer: dict,
                         slots: list[dict]) -> str:
        """按本场实际槽位写一句印象；只陈述发生过的话，不编情绪。"""
        sku, _ = self._agent_id(agent)
        psku, _ = self._agent_id(peer)
        if not sku or not psku:
            return ""
        their = [s for s in slots
                 if s.get("speaker") == psku and s.get("say")]
        mine = [s for s in slots
                 if s.get("speaker") == sku and s.get("target") == psku]
        if not their and not mine:
            return ""
        their_acts = [s.get("act") for s in their]
        their_clash = any(a in ("conflict", "jeer") for a in their_acts)
        their_warm = any(a == "support" for a in their_acts)
        if their_clash and not their_warm:
            desc = "对方顶过嘴"
        elif their_warm and not their_clash:
            desc = "对方接得上话"
        elif their_clash and their_warm:
            desc = "对方有来有回"
        else:
            desc = "一起聊过" if mine else "一起在场"
        topic = next((str(s.get("topic") or "") for s in slots
                      if s.get("topic")), "") or self._topic
        head = f"聊「{topic}」时" if topic else "刚才"
        who = str(peer.get("name") or "对方")
        quote = self._first_clause(their[-1].get("say")) if their else ""
        tail = f"{who}说「{quote}」" if quote else f"{who}没怎么开口"
        return f"{head}{desc}；{tail}。"

    def _write_impressions(self) -> None:
        """散会写印象：每只桌宠对每位同场者留一句，下次相遇注入。"""
        if not self.agents:
            return
        slots = memory_writer.load_slots(self._session_id) or self._turns
        if not slots:
            return
        cache: dict[tuple[str, str], dict] = {}
        dirty: set[tuple[str, str]] = set()
        for agent in self.agents:
            cfg = agent.get("cfg") or {}
            if not relation_enabled(cfg):
                continue
            sku, stem = self._agent_id(agent)
            if not sku:
                continue
            scope = (sku, stem)
            data = cache.get(scope)
            if data is None:
                data = ensure_relations(
                    sku, stem, [self._agent_id(a) for a in self.agents])
                cache[scope] = data
            for peer in self.agents:
                if peer is agent:
                    continue
                psku, pstem = self._agent_id(peer)
                tkey = target_key(psku, pstem)
                if not tkey or tkey not in (data.get("hearts") or {}):
                    continue
                text = self._impression_text(agent, peer, slots)
                if text and set_impression(data, tkey, text):
                    dirty.add(scope)
        for scope in dirty:
            save_relations(cache[scope])

    def _relation_turn(self, agent: dict, previous: dict | None,
                       text: str) -> None:
        """v0.5.1：只在信号命中的事件轮写关系；无 target / 寒暄轮零写入。"""
        cfg = agent["cfg"]
        if not relation_enabled(cfg):
            return
        sku, stem = self._agent_id(agent)
        if not sku:
            return
        target = self._agent_id(previous) if previous else ("", "")
        if not target[0]:
            return
        tkey = target_key(*target)
        data = ensure_relations(sku, stem, [target])
        stance = _stance(text)
        if stance == "disagree" or conflict_signal(text):
            kind, delta = "conflict", -50
        elif stance == "agree":
            kind, delta = "support", 50
        else:
            return                      # 没表态 → 不改内容、不刷新 mtime
        if not claim_signal(data, tkey, kind, self._session_id):
            return                      # 同场同类信号已用过，不重复刷
        apply_affinity_delta(data, tkey, delta)
        apply_familiarity(data, tkey, 1)
        note_calm(data, tkey, self._session_id, need=3)
        familiarity = (data.get("familiarity") or {}).get(tkey)
        familiarity = familiarity if isinstance(familiarity, int) else 0
        hearts = hearts_of(data, tkey)
        for entry in load_lore(*target):
            if entry.get("source") == "inferred":
                continue
            if hearts < int(entry.get("min_hearts") or 0):
                continue
            if familiarity < int(entry.get("min_familiarity") or 0):
                continue
            if unlock_lore(data, entry.get("id")):
                break
        save_relations(data)

    def _distill(self, agent: dict, prompt: str) -> str:
        cfg = self._agent_cfg(agent)
        result = complete_once(
            cfg, "你是记忆整理器，只输出严格 JSON。",
            [{"role": "user", "content": prompt}],
            sku=str(agent.get("sku") or ""),
            stem=str(agent.get("stem") or ""))
        return str((result or {}).get("content") or "")

    def _act_of(self, text: str) -> str:
        stance = _stance(text)
        if stance == "disagree" or conflict_signal(text):
            return "jeer" if any(w in text for w in
                                 ("呵呵", "就这", "嘲讽", "笑死")) else "conflict"
        if stance == "agree":
            return "support"
        return "neutral"

    def _memory_turn(self, agent: dict, previous: dict | None,
                     user: str, text: str) -> None:
        """v0.5.1：每轮 0 调用写热层槽位；累计 N 条才蒸馏一次。"""
        cfg = agent["cfg"]
        if not memory_writer.auto_write_enabled(cfg):
            return
        sku, stem = self._agent_id(agent)
        if not sku:
            return
        self._slot_count += 1
        target = self._agent_id(previous)
        total = memory_writer.append_turn(
            self._session_id, self._slot_count, sku,
            target=target[0], act=self._act_of(text), stance=_stance(text),
            topic=self._topic, raw=f"#{self._slot_count}", detail=text)
        if total <= 0:
            return
        every = memory_writer.distill_every(cfg)
        if total % every:
            return
        self._queue_distill(agent, every)

    def _queue_distill(self, agent: dict, need: int) -> None:
        """把蒸馏排到后台单线程：它会多调一次模型，不能挡住发言。"""
        if self._distill_thread is None:
            self._distill_thread = threading.Thread(
                target=self._distill_loop, name="entertainment-distill",
                daemon=True)
            self._distill_thread.start()
        self._distill_q.put((agent, need))

    def _distill_loop(self) -> None:
        while True:
            task = self._distill_q.get()
            if task is None:
                return
            agent, need = task
            try:
                memory_writer.distill_meeting(
                    self._session_id,
                    [self._agent_id(a) for a in self.agents],
                    lambda prompt: self._distill(agent, prompt), need=need,
                    names=self._name_map())
            except Exception:          # noqa: BLE001 —— 蒸馏失败不影响散会
                pass

    def _ensure_pool(self) -> None:
        """新桌宠入池：对 owner 与本次所有席位双侧各置 2。"""
        if not self.agents:
            return
        if not relation_enabled(self.agents[0].get("cfg") or {}):
            return
        peers = [self._agent_id(a) for a in self.agents]
        for agent in self.agents:
            sku, stem = self._agent_id(agent)
            if not sku:
                continue
            others = [p for p in peers if p != (sku, stem) and p[0]]
            ensure_relations(sku, stem, others)

    def _agent_cfg(self, agent: dict) -> dict:
        """按本次设置补 token 上限；支持服务端联网的接口顺带打开搜索字段。"""
        cfg = agent["cfg"]
        chat = dict(cfg.get("chat") or {})
        if self.max_tokens:
            chat["max_tokens"] = self.max_tokens
        if self.web_search and search_host_supported(
                str(chat.get("base_url") or "")):
            chat["search"] = True
        return dict(cfg, chat=chat)

    def cancel(self):
        self._stop = True
        self._cancel.cancel()
        if self.gate is not None:
            self.gate.cancel()
        with self._pending_cv:
            self._pending_cv.notify_all()

    def _play_serial(self, agent: dict, text: str,
                     round_no: int | None = None,
                     extra: dict | None = None) -> str:
        """播放一段并等完成/超时；返回门禁结果，用于标记未完成。

        ``extra`` 会并进 ``speech`` 事件（主持收尾用来带 stopped / errors）。
        """
        if agent.get("muted"):
            return "muted"
        if not (self.voice and self.gate is not None) or self._stop:
            return ""
        sku = str(agent.get("sku") or "")
        player = self.players.get(str(agent.get("key") or sku))
        if player is None:
            return "no_player"
        duration = max(1.0, 0.06 * len(text) + 0.6)
        token = self.gate.begin(sku, duration=duration)

        def on_chunk(index: int, chunk: str, total: int,
                     duration: float = 0.0) -> None:
            # 当前这条已经合成完、马上出声：让下一条在播放期间先合成好，
            # 说完就能直接接上，不再等 TTS。
            self._prewarm_next()
            event = {
                "round": round_no, "agent": agent["name"],
                "index": index, "total": total, "text": chunk,
                "duration": duration}
            if extra:
                event.update(extra)
            self.speech.emit(event)

        ok = False
        try:
            ok = bool(player.play(
                text, sku, token=token,
                on_mark=lambda: self.gate.on_mark(),
                on_chunk=on_chunk,
                on_done=lambda: self.gate.complete(token),
                on_error=lambda _exc: None))
        except Exception:              # noqa: BLE001 —— 播放失败回退文本
            ok = False
        if not ok:
            self.gate.cancel()
            return "playback_failed"
        return self.gate.wait()

    def _acquire_slot(self) -> bool:
        """生成前占一个名额：播放中的那条 + 最多半轮的提前量。"""
        with self._pending_cv:
            while self._pending >= self.play_window + 1:
                if self._stop:
                    return False
                self._pending_cv.wait(0.2)
            if self._stop:
                return False
            self._pending += 1
            return True

    def _release_pending(self) -> None:
        """一条播完（或生成失败）后释放名额，唤醒等在窗口外的生成。"""
        with self._pending_cv:
            self._pending = max(0, self._pending - 1)
            self._pending_cv.notify_all()

    def _enqueue_playback(self, agent: dict, text: str,
                          round_no: int | None) -> bool:
        """入队一条已生成的发言；名额已在生成前占好，这里只排队。"""
        while True:
            if self._stop:
                return False
            try:
                self._play_q.put((agent, text, round_no), timeout=0.2)
                break
            except queue.Full:
                continue
        # 新条目入队时队首就是下一条要播的：立刻预热，不必等它开始播。
        self._prewarm_next()
        return True

    def _prewarm_next(self) -> None:
        """把队首下一条的音频先合成好，播放期间完成，消掉条间空档。"""
        if self._stop:
            return
        try:
            with self._play_q.mutex:
                if not self._play_q.queue:
                    return
                agent, text, _round = self._play_q.queue[0]
        except (AttributeError, TypeError, ValueError):
            return
        if agent.get("muted"):
            return
        player = self.players.get(
            str(agent.get("key") or agent.get("sku") or ""))
        prewarm = getattr(player, "prewarm", None)
        if not callable(prewarm):
            return
        key = (id(player), text)
        with self._prewarm_lock:
            if key in self._prewarm_inflight:
                return
            self._prewarm_inflight.add(key)

        def work() -> None:
            try:
                prewarm(text)
            finally:
                with self._prewarm_lock:
                    self._prewarm_inflight.discard(key)

        threading.Thread(target=work, name="entertainment-prewarm",
                         daemon=True).start()

    def _prewarm_summary(self, text: str) -> None:
        """主持收尾的语音先在后台合成，其余发言播完就能直接接上。"""
        if not text or not self.agents:
            return
        host = self.agents[0]
        player = self.players.get(
            str(host.get("key") or host.get("sku") or ""))
        prewarm = getattr(player, "prewarm", None)
        if not callable(prewarm):
            return
        threading.Thread(target=prewarm, args=(text,),
                         name="entertainment-prewarm", daemon=True).start()

    def _play_loop(self) -> None:
        """单线程按顺序出声；一条播完再回执，文字随语音进度出现。"""
        while True:
            task = self._play_q.get()
            if task is None:
                return
            try:
                agent, text, round_no = task
                if self._stop:
                    continue
                playback = self._play_serial(agent, text, round_no)
                if self._stop:
                    playback = playback or "cancelled"
                self.reply.emit({
                    "round": round_no, "agent": agent["name"],
                    "text": text, "error": False, "playback": playback})
            finally:
                self._release_pending()

    def _start_playback(self) -> None:
        self._play_thread = threading.Thread(
            target=self._play_loop, name="entertainment-playback",
            daemon=True)
        self._play_thread.start()

    def _drain_playback(self) -> None:
        """等队列里的发言播完；返回后不会再有新的 reply 事件。"""
        thread, self._play_thread = self._play_thread, None
        if thread is None:
            return
        while thread.is_alive():
            try:
                self._play_q.put(None, timeout=0.2)
                break
            except queue.Full:
                continue
        thread.join()

    def _host_summary(self, result: dict) -> str:
        """主持收尾：只依据最后一轮，用一两句接话；停止后不再调用。

        单人场景只有一位，自己给自己收尾没有意义，直接跳过。
        """
        if self._stop or len(self.agents) < 2:
            return ""
        rounds = result.get("rounds") or []
        if not rounds or not isinstance(rounds[-1], dict):
            return ""
        latest = rounds[-1]
        host = self.agents[0]
        lines = [f"话题：{self.question}", f"当前时间：{now_line()}",
                 f"第 {latest.get('round')} 轮："]
        for reply in latest.get("replies") or []:
            if isinstance(reply, dict) and reply.get("text"):
                lines.append(f"- {reply.get('agent')}：{reply['text'][:300]}")
        lines.append("你是这场闲聊的主持人。用一两句话收个尾，像朋友接话；"
                     "不要复述过程，不要下裁决，不要写「结论：」。")
        cfg = host["cfg"]
        try:
            text = "".join(chunk for chunk in stream_chat(
                cfg, policy.system_prompt(
                    str(host.get("sku") or ""), cfg,
                    stem=str(host.get("stem") or "")),
                [{"role": "user", "content": "\n".join(lines)}],
                sku=str(host.get("sku") or ""),
                stem=str(host.get("stem") or ""),
                task="chat", cancel=self._cancel) if chunk)
        except Exception:              # noqa: BLE001 —— 收尾失败不影响会话
            return ""
        summary = policy.sanitize_reply(text)
        if summary:
            try:
                record_usage(cfg, "entertainment", "\n".join(lines), summary)
            except Exception:          # noqa: BLE001 —— 计量失败不影响输出
                pass
        return summary

    def run(self):
        self._start_playback()
        try:
            self._ensure_pool()
            if self.web_search and self.agents:
                try:
                    from . import web_search as ws
                except ImportError:
                    import web_search as ws
                try:
                    self._search_block = ws.research(
                        self.agents[0]["cfg"], self.question)
                except Exception:      # noqa: BLE001 —— 检索失败不拦讨论
                    self._search_block = ""

            def runner(prompt):
                if self._stop:
                    raise RuntimeError("已取消")
                if not self._acquire_slot():
                    raise RuntimeError("已取消")
                try:
                    if self._search_block:
                        prompt = f"{self._search_block}\n\n{prompt}"
                    agent = self.agents[self._index % len(self.agents)]
                    self._index += 1
                    seat_no = self._index
                    self.step.emit(seat_no, agent["name"])
                    cfg = self._agent_cfg(agent)
                    sku = str(agent.get("sku") or "")
                    stem = str(agent.get("stem") or "")
                    previous = self._last_agent
                    self._last_agent = agent
                    rel_block, lore_block = context_blocks(
                        cfg, sku, stem, prompt)
                    if previous is not None:
                        exposure = mutual_exposure_block(
                            cfg, self._agent_id(agent),
                            self._agent_id(previous))
                        if exposure:
                            prompt = f"{exposure}\n\n{prompt}"
                    peer = self._peer_context(agent, previous)
                    if peer:
                        prompt = f"{peer}\n\n{prompt}"
                    sys_msg = policy.system_prompt(
                        sku, cfg, stem=stem, relation_block=rel_block,
                        lore_block=lore_block)
                    round_no = (self.start_round - 1
                                + (seat_no - 1) // len(self.agents) + 1)
                    try:
                        text = "".join(
                            token for token in stream_chat(
                                cfg, sys_msg,
                                [{"role": "user", "content": prompt}],
                                sku=sku, stem=stem,
                                task=agent.get("task") or "chat",
                                cancel=self._cancel) if token)
                        text = policy.sanitize_reply(
                            guard_reply(text, sku, cfg, stem=stem))
                        if self._stop:
                            raise RuntimeError("已取消")
                        if not text:
                            raise RuntimeError("发言为空")
                        self._relation_turn(agent, previous, text)
                        self._memory_turn(agent, previous, prompt, text)
                        self._turns.append({
                            "speaker": sku,
                            "target": self._agent_id(previous)[0]
                            if previous else "",
                            "act": self._act_of(text),
                            "topic": self._topic,
                            "say": text,
                        })
                        record_usage(cfg, "entertainment", prompt, text)
                    except Exception as exc:   # noqa: BLE001 —— 失败也要让用户看见
                        self.reply.emit({
                            "round": round_no, "agent": agent["name"],
                            "text": "", "error": True,
                            "error_msg": "已取消" if self._stop else str(exc)})
                        raise
                    if not self._enqueue_playback(agent, text, round_no):
                        raise RuntimeError("已取消")
                    return {"text": text}
                except Exception:
                    self._release_pending()
                    raise

            result = discuss(
                self.question, self.agents, runner, rounds=self.rounds,
                max_agents=len(self.agents), entertainment=True,
                until_done=self.until_done,
                until_rounds=self.until_rounds,
                start_round=self.start_round,
                carry=self.carry or None,
                should_stop=lambda: self._stop)
            result = result if isinstance(result, dict) else {}
            if self._stop:
                result.update(stopped=True, reason="stopped")
            # 散会兜底记忆：短会不足蒸馏阈值也不会「一点都记不住」。
            self._remember_meeting()
            summary = self._host_summary(result)
            if summary:
                result["host_summary"] = summary
                # 收尾语音和剩余发言并行合成，散会时不用再等 TTS。
                self._prewarm_summary(summary)
            self._drain_playback()
            if summary and not self._stop and self.agents:
                status = self._play_serial(
                    self.agents[0], summary, 0,
                    extra={"stopped": bool(result.get("stopped")),
                           "errors": int(result.get("errors") or 0)})
                if status:
                    result["host_summary_playback"] = status
                if status not in ("", "muted", "no_player"):
                    result["host_summary_spoken"] = True
            self.done.emit(result)
        except Exception as exc:       # noqa: BLE001 —— 网络 / 配置错误回窗口
            self._remember_meeting()
            self._drain_playback()
            if self._stop:
                self.done.emit({"stopped": True, "reason": "stopped",
                                "rounds": [], "transcript": []})
            else:
                self.failed.emit(str(exc))


class EntertainmentHistoryDialog(QDialog):
    """第三套历史：只读展示；「沿用」只恢复场景、角色与音色。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("娱乐讨论历史")
        self.resize(760, 560)
        self.picked: dict | None = None
        self.resume = False
        self.sessions = load_sessions(meeting_type="entertainment")[:20]
        lay = QVBoxLayout(self)
        self.list_sessions = QListWidget()
        for item in self.sessions:
            names = "、".join(p.get("name", "") for p in
                             item.get("participants") or [])
            scene = voice_card.scene_label(item.get("scene"))
            self.list_sessions.addItem(
                f"【{item.get('at', '')}】{scene} · {item.get('question', '')}"
                f"  ·  {names or '—'}")
        self.list_sessions.currentRowChanged.connect(self._preview)
        lay.addWidget(self.list_sessions, 1)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        lay.addWidget(self.out, 2)
        row = QHBoxLayout()
        self.btn_use = QPushButton("沿用这次配置")
        self.btn_use.setEnabled(False)
        self.btn_use.clicked.connect(self._use)
        row.addWidget(self.btn_use)
        self.btn_resume = QPushButton("从下一轮继续")
        self.btn_resume.setEnabled(False)
        self.btn_resume.setToolTip("恢复场景与席位，接着最后一轮往下讨论")
        self.btn_resume.clicked.connect(self._resume_next)
        row.addWidget(self.btn_resume)
        self.btn_export = QPushButton("导出 Markdown…")
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._export)
        row.addWidget(self.btn_export)
        row.addStretch(1)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)
        if self.sessions:
            self.list_sessions.setCurrentRow(0)
        else:
            self.out.setPlainText("暂无娱乐讨论记录。")

    def _preview(self, row: int):
        if not 0 <= row < len(self.sessions):
            self.btn_use.setEnabled(False)
            self.btn_resume.setEnabled(False)
            self.btn_export.setEnabled(False)
            return
        self.btn_use.setEnabled(True)
        self.btn_resume.setEnabled(bool(self.sessions[row].get("rounds_data")))
        self.btn_export.setEnabled(True)
        item = self.sessions[row]
        lines = [f"【{item.get('at', '')}】{item.get('question', '')}",
                 f"场景：{voice_card.scene_label(item.get('scene'))} · "
                 f"轮次：{item.get('rounds', 1)} · "
                 f"语音：{'开' if item.get('voice') else '关'}"]
        for rnd in item.get("rounds_data") or []:
            for reply in rnd.get("replies") or []:
                lines.append(
                    f"  [{reply.get('agent', '')}] {reply.get('text', '')}")
        self.out.setPlainText("\n".join(lines))

    def _use(self):
        row = self.list_sessions.currentRow()
        if 0 <= row < len(self.sessions):
            self.picked = self.sessions[row]
            self.resume = False
            self.accept()

    def _resume_next(self):
        row = self.list_sessions.currentRow()
        if 0 <= row < len(self.sessions):
            self.picked = self.sessions[row]
            self.resume = True
            self.accept()

    def _export(self):
        row = self.list_sessions.currentRow()
        if not 0 <= row < len(self.sessions):
            return
        item = self.sessions[row]
        try:
            from .meeting_history_store import session_markdown
        except ImportError:
            from meeting_history_store import session_markdown
        stamp = str(item.get("at") or "").replace(":", "-").replace("/", "-")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出娱乐讨论记录", f"娱乐讨论_{stamp}.md",
            "Markdown (*.md);;文本 (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(session_markdown(item), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "导出", f"写入失败：{exc}")
            return
        QMessageBox.information(self, "导出", f"已导出到：{path}")


class EntertainmentRoomDialog(QDialog):
    """娱乐讨论窗口：左侧场景桌宠，右侧话题与聊天记录。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("娱乐讨论（语音）")
        self.resize(1080, 760)
        self.setMinimumSize(900, 660)
        self._worker = None
        self._gate = None
        self._players: dict = {}
        self._seats: list[dict] = []
        self._seat_png: dict[str, str] = {}
        self._agent_names: list[str] = []
        self._resume_prior: list[dict] = []   # 续跑时已有的轮次
        self._resume_round = 1
        self._avatar_cache: dict[str, str] = {}
        self._preview_worker = None

        self.cfg = load_agent_config()
        conf = self.cfg.get("entertainment") or {}
        conf = conf if isinstance(conf, dict) else {}
        self.voice_capable = tts_adapter.QwenTTSPlayer.available()
        self.voice_default = (
            conf.get("voice", True) is not False and self.voice_capable)
        self._voice_pref = self.voice_default   # 用户偏好；嘉宾补位时不丢
        self._syncing_voice = False
        self._scene_id = str(conf.get("scene") or "duo")
        if self._scene_id not in {sid for sid, _n, _s in voice_card.SCENES}:
            self._scene_id = "duo"
        try:
            self.until_rounds = int(conf.get("until_rounds") or 8)
        except (TypeError, ValueError):
            self.until_rounds = 8
        self.until_rounds = max(1, min(50, self.until_rounds))

        root = QVBoxLayout(self)
        head = QLabel("娱乐讨论（语音）")
        head.setStyleSheet("font-size:18px;font-weight:800;")
        root.addWidget(head)
        tip = QLabel(
            "5 个内置场景：单人 / 双人 / 三人 / 六人 / 十二人。语音开时"
            "严格等上一句播完再问下一席；候选桌宠与桌宠空间同步。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#7b8798;")
        root.addWidget(tip)

        head_row = QHBoxLayout()
        who = QLabel("参会桌宠")
        who.setStyleSheet("font-weight:700;")
        head_row.addWidget(who)
        self.lbl_seats = QLabel("还没有桌宠")
        self.lbl_seats.setWordWrap(True)
        self.lbl_seats.setStyleSheet("color:#7b8798;")
        head_row.addWidget(self.lbl_seats, 1)
        self.btn_pick = QPushButton("＋ 添加桌宠")
        self.btn_pick.clicked.connect(self._pick_seats)
        head_row.addWidget(self.btn_pick)
        root.addLayout(head_row)

        main = QHBoxLayout()
        main.setSpacing(14)
        root.addLayout(main, 1)

        # ---------- 左：场景与桌宠 ----------
        left = QVBoxLayout()
        left.setSpacing(8)
        scene_row = QHBoxLayout()
        scene_row.addWidget(QLabel("场景"))
        self.cb_scene = QComboBox()
        for sid, name, seats in voice_card.SCENES:
            self.cb_scene.addItem(f"{name} · {seats} 席", sid)
        index = self.cb_scene.findData(self._scene_id)
        self.cb_scene.setCurrentIndex(max(0, index))
        self.cb_scene.currentIndexChanged.connect(self._on_scene_changed)
        scene_row.addWidget(self.cb_scene, 1)
        left.addLayout(scene_row)

        self.scene = EntertainmentScene()
        self.scene.seat_clicked.connect(self._edit_seat)
        left.addWidget(self.scene, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("轮数"))
        self.cb_rounds = QComboBox()
        for n in range(1, policy.MAX_ROUNDS + 1):
            self.cb_rounds.addItem(f"最多 {n} 轮", n)
        self.cb_rounds.addItem(
            f"讨论到底（最多 {self.until_rounds} 轮）", 0)
        self.cb_rounds.setToolTip(
            "讨论到底：每轮后确认是否达成统一结论，提前收敛即停")
        try:
            rounds = int(conf.get("max_rounds") or 3)
        except (TypeError, ValueError):
            rounds = 3
        rounds = max(1, min(policy.MAX_ROUNDS, rounds))
        target = -1 if conf.get("until_done") else rounds
        index = self.cb_rounds.findData(0 if target < 0 else target)
        self.cb_rounds.setCurrentIndex(max(0, index))
        self.cb_rounds.currentIndexChanged.connect(self._refresh_estimate)
        row.addWidget(self.cb_rounds)

        row.addWidget(QLabel("Token 上限"))
        self.token_picker = TokenLimitPicker()
        self.token_picker.combo.setToolTip(
            "每只桌宠单次发言最多生成多少 token；常用档位或自定义")
        try:
            saved_tokens = int(conf.get("max_tokens") or 1024)
        except (TypeError, ValueError):
            saved_tokens = 1024
        self.token_picker.set_value(saved_tokens)
        self.token_picker.changed.connect(self._refresh_estimate)
        row.addWidget(self.token_picker)

        self.cb_search = QCheckBox("联网")
        self.cb_search.setToolTip(
            "本机配置了联网搜索时全桌共用一次检索；"
            "支持服务端联网的接口另开搜索字段，不支持的自动跳过")
        self.cb_search.setChecked(conf.get("search") is True)
        row.addWidget(self.cb_search)

        self.chk_voice = QCheckBox("语音（按席依次播放）")
        self.chk_voice.setChecked(self.voice_default)
        self.chk_voice.toggled.connect(self._on_voice_toggled)
        if not self.voice_capable:
            self.chk_voice.setEnabled(False)
            self.chk_voice.setToolTip(
                "未检测到 Qwen3-TTS（隔离 venv / 模型 / 播放器）")
        row.addWidget(self.chk_voice)
        row.addStretch(1)
        left.addLayout(row)

        self.estimate = QLabel("")
        self.estimate.setStyleSheet("color:#7b8798;")
        left.addWidget(self.estimate)

        btns = QHBoxLayout()
        self.btn_history = QPushButton("历史记录")
        self.btn_history.clicked.connect(self._show_history)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.reject)
        self.btn_cancel = QPushButton("停止")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_go = QPushButton("开始讨论")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._start)
        btns.addWidget(self.btn_history)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_go)
        left.addLayout(btns)
        main.addLayout(left, 5)

        # ---------- 右：话题与聊天框 ----------
        right = QVBoxLayout()
        right.setSpacing(8)
        self.ed_question = QPlainTextEdit()
        self.ed_question.setPlaceholderText(
            "例如：今天先做哪件事？这个功能要不要默认开启？")
        self.ed_question.setMinimumHeight(86)
        right.addWidget(self.ed_question)
        self.chat = QTextBrowser()
        self.chat.setOpenExternalLinks(False)
        self.chat.setStyleSheet(
            "QTextBrowser{background:#fffdf9;border:1px solid #e6dccd;"
            "border-radius:10px;padding:8px;}")
        right.addWidget(self.chat, 1)
        self.status = QLabel("")
        self.status.setStyleSheet("color:#7b8798;")
        right.addWidget(self.status)
        main.addLayout(right, 6)

        self._pool = build_pool(self.cfg, conf.get("pool"))
        self._picked = False                 # 刚打开时席位为空，等用户来选
        self._live_bubble = None             # 正在按播放进度逐字显示的回复
        self._live_seq = 0
        self._closing_announced = False      # 「已结束」系统行是否已随收尾语音落下
        self._type_timer = QTimer(self)      # 按音频时长逐字显示
        self._type_timer.setInterval(40)
        self._type_timer.timeout.connect(self._tick_live_text)
        self._rebuild_seats([])
        self._refresh_estimate()
        self._welcome()

    # ---------- 场景 / 席位 ----------
    def _on_scene_changed(self, _index: int):
        self._scene_id = str(self.cb_scene.currentData() or "duo")
        # 换场景时保留已经选过的桌宠，其余用嘉宾补齐；没选过就保持空桌
        keep = [str(s.get("key") or s["sku"]) for s in self._seats
                if not s.get("guest")]
        self._rebuild_seats(keep)

    def _needed(self) -> int:
        return voice_card.scene_seats(self._scene_id)

    def _rebuild_seats(self, skus=None, names=None):
        """按场景席位数重建：先取指定 SKU，再用嘉宾补齐。

        刚打开时还没有选过桌宠（``_picked=False``，``skus`` 为空）就保持空桌，
        等用户从「换人」里挑；选过之后再换场景只补嘉宾，不再自动塞满。
        """
        needed = self._needed()
        wanted = [str(x) for x in (skus or [])]
        if not wanted and not names and not self._picked:
            self._seats = []
            self._render_scene()
            self._update_seat_ui()
            return
        by_key = {str(p.get("key") or p["sku"]): p for p in self._pool}
        by_name = {}
        for item in self._pool:
            by_name.setdefault(str(item["name"]), item)
        name_map = dict(zip(wanted, [str(x) for x in (names or [])]))
        if not wanted and names:
            wanted = [str(x) for x in names]        # 历史记录只存了名字
        chosen: list[dict] = []
        used: set[str] = set()
        for key in wanted:
            found = by_key.get(key) or by_name.get(key)
            if found is not None and found["key"] not in used:
                chosen.append(dict(found))
                used.add(found["key"])
            elif voice_card.valid_sku(key.split("::")[0]) and len(chosen) < needed:
                sku = key.split("::")[0]
                stem = key.split("::")[1] if "::" in key else ""
                chosen.append({
                    "sku": sku, "stem": stem, "key": key,
                    "name": name_map.get(key) or stem or _seat_name(self.cfg, sku),
                    "png": _pet_png(sku),
                    "card": voice_card.load_voice_card(sku, stem=stem)})
                used.add(key)
            elif key and len(chosen) < needed:
                seat = {"sku": f"guest_{len(chosen) + 1}", "stem": "",
                        "key": f"guest_{len(chosen) + 1}",
                        "name": name_map.get(key) or "嘉宾",
                        "card": None, "guest": True}
                chosen.append(seat)
                used.add(seat["sku"])
        guest_no = 1
        while len(chosen) < needed:
            sku = f"guest_{guest_no}"
            guest_no += 1
            if sku in used:
                continue
            chosen.append({"sku": sku, "stem": "", "key": sku,
                           "name": f"嘉宾 {guest_no - 1}",
                           "card": None, "guest": True})
            used.add(sku)
        self._seats = chosen[:needed]
        self._render_scene()
        self._update_seat_ui()

    def _render_scene(self):
        self._seat_png = {
            str(s.get("name") or ""): str(s.get("png") or "")
            for s in self._seats}
        self.scene.set_seats([
            {"name": s["name"],
             "png": s.get("png") or _pet_png(s["sku"])}
            for s in self._seats])

    def _update_seat_ui(self):
        if not self._seats:
            self.lbl_seats.setText(
                "还没有桌宠；点右上「＋ 添加桌宠」从桌宠空间里挑。")
        else:
            names = "、".join(s["name"] for s in self._seats)
            self.lbl_seats.setText(
                f"{len(self._seats)}/{self._needed()} 席：{names}")
        missing = sum(1 for s in self._seats if not s.get("card"))
        real = any(not s.get("guest") for s in self._seats)
        if missing and self.chk_voice.isChecked():
            self._set_voice_checked(False)
            self.status.setText(
                f"本场有 {missing} 个席位没有音档，已暂时切回纯文本。"
                "桌宠的音色在桌宠空间配置；嘉宾可点头像选内置音色。")
        elif (not missing and self.voice_capable and self._voice_pref
              and not self.chk_voice.isChecked()):
            self._set_voice_checked(True)   # 嘉宾补位后恢复用户原来的选择
        self.chk_voice.setEnabled(
            self.voice_capable and self._worker is None and bool(self._seats))
        self.btn_go.setEnabled(real and self._worker is None)
        self._refresh_estimate()

    def _on_voice_toggled(self, checked: bool):
        if not self._syncing_voice:
            self._voice_pref = bool(checked)

    def _set_voice_checked(self, checked: bool):
        """程序内改语音勾选，不覆盖用户的偏好。"""
        self._syncing_voice = True
        self.chk_voice.setChecked(bool(checked))
        self._syncing_voice = False

    def _set_inputs_enabled(self, enabled: bool):
        """讨论进行中锁住会改变席位/轮次的控件，结束后统一恢复。"""
        for widget in (self.cb_scene, self.btn_pick, self.cb_rounds,
                       self.token_picker, self.cb_search,
                       self.chk_voice,
                       self.btn_history, self.ed_question):
            widget.setEnabled(enabled)
        if enabled:
            self._update_seat_ui()

    # ---------- 点头像：改这只桌宠的音色 / 接口 ----------
    def _seat_card(self, seat: dict) -> dict | None:
        """取席位音档，并把逐席音量乘进 prosody（不改磁盘上的音档）。"""
        card = seat.get("card")
        if not isinstance(card, dict):
            return None
        try:
            volume = float(seat.get("volume") or 1.0)
        except (TypeError, ValueError):
            volume = 1.0
        if abs(volume - 1.0) < 1e-3:
            return card
        copy = dict(card)
        prosody = dict(card.get("prosody") or {})
        base = prosody.get("volume")
        base = float(base) if isinstance(base, (int, float)) else 1.0
        prosody["volume"] = max(0.1, min(2.0, base * volume))
        copy["prosody"] = prosody
        return copy

    def _adjust_volume(self, seat: dict, delta: float):
        try:
            current = float(seat.get("volume") or 1.0)
        except (TypeError, ValueError):
            current = 1.0
        seat["volume"] = round(max(0.5, min(1.5, current + delta)), 2)
        self.status.setText(
            f"「{seat.get('name')}」音量 ×{seat['volume']:.2f}"
            "（只影响本场，不改音档）")

    def _preview_seat(self, seat: dict):
        """单独试听这一席；后台合成，不占讨论门禁。"""
        card = self._seat_card(seat)
        if not isinstance(card, dict):
            self.status.setText(
                "嘉宾还没有音档，点头像选内置音色。"
                if seat.get("guest") else
                "该席还没有音色，先到桌宠空间给它配置音色。")
            return
        if not self.voice_capable:
            self.status.setText("当前环境未装好 Qwen3-TTS，无法试听。")
            return
        try:
            from .chat_worker import SpeakWorker
        except ImportError:
            from chat_worker import SpeakWorker
        worker = SpeakWorker(
            {}, f"你好，我是 {seat.get('name') or '桌宠'}，这是我的声音。",
            card=card)
        self._preview_worker = worker
        self.status.setText(f"正在合成「{seat.get('name')}」的试听…")

        def _done(ok):
            self._preview_worker = None
            self.status.setText(
                f"「{seat.get('name')}」试听完成。" if ok
                else "试听失败：" + (worker.error or "没有可用音频设备"))

        worker.done.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _edit_seat(self, index: int):
        if self._worker is not None:
            self.status.setText("讨论进行中，先「停止」再调整音量或静音。")
            return
        if not (0 <= index < len(self._seats)):
            return
        seat = self._seats[index]
        sku = str(seat.get("sku") or "")
        guest = bool(seat.get("guest"))
        menu = QMenu(self)
        act_voice = None
        if guest:
            # 嘉宾不在桌宠空间里，只能给它一个本场内置音色
            act_voice = menu.addAction("给嘉宾选内置音色…")
            act_voice.setToolTip(
                "Qwen3-TTS 内置音色 / 语速 / 音高 / 音量（只在本场生效）")
        else:
            # 只读展示桌宠空间里已有的配置；接口 / 音色都在那边改
            try:
                from .chat_contract import pet_chat_override
                from .meeting_room_ui import _api_label
                from .model_profiles import load_profiles
            except ImportError:
                from chat_contract import pet_chat_override
                from meeting_room_ui import _api_label
                from model_profiles import load_profiles
            chat = pet_chat_override(
                self.cfg, sku, str(seat.get("stem") or ""))
            if chat:
                try:
                    profiles = load_profiles()
                except Exception:          # noqa: BLE001 —— 读不到按模型名显示
                    profiles = {}
                api_text = _api_label(chat, profiles) or str(
                    chat.get("model") or "未命名接口")
            else:
                api_text = "跟随全局"
            card = seat.get("card")
            voice_text = (str(card.get("speaker_id") or "自定义音色")
                          if isinstance(card, dict) else "无音档")
            info = menu.addAction(
                f"接口：{api_text}  ·  音色：{voice_text}"
                "（在桌宠空间修改）")
            info.setEnabled(False)
        menu.addSeparator()
        act_mute = menu.addAction(
            "取消静音" if seat.get("muted") else "静音（只显示文本）")
        act_up = menu.addAction("音量 +10%")
        act_down = menu.addAction("音量 −10%")
        act_try = menu.addAction("试听一句")
        act_att = act_med = None
        if relation_enabled(self.cfg):
            menu.addSeparator()
            act_att = menu.addAction("对 TA 的态度（只读）…")
            act_med = menu.addAction("调解：对 TA +1 心")
        chosen = menu.exec(QCursor.pos())
        if chosen is act_voice:
            self._edit_voice(sku, str(seat.get("stem") or ""), seat)
        elif chosen is act_mute:
            seat["muted"] = not bool(seat.get("muted"))
            self.status.setText(
                f"「{seat.get('name')}」已静音，只显示文本。"
                if seat["muted"] else
                f"「{seat.get('name')}」已取消静音。")
        elif chosen is act_up:
            self._adjust_volume(seat, 0.1)
        elif chosen is act_down:
            self._adjust_volume(seat, -0.1)
        elif chosen is act_try:
            self._preview_seat(seat)
        elif act_att is not None and chosen is act_att:
            self._show_attitude(index)
        elif act_med is not None and chosen is act_med:
            self._mediate(index)

    def _neighbor(self, index: int) -> dict | None:
        for offset in (-1, 1):
            pos = index + offset
            if 0 <= pos < len(self._seats):
                return self._seats[pos]
        return None

    def _show_attitude(self, index: int):
        seat = self._seats[index]
        other = self._neighbor(index)
        sku, stem = str(seat.get("sku") or ""), str(seat.get("stem") or "")
        data = load_relations(sku, stem)
        lines = [f"{_seat_name(seat.get('cfg') or {}, sku)} 的关系："]
        for target, value in sorted((data.get("hearts") or {}).items()):
            lines.append(f"· 对 {target}：{value} 心")
        if other is not None:
            key = target_key(str(other.get("sku") or ""),
                             str(other.get("stem") or ""))
            lines.append(f"\n当前调解对象：{other.get('name')}（{key}）")
        lines.append("\n心数只读；改心只能靠讨论里的冲突 / 回升或手动调解。")
        QMessageBox.information(self, "对 TA 的态度", "\n".join(lines))

    def _mediate(self, index: int):
        seat, other = self._seats[index], self._neighbor(index)
        if other is None:
            self.status.setText("没有可调解的邻座。")
            return
        sku, stem = str(seat.get("sku") or ""), str(seat.get("stem") or "")
        key = target_key(str(other.get("sku") or ""),
                         str(other.get("stem") or ""))
        data = load_relations(sku, stem)
        value = min(5, hearts_of(data, key) + 1)
        set_hearts(data, key, value, "user_explicit")
        save_relations(data)
        self.status.setText(
            f"已调解：{seat.get('name')} 对 {other.get('name')} 现在是 {value} 心。")

    def _edit_voice(self, sku: str, stem: str = "", seat: dict | None = None):
        try:
            from .voice_card import (build_card, load_pool, load_voice_card,
                                     save_voice_card)
            from .voice_picker_ui import VoicePickerDialog
        except ImportError:
            from voice_card import (build_card, load_pool, load_voice_card,
                                    save_voice_card)
            from voice_picker_ui import VoicePickerDialog
        guest = bool(seat and seat.get("guest"))
        card = (seat.get("card") if guest
                else load_voice_card(sku, stem=stem))
        dlg = VoicePickerDialog(self, sku, card, load_pool(limit=64), self.cfg)
        self._voice_dlg = dlg

        def _save():
            values = dlg.values()
            if guest:
                if values["mode"] != "custom":
                    QMessageBox.warning(
                        self, "嘉宾音色", "嘉宾只支持内置音色，不能克隆参考音频。")
                    return
                try:
                    seat["card"] = build_card(
                        sku, speaker_id=values["speaker_id"],
                        rate=values["rate"], pitch=values["pitch"],
                        volume=values["volume"], lang=values["lang"],
                        stem=stem)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, "嘉宾音色", f"保存失败：{exc}")
                    return
                seat["muted"] = False
                self._update_seat_ui()
                self.status.setText(
                    f"嘉宾「{seat.get('name')}」已使用内置音色（只在本场生效）。")
                return
            try:
                save_voice_card(sku, stem=stem, **values)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "音色", f"保存失败：{exc}")
                return
            self._reload_cards()
            self.status.setText(f"「{seat.get('name') if seat else sku}」"
                                "的音色已保存，桌宠空间同步生效。")

        dlg.accepted.connect(_save)
        dlg.show()

    def _reload_cards(self):
        try:
            from .voice_card import load_voice_card
        except ImportError:
            from voice_card import load_voice_card
        for seat in self._seats:
            if seat.get("guest"):
                continue
            seat["card"] = load_voice_card(
                str(seat.get("sku") or ""), stem=str(seat.get("stem") or ""))
        for item in self._pool:
            item["card"] = load_voice_card(
                str(item.get("sku") or ""), stem=str(item.get("stem") or ""))
        self._update_seat_ui()

    def _pick_seats(self):
        # 重新扫一遍素材、音档和接口绑定，避免窗口开着的时候新配置看不到
        self.cfg = load_agent_config()
        conf = self.cfg.get("entertainment") or {}
        self._pool = build_pool(self.cfg, conf.get("pool"))
        dialog = SeatPickerDialog(
            self._pool, self._needed(),
            [str(s.get("key") or s["sku"]) for s in self._seats],
            voice=self.chk_voice.isChecked(), parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            picked = [str(s.get("key") or s["sku"]) for s in dialog.selected]
            if not picked:
                self.status.setText("至少选 1 只桌宠；剩下的席位会用嘉宾补齐。")
                return
            self._picked = True
            self._pool = build_pool(self.cfg, picked)
            self._rebuild_seats(picked)
            self.status.setText("席位已更新。")

    def _rounds(self) -> tuple[int, bool]:
        """返回 (轮数, 是否讨论到底)；下拉里的 0 代表无限轮。"""
        try:
            value = int(self.cb_rounds.currentData() or 0)
        except (TypeError, ValueError):
            value = 0
        if value <= 0:
            return self.until_rounds, True
        return value, False

    def _refresh_estimate(self):
        rounds, until = self._rounds()
        est = policy.preflight(len(self._seats), rounds)
        try:
            tokens = int(self.token_picker.value())
        except (TypeError, ValueError):
            tokens = 0
        tail = f"，Token 上限 {tokens}/次" if tokens else ""
        mode = "（讨论到底）" if until else ""
        self.estimate.setText(
            f"估算：{est['seats']} 席 × {est['rounds']} 轮{mode} = "
            f"{est['llm_calls']} 次 LLM / TTS，约 {est['est_minutes']} 分钟音频"
            f"{tail}（仅估算，不是计费值）")

    # ---------- 开始 / 停止 ----------
    def _start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        # 开始前重读配置与音档：桌宠空间里刚改的接口 / 密钥 / 音色立即生效
        self.cfg = load_agent_config()
        self._reload_cards()
        question = self.ed_question.toPlainText().strip()
        if not question:
            self.status.setText("先写一个话题。")
            return
        if not any(not s.get("guest") for s in self._seats):
            self.status.setText("先点「＋ 添加桌宠」选择至少 1 只桌宠再开始。")
            return
        seats = list(self._seats)
        if len(seats) != self._needed():
            self.status.setText("席位与场景不一致，请重新选场景或添加桌宠。")
            return
        voice = self.chk_voice.isChecked() and self.voice_capable
        if voice:
            ready = sum(1 for s in seats
                        if isinstance(self._seat_card(s), dict))
            if ready != len(seats):
                voice = False
                self._set_voice_checked(False)
                self.status.setText("有席位没有音档，已切回纯文本。")

        rounds, until = self._rounds()
        try:
            max_tokens = int(self.token_picker.value())
        except (TypeError, ValueError):
            max_tokens = 0
        use_search = bool(self.cb_search.isChecked())
        search_note = ""

        try:
            from .chat_contract import pet_chat_override
        except ImportError:
            from chat_contract import pet_chat_override
        agents = []
        for seat in seats:
            sku = seat["sku"]
            stem = str(seat.get("stem") or "")
            chat = pet_chat_override(self.cfg, sku, stem)
            # 讨论要的是自然语言，不是 JSON；全局 json_mode 不能带进来，
            # 否则部分服务（如阿里云 MaaS）会因提示词不含 json 直接 400。
            seat_chat = dict(chat or {}, json_mode="off")
            cfg = role_config(self.cfg, {"chat": seat_chat})
            agents.append({"name": seat["name"], "sku": sku,
                           "stem": stem,
                           "key": str(seat.get("key") or sku),
                           "muted": bool(seat.get("muted")),
                           "task": "chat", "cfg": cfg})
        self._players = {}
        gate = None
        if voice:
            gate = PlaybackGate(
                gap_ms=self._gap_ms(),
                timeout_ms=self._timeout_ms())
            for agent, seat in zip(agents, seats):
                if agent.get("muted"):
                    continue
                self._players[str(agent.get("key") or agent["sku"])] = \
                    tts_adapter.QwenTTSPlayer(self._seat_card(seat))
            gate.set_stop_callback(
                lambda: [p.stop() for p in self._players.values()])
            set_active(gate)
        self._gate = gate
        self._agent_names = [a["name"] for a in agents]

        if use_search:
            local_ready = False
            try:
                from . import web_search as ws
            except ImportError:
                import web_search as ws
            try:
                local_ready = ws.ready(self.cfg)
            except Exception:          # noqa: BLE001 —— 配置坏了按未就绪处理
                local_ready = False
            server_ready = any(
                search_host_supported(
                    str((a["cfg"].get("chat") or {}).get("base_url") or ""))
                for a in agents)
            if not (local_ready or server_ready):
                use_search = False
                search_note = "；联网未配置，已按离线讨论"

        start_round = 1
        carry = None
        if self._resume_prior:
            start_round = self._resume_round
            carry = [r for r in (self._resume_prior[-1].get("replies") or [])
                     if isinstance(r, dict)]

        self.btn_go.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.scene.set_active(-1)
        self.chat.clear()
        self._append_system(
            f"场景：{voice_card.scene_label(self._scene_id)} · "
            f"话题：{question}"
            + (f"（接着第 {start_round} 轮继续）" if start_round > 1 else ""))
        self.status.setText(
            f"进行中：{len(agents)} 席 × "
            f"{'讨论到底' if until else str(rounds) + ' 轮'}"
            + ("，联网" if use_search else "")
            + ("（语音按序播放）" if voice else "（纯文本）")
            + search_note)
        self._closing_announced = False
        self._worker = EntertainmentWorker(
            agents, question, rounds, voice=voice,
            gate=gate, players=self._players,
            avg_audio_seconds=self._avg_audio_seconds(),
            max_tokens=max_tokens or None, until_done=until,
            until_rounds=self.until_rounds if until else None,
            start_round=start_round, carry=carry,
            web_search=use_search, parent=self)
        self._worker.step.connect(self._on_step)
        self._worker.speech.connect(self._on_speech)
        self._worker.reply.connect(self._on_reply)
        self._worker.done.connect(
            lambda result: self._on_done(result, question, seats, voice))
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._finished)
        self._set_inputs_enabled(False)
        self._worker.start()

    def _on_step(self, seat_no: int, name: str):
        # 这里只表示轮到谁开始生成，还没出声；「第几次发言」由播报侧统计。
        self.status.setText(f"{name} 准备中…")
        if self._agent_names:
            self.scene.set_active((seat_no - 1) % len(self._agent_names),
                                  "准备中…")

    def _gap_ms(self) -> int:
        # 下一条已经预合成，默认不再额外停顿，说完直接接上。
        return self._conf_int("gap_ms", 0, 0, 2000)

    def _timeout_ms(self) -> int:
        # 首次发言要加载 Qwen 模型，15s 会误判超时；放到 60s 仍可配置。
        return self._conf_int("timeout_ms", 60000, 5000, 180000)

    def _conf_int(self, key: str, default: int, lo: int, hi: int) -> int:
        conf = self.cfg.get("entertainment") or {}
        try:
            value = int((conf or {}).get(key) or default)
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value))

    def _avg_audio_seconds(self) -> float:
        conf = self.cfg.get("entertainment") or {}
        try:
            value = float((conf or {}).get("avg_audio_seconds") or 6.0)
        except (TypeError, ValueError):
            value = 6.0
        return max(1.0, min(120.0, value))

    def _cancel(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status.setText("已停止：不再发起下一个请求。")

    def _finished(self):
        worker = self.sender()
        if worker is not None and self._worker is not worker:
            return                     # 旧线程的迟到信号，不要清掉新会话
        self._worker = None
        self._stop_live_typing()
        self.btn_go.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.scene.set_active(-1)
        if self._gate is not None:
            clear_active(self._gate)
            self._gate = None
        self._players = {}
        self._set_inputs_enabled(True)

    # ---------- 关闭 / 清理 ----------
    def _stop_worker(self):
        """停掉讨论线程与音频；线程若一时退不出就临时脱离父窗口。"""
        worker, self._worker = self._worker, None
        if worker is not None and worker.isRunning():
            worker.cancel()
            if self._gate is not None:
                self._gate.cancel()
            if not worker.wait(2000):
                worker.setParent(None)   # 防止窗口销毁时把运行中的线程一起删掉
                _ORPHAN_WORKERS.add(worker)
                worker.finished.connect(
                    lambda w=worker: _ORPHAN_WORKERS.discard(w))
        if self._gate is not None:
            clear_active(self._gate)
            self._gate = None
        self._players = {}
        dlg = getattr(self, "_voice_dlg", None)
        if dlg is not None:
            self._voice_dlg = None
            dlg.close()

    def reject(self):
        self._stop_worker()
        super().reject()

    # ---------- 聊天框 ----------
    def _welcome(self):
        self._stop_live_typing()
        self.chat.clear()
        self.chat.append(
            "<div style='color:#5b4a3a;font-weight:700;margin-bottom:4px;'>"
            "讨论桌已就位</div>"
            "<div style='color:#7b8798;'>从上方「＋ 添加桌宠」邀请"
            "桌宠空间里的桌宠；点头像可以静音、调音量或试听。</div>")

    def _round_avatar(self, png: str) -> str:
        """把方形立绘裁成圆形头像（QTextBrowser 不支持 CSS 圆角）。"""
        path = Path(png)
        try:
            stamp = f"{path.resolve()}:{path.stat().st_mtime_ns}"
        except OSError:
            return png
        hit = self._avatar_cache.get(stamp)
        if hit and Path(hit).is_file():
            return hit
        pix = QPixmap(str(path))
        if pix.isNull():
            return png
        import hashlib
        import tempfile
        size = 68                        # 2x 像素，显示时缩到 34
        scaled = pix.scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation)
        canvas = QPixmap(size, size)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addEllipse(0.0, 0.0, float(size), float(size))
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, scaled)
        painter.end()
        folder = Path(tempfile.gettempdir()) / "desktop_pet_avatars"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / (hashlib.sha1(stamp.encode("utf-8")).hexdigest()
                            + ".png")
            if not out.is_file():
                canvas.save(str(out), "PNG")
        except OSError:
            return png
        if len(self._avatar_cache) > 64:
            self._avatar_cache.clear()
        self._avatar_cache[stamp] = str(out)
        return str(out)

    def _avatar_cell(self, png: str) -> str:
        if not png:
            return ("<span style='color:#b9ad9e;'>◉</span>")
        src = QUrl.fromLocalFile(self._round_avatar(png)).toString()
        return f"<img src='{src}' width='34' height='34'>"

    def _chat_bubble(self, text: str, png: str = "", note: str = "",
                     prefix: str = ""):
        """微信式一条：左边头像，右边气泡；系统行保持居中灰字。"""
        body = html.escape(text).replace("\n", "<br>")
        extra = (f"<span style='color:#b06000;font-size:11px;'>"
                 f"{html.escape(note)}</span>") if note else ""
        head = (f"<div style='color:#9a8b7a;font-size:11px;margin-bottom:2px;'>"
                f"{html.escape(prefix)}</div>") if prefix else ""
        self.chat.append(
            "<table width='100%' cellspacing='0' cellpadding='4' "
            "style='margin:6px 0;'><tr>"
            f"<td width='42' valign='top'>{self._avatar_cell(png)}</td>"
            "<td><table width='100%' cellspacing='0' cellpadding='8' "
            "style='background:#f3f7f0;'><tr><td style='color:#3f3a33;'>"
            f"{head}{body}{extra}</td></tr></table></td>"
            "</tr></table>")

    def _scroll_chat(self):
        bar = self.chat.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_speech(self, event: dict):
        """语音开始后，按音频时长把整段文字逐字打到气泡里。"""
        if not isinstance(event, dict):
            return
        chunk = str(event.get("text") or "")
        if not chunk:
            return
        key = (event.get("round"), str(event.get("agent") or ""))
        round_no = event.get("round")
        if round_no == 0 and not self._closing_announced:
            # 主持收尾开始出声：先把「已结束」落在气泡上方，顺序与以前一致。
            self._closing_announced = True
            errors = int(event.get("errors") or 0)
            self._append_system(
                "已结束：" + ("已停止" if event.get("stopped") else "轮次到顶")
                + (f"（{errors} 条发言失败，原因见上方）" if errors else ""))
        self.status.setText(
            f"发言中：{event.get('agent') or ''}"
            + (f"（第{round_no}轮）" if isinstance(round_no, int) and round_no else ""))
        agent = str(event.get("agent") or "")
        if agent in self._agent_names:
            self.scene.set_active(self._agent_names.index(agent), "发言中…")
        live = self._live_bubble
        if live is not None and live.get("key") == key:
            # 同一回复的后续片段：先把上一段补完，再并到同一气泡继续
            self._flush_live_text(live)
            live["text"] = str(live.get("text") or "") + chunk
            extra_duration = event.get("duration")
            if isinstance(extra_duration, (int, float)):
                # 逐句出声后时长要累加，打字节奏才跟得上整段音频
                live["duration"] = float(live.get("duration") or 0.0) \
                    + float(extra_duration)
        else:
            live = self._open_live_bubble(event)
            if live is None:
                return
            live["text"] = chunk
            duration = event.get("duration")
            live["duration"] = (
                float(duration) if isinstance(duration, (int, float))
                else 0.0)
            if live["duration"] <= 0:
                live["duration"] = max(1.0, 0.06 * len(chunk) + 0.6)
            live["started"] = time.monotonic()
            self._live_bubble = live
        if not self._type_timer.isActive():
            self._type_timer.start()

    def _flush_live_text(self, live: dict):
        """把当前气泡里还没显示的文字一次性补完。"""
        cursor = live.get("cursor")
        text = str(live.get("text") or "")
        pos = int(live.get("pos") or 0)
        if cursor is not None and not cursor.isNull() and pos < len(text):
            cursor.insertText(text[pos:])
            live["pos"] = len(text)
            self._scroll_chat()

    def _tick_live_text(self):
        """按播放进度插入字符：播到哪就显示到哪，不打断音频。"""
        live = self._live_bubble
        if live is None:
            self._type_timer.stop()
            return
        cursor = live.get("cursor")
        if cursor is None or cursor.isNull():
            self._stop_live_typing()
            return
        text = str(live.get("text") or "")
        duration = float(live.get("duration") or 0) or 1.0
        elapsed = time.monotonic() - float(live.get("started") or 0)
        target = (len(text) if elapsed >= duration
                  else int(len(text) * max(0.0, elapsed) / duration))
        pos = int(live.get("pos") or 0)
        if target > pos:
            cursor.insertText(text[pos:target])
            live["pos"] = target
            self._scroll_chat()
        if live["pos"] >= len(text):
            self._type_timer.stop()

    def _stop_live_typing(self):
        self._type_timer.stop()
        self._live_bubble = None

    def _open_live_bubble(self, event: dict):
        """先摆好空气泡，返回可继续插入的游标。"""
        round_no = event.get("round")
        if round_no == 0:
            prefix = "主持收尾"
        else:
            prefix = (f"第{round_no}轮 · "
                      if isinstance(round_no, int) and round_no else "")
        agent = str(event.get("agent") or "")
        self._live_seq += 1
        marker = f"DP_LIVE_{self._live_seq}_X"
        head = (f"<div style='color:#9a8b7a;font-size:11px;"
                f"margin-bottom:2px;'>{html.escape(prefix)}</div>"
                if prefix else "")
        self.chat.append(
            "<table width='100%' cellspacing='0' cellpadding='4' "
            "style='margin:6px 0;'><tr>"
            f"<td width='42' valign='top'>"
            f"{self._avatar_cell(self._seat_png.get(agent, ''))}</td>"
            "<td><table width='100%' cellspacing='0' cellpadding='8' "
            "style='background:#f3f7f0;'><tr><td style='color:#3f3a33;'>"
            f"{head}{marker}</td></tr></table></td>"
            "</tr></table>")
        cursor = self.chat.document().find(marker)
        if cursor.isNull():
            return None
        cursor.insertText("")          # 清掉占位符，游标停在文字起点
        return {"key": (round_no, agent), "cursor": cursor,
                "text": "", "pos": 0, "duration": 0.0}

    def _finish_live_bubble(self, reply: dict, note: str) -> bool:
        """补上没显示的文字并收尾；没有正在显示的气泡时返回 False。"""
        round_no = reply.get("round")
        agent = str(reply.get("agent") or "")
        live = self._live_bubble
        if live is None or live.get("key") != (round_no, agent):
            return False
        self._type_timer.stop()
        self._flush_live_text(live)
        self._live_bubble = None
        cursor = live.get("cursor")
        if cursor is None or cursor.isNull():
            return True
        if note:
            cursor.insertHtml(
                f"<span style='color:#b06000;font-size:11px;'>"
                f"{html.escape(note)}</span>")
            self._scroll_chat()
        return True

    def _append_system(self, text: str):
        self.chat.append(
            f"<div style='color:#8a7f72;margin:6px 0;'>{html.escape(text)}</div>")

    def _append_error(self, text: str):
        self.chat.append(
            f"<div style='color:#b23a3a;margin:6px 0;'>{html.escape(text)}</div>")

    def _on_reply(self, reply: dict):
        if not isinstance(reply, dict):
            return
        round_no = reply.get("round")
        prefix = f"第{round_no}轮 · " if isinstance(round_no, int) and round_no else ""
        if reply.get("error"):
            detail = str(reply.get("error_msg") or "").strip()
            self._append_error(
                f"{prefix}{reply.get('agent') or '桌宠'} 发言失败："
                f"{detail or '空 / 失败'}")
            return
        text = str(reply.get("text") or "")
        if not text:
            return
        note = ""
        if reply.get("playback") == "timeout":
            note = "（播放未完成，已按超时放行）"
        elif reply.get("playback") == "playback_failed":
            note = "（播放失败，已回退文本）"
        elif reply.get("playback") == "cancelled":
            note = "（已停止）"
        elif reply.get("playback") == "no_player":
            note = "（该席没有播放器，仅显示文本）"
        elif reply.get("playback") == "muted":
            note = "（本席已静音）"
        if self._finish_live_bubble(reply, note):
            return                    # 文字已经随语音逐字显示过，不再重复
        self._chat_bubble(
            text, self._seat_png.get(str(reply.get("agent") or ""), ""),
            note=note, prefix=prefix)

    def _on_done(self, result: dict, question: str, seats: list[dict],
                 voice: bool):
        result = result if isinstance(result, dict) else {}
        self.status.setText("已停止" if result.get("stopped") else "已结束")
        rows = list(result.get("rounds") or [])
        if self._resume_prior:
            merged = dict(result)
            merged["rounds"] = list(self._resume_prior) + rows
            result = merged
            rows = merged["rounds"]
        if not self._closing_announced:
            self._append_system(
                "已结束：" + ("已停止" if result.get("stopped") else "轮次到顶")
                + (f"（{int(result.get('errors') or 0)} 条发言失败，原因见上方）"
                   if result.get("errors") else ""))
        self._closing_announced = False
        if result.get("host_summary"):
            host_name = (str(self._seats[0].get("name") or "")
                         if self._seats else "")
            host_png = self._seat_png.get(host_name, "")
            playback = str(result.get("host_summary_playback") or "")
            note = {"timeout": "（播放未完成，已按超时放行）",
                    "playback_failed": "（播放失败，已回退文本）",
                    "cancelled": "（已停止）"}.get(playback, "")
            shown = (bool(result.get("host_summary_spoken"))
                     and self._finish_live_bubble(
                         {"round": 0, "agent": host_name}, note))
            if not shown:
                self._chat_bubble(
                    str(result["host_summary"]), host_png,
                    note=note, prefix="主持收尾")
        max_round = max([int(r.get("round") or 0) for r in rows
                         if isinstance(r, dict)] + [1])
        try:
            relation_rows = []
            for seat in seats:
                data = load_relations(str(seat.get("sku") or ""),
                                      str(seat.get("stem") or ""))
                sources = data.get("sources") or {}
                targets = [{"target": key, "hearts": value,
                            "source": sources.get(key, "code")}
                           for key, value in (data.get("hearts") or {}).items()
                           if isinstance(value, int)]
                relation_rows.append({"name": seat.get("name") or "",
                                      "targets": targets})
            session = build_session(
                result, question=question,
                participants=[{"name": s["name"], "sku": s["sku"],
                               "stem": str(s.get("stem") or ""),
                               "key": str(s.get("key") or s["sku"])}
                              for s in seats],
                host="", mode="rounds", rounds=max_round,
                meeting_type="entertainment", voice=voice,
                scene=self._scene_id, relations=relation_rows)
            save_session(session, meeting_type="entertainment")
        except Exception:              # noqa: BLE001 —— 历史失败不影响会话
            pass
        self._resume_prior = []
        self._resume_round = 1

    def _on_failed(self, msg: str):
        self._stop_live_typing()
        self._append_error("失败：" + str(msg))
        self.status.setText("失败：" + str(msg)[:200])

    def _show_history(self):
        dialog = EntertainmentHistoryDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.picked:
            self._apply_session(dialog.picked, resume=dialog.resume)

    def _render_prior(self, rounds_data: list[dict]):
        """把历史轮次按微信式气泡铺开，供续跑时对照。"""
        self.chat.clear()
        self._append_system(f"已载入 {len(rounds_data)} 轮历史记录：")
        for rnd in rounds_data:
            if not isinstance(rnd, dict):
                continue
            round_no = rnd.get("round")
            prefix = f"第{round_no}轮 · " if round_no else ""
            for reply in rnd.get("replies") or []:
                if not isinstance(reply, dict) or not reply.get("text"):
                    continue
                name = str(reply.get("agent") or "")
                self._chat_bubble(
                    str(reply.get("text") or ""),
                    self._seat_png.get(name, ""), prefix=prefix)
        self._append_system(
            f"将从第 {self._resume_round} 轮继续；可以改话题后再开始。")

    def _apply_session(self, session: dict, resume: bool = False):
        """续会：恢复场景、话题、轮次、席位；音色随音档一起回来。"""
        self._resume_prior = []
        self._resume_round = 1
        scene = str(session.get("scene") or "")
        if scene:
            index = self.cb_scene.findData(scene)
            if index >= 0:
                self.cb_scene.blockSignals(True)
                self.cb_scene.setCurrentIndex(index)
                self.cb_scene.blockSignals(False)
                self._scene_id = scene
        self.ed_question.setPlainText(str(session.get("question") or ""))
        try:
            saved = max(1, min(policy.MAX_ROUNDS,
                               int(session.get("rounds") or 3)))
            index = self.cb_rounds.findData(saved)
            if index >= 0:
                self.cb_rounds.setCurrentIndex(index)
        except (TypeError, ValueError):
            pass
        participants = session.get("participants") or []
        self._picked = True
        keys = [str(p.get("key") or p.get("name") or p.get("sku") or "")
                for p in participants]
        self._rebuild_seats(
            keys, [str(p.get("name") or "") for p in participants])
        restore_voice = (
            bool(session.get("voice")) and self.voice_capable
            and all(s.get("card") for s in self._seats))
        self._voice_pref = restore_voice
        self._set_voice_checked(restore_voice)
        if resume:
            prior = [r for r in (session.get("rounds_data") or [])
                     if isinstance(r, dict) and r.get("replies")]
            if prior:
                self._resume_prior = prior
                last = max(int(r.get("round") or 0) for r in prior)
                self._resume_round = last + 1
                self._render_prior(prior)
                self.status.setText(
                    f"已载入到第 {last} 轮，将从第 {self._resume_round} 轮继续。")
                self._refresh_estimate()
                return
        self.status.setText("已沿用上次的场景、角色与音色；可以改话题后重新开始。")
        self._refresh_estimate()

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)
