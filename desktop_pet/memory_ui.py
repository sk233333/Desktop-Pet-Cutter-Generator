#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""长期记忆窗口：按桌宠浏览、新增、编辑、删除或清空本地记忆。

记忆页同时汇总两类数据：

* ``memory_store`` 的「记住…」条目（``<sku>--<stem>`` 单文件）；
* ``memory_writer`` 的 episodes（``<sku>__<stem>__owner|pet|meeting.json``）。

关系页只读展示双向心数与已知故事；心数只随对话提升，不提供手动修改入口。
所有数据仍只落 ``~/.config/desktop_pet/`` 下的 0600 文件，不新增状态源。
"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QInputDialog,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QSpinBox,
                             QStyledItemDelegate, QTabWidget, QVBoxLayout,
                             QWidget)

try:
    from .chat_history_store import clear_history
    from .memory_store import (append_memory, clear_memory, delete_entries,
                               list_skus, load_memory, update_entry)
    from .memory_writer import (clear_episodes, clear_raw, delete_raw_at,
                                epoch_path, list_episode_files, load_episodes,
                                load_pending, raw_records, rewrite_pending,
                                save_episodes, scope_key)
    from .persona_card import load_persona
    from .relation_store import (familiarity_of, hearts_of, impression_of,
                                 load_relations, relation_path, source_of,
                                 target_key)
    from .user_data import pet_label
except ImportError:
    from chat_history_store import clear_history
    from memory_store import (append_memory, clear_memory, delete_entries,
                              list_skus, load_memory, update_entry)
    from memory_writer import (clear_episodes, clear_raw, delete_raw_at,
                               epoch_path, list_episode_files, load_episodes,
                               load_pending, raw_records, rewrite_pending,
                               save_episodes, scope_key)
    from persona_card import load_persona
    from relation_store import (familiarity_of, hearts_of, impression_of,
                                load_relations, relation_path, source_of,
                                target_key)
    from user_data import pet_label

# 每条记忆右侧的好感徽标：存增量，绘制由 _AffinityBadge 负责
DELTA_ROLE = Qt.ItemDataRole.UserRole + 1


def _stamp(at: str) -> str:
    return str(at or "").replace("T", " ")


def _display(key: str) -> str:
    """落盘键 ``<sku>--<stem>`` 在界面上显示成「sku / stem」。"""
    text = str(key or "").replace("::", " / ").replace("--", " / ")
    if len(text) > 32:
        text = text[:31] + "…"
    return text


def _asset_label(sku, stem) -> str:
    """按素材 manifest 的 ``label`` 解析显示名；不依赖窗口传入的 labels。"""
    return pet_label(sku, stem)


class _AffinityBadge(QStyledItemDelegate):
    """在每条记录右侧画好感变化徽标：涨绿 +1，跌红 -1。"""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        delta = index.data(DELTA_ROLE)
        if isinstance(delta, bool) or not isinstance(delta, int) or not delta:
            return
        text = f"{delta:+d}"
        positive = delta > 0
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 12
        height = metrics.height() + 2
        rect = QRectF(option.rect.right() - width - 8,
                      option.rect.top() + 6, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e8f8ef" if positive else "#fdecea"))
        painter.drawRoundedRect(rect, height / 2, height / 2)
        painter.setPen(QColor("#2f9c63" if positive else "#d9534f"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class MemoryWindow(QWidget):
    """选桌宠 → 看记忆；可新增、编辑单条、删除选中，或清空当前桌宠。"""

    def __init__(self, parent, skus=None, current: str = "", labels=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("长期记忆")
        self.resize(720, 620)
        self.setMinimumSize(540, 460)
        self.setStyleSheet(
            "QWidget{background:#fbfdff;color:#3e4a5c;}"
            "QListWidget{background:#ffffff;border:1px solid #dfeaf8;"
            "border-radius:12px;padding:4px;}"
            "QListWidget::item{padding:6px 4px;border-bottom:1px solid #f1f6fc;}"
            "QPushButton{background:#eef6ff;border:1px solid #cfe2f7;"
            "border-radius:9px;padding:5px 12px;}"
            "QPushButton:hover{background:#e2f0ff;}"
            "QPushButton#danger{color:#d9534f;border-color:#f3c9c7;"
            "background:#fff4f3;}"
            "QComboBox{background:#ffffff;border:1px solid #dfeaf8;"
            "border-radius:9px;padding:4px 8px;}")

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(8)

        title = QLabel("长期记忆")
        title.setStyleSheet("font-size:18px;font-weight:800;color:#3f4d5f;")
        root.addWidget(title)
        sub = QLabel("只存在本机（0600），按桌宠隔离；改写 / 删除只动这一只的文件。")
        sub.setStyleSheet("color:#7b8798;")
        root.addWidget(sub)

        flags = QHBoxLayout()
        self.chk_memory = QCheckBox("自动记忆")
        self.chk_memory.setToolTip(
            "每轮把对话原文写入 .raw（0 次调用），每 N 轮蒸馏成 episodes。")
        self.chk_memory.toggled.connect(
            lambda on: self._set_flag("memory_autowrite", on))
        flags.addWidget(self.chk_memory)
        self.spin_every = QSpinBox()
        self.spin_every.setRange(1, 50)
        self.spin_every.setSuffix(" 轮蒸馏")
        self.spin_every.setToolTip("自动记忆每多少轮蒸馏一次，默认 5。")
        self.spin_every.valueChanged.connect(self._set_every)
        flags.addWidget(self.spin_every)
        self.chk_relation = QCheckBox("关系")
        self.chk_relation.setToolTip(
            "开启双向 0–5 心关系、口吻与冲突判定；默认关。")
        self.chk_relation.toggled.connect(
            lambda on: self._set_flag("relation", on))
        flags.addWidget(self.chk_relation)
        self.chk_persona = QCheckBox("人设两层")
        self.chk_persona.setToolTip(
            "开启性格形式层与故事层按需注入；默认关。")
        self.chk_persona.toggled.connect(
            lambda on: self._set_flag("persona_v5", on))
        flags.addWidget(self.chk_persona)
        flags.addStretch(1)
        root.addLayout(flags)

        row = QHBoxLayout()
        row.addWidget(QLabel("桌宠"))
        self.cb_sku = QComboBox()
        self.cb_sku.setMinimumWidth(180)
        self.cb_sku.currentIndexChanged.connect(self.reload)
        row.addWidget(self.cb_sku, 1)
        btn_refresh = QPushButton("刷新")
        btn_refresh.clicked.connect(self._fill_skus)
        row.addWidget(btn_refresh)
        root.addLayout(row)

        search = QHBoxLayout()
        search.addWidget(QLabel("搜索"))
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("按关键词过滤这只桌宠的记忆")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._apply_filter)
        search.addWidget(self.ed_search, 1)

        self.list_items = QListWidget()
        self.list_items.setWordWrap(True)
        self.list_items.setUniformItemSizes(False)
        self.list_items.setSelectionMode(
            QListWidget.SelectionMode.NoSelection)
        self.list_items.itemDoubleClicked.connect(self._edit_item)
        self.list_items.setItemDelegate(_AffinityBadge(self.list_items))

        tools = QHBoxLayout()
        self.btn_all = QPushButton("全选 / 取消")
        self.btn_all.clicked.connect(self._toggle_all)
        tools.addWidget(self.btn_all)
        btn_add = QPushButton("新增")
        btn_add.clicked.connect(self._add)
        tools.addWidget(btn_add)
        self.btn_edit = QPushButton("编辑选中")
        self.btn_edit.clicked.connect(self._edit_selected)
        tools.addWidget(self.btn_edit)
        self.btn_delete = QPushButton("删除选中")
        self.btn_delete.setObjectName("danger")
        self.btn_delete.clicked.connect(self._delete_selected)
        tools.addWidget(self.btn_delete)
        tools.addStretch(1)
        btn_clear = QPushButton("清空这只桌宠")
        btn_clear.setObjectName("danger")
        btn_clear.clicked.connect(self._clear)
        tools.addWidget(btn_clear)
        btn_reset = QPushButton("重置…")
        btn_reset.setObjectName("danger")
        btn_reset.setToolTip("删除这只桌宠的全部记忆、聊天记录与好感度，无法找回")
        btn_reset.clicked.connect(self._reset)
        tools.addWidget(btn_reset)

        self.tabs = QTabWidget()
        memory_page = QWidget()
        memory_lay = QVBoxLayout(memory_page)
        memory_lay.setContentsMargins(0, 8, 0, 0)
        memory_lay.addLayout(search)
        memory_lay.addWidget(self.list_items, 1)
        memory_lay.addLayout(tools)
        self.tabs.addTab(memory_page, "记忆")

        relation_page = QWidget()
        rel_lay = QVBoxLayout(relation_page)
        rel_lay.setContentsMargins(0, 8, 0, 0)
        rel_lay.addWidget(QLabel(
            "心数只读，只能靠对话逐步提升；这里不提供手动修改。"))
        self.list_rel = QListWidget()
        self.list_rel.setWordWrap(True)
        rel_lay.addWidget(self.list_rel, 1)
        fix = QHBoxLayout()
        fix.addStretch(1)
        btn_rel_refresh = QPushButton("刷新")
        btn_rel_refresh.clicked.connect(self._reload_relations)
        fix.addWidget(btn_rel_refresh)
        btn_edit_persona = QPushButton("编辑人设…")
        btn_edit_persona.clicked.connect(self._edit_persona)
        fix.addWidget(btn_edit_persona)
        rel_lay.addLayout(fix)
        self.tabs.addTab(relation_page, "关系")

        root.addWidget(self.tabs, 1)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#7b8798;")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        self._extra_skus = [str(s) for s in (skus or []) if str(s)]
        self._labels = {str(k): str(v) for k, v in (labels or {}).items()}
        self._rows: list[dict] = []
        self._entries: list[dict] = []
        self._sync_flags()
        self._fill_skus(current)

    # ---------------------------------------------------------------- 开关
    @staticmethod
    def _load_cfg() -> dict:
        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        try:
            return load_agent_config()
        except Exception:              # noqa: BLE001 —— 读配置失败按默认值
            return {}

    @staticmethod
    def _block(cfg: dict, name: str) -> dict:
        node = cfg.get(name)
        return node if isinstance(node, dict) else {}

    def _sync_flags(self):
        cfg = self._load_cfg()
        mem = self._block(cfg, "memory_autowrite")
        every = mem.get("distill_every", 5)
        try:
            every = max(1, min(50, int(every)))
        except (TypeError, ValueError):
            every = 5
        for widget, value in (
                (self.chk_memory, mem.get("enabled") is True),
                (self.chk_relation,
                 self._block(cfg, "relation").get("enabled") is True),
                (self.chk_persona,
                 self._block(cfg, "persona_v5").get("enabled") is True)):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        self.spin_every.blockSignals(True)
        self.spin_every.setValue(every)
        self.spin_every.blockSignals(False)

    def _save_cfg(self, cfg: dict):
        try:
            from .chat_contract import save_agent_config
        except ImportError:
            from chat_contract import save_agent_config
        try:
            save_agent_config(cfg)
        except OSError as exc:
            QMessageBox.warning(self, "记忆设置", f"写入 agent.json 失败：{exc}")

    def _set_flag(self, block: str, on: bool):
        cfg = self._load_cfg()
        node = cfg.get(block)
        if not isinstance(node, dict):
            node = {}
            cfg[block] = node
        node["enabled"] = bool(on)
        if block == "memory_autowrite":
            node.setdefault("distill_every", self.spin_every.value())
        self._save_cfg(cfg)
        self.reload()

    def _set_every(self, value: int):
        cfg = self._load_cfg()
        node = cfg.get("memory_autowrite")
        if not isinstance(node, dict):
            node = {}
            cfg["memory_autowrite"] = node
        node["distill_every"] = max(1, min(50, int(value)))
        self._save_cfg(cfg)

    # ---------------------------------------------------------------- 数据
    def _current_key(self) -> str:
        data = self.cb_sku.currentData()
        return str(data if data is not None else self.cb_sku.currentText()).strip()

    def _fill_skus(self, current: str = ""):
        keep = current or self._current_key()
        names = self._skus()
        self.cb_sku.blockSignals(True)
        self.cb_sku.clear()
        for name in names:
            self.cb_sku.addItem(self._labels.get(name) or _display(name), name)
        index = self.cb_sku.findData(keep) if keep else -1
        if index >= 0:
            self.cb_sku.setCurrentIndex(index)
        self.cb_sku.blockSignals(False)
        self.reload()

    def _skus(self) -> list[str]:
        names = set(list_skus())
        names.update(self._extra_skus)
        return sorted(names)

    def show_sku(self, sku: str):
        """切到指定桌宠；列表里没有就临时补进去再刷新。"""
        sku = str(sku or "").strip()
        if sku:
            if self.cb_sku.findData(sku) < 0:
                self._extra_skus = sorted(set(self._extra_skus) | {sku})
                self._fill_skus(sku)
            index = self.cb_sku.findData(sku)
            if index >= 0:
                self.cb_sku.setCurrentIndex(index)
        self.reload()

    def reload(self):
        key = self._current_key()
        sku, stem = self._split_key(key)
        rows: list[dict] = []
        if key:
            for index, entry in enumerate(load_memory(key)):
                rows.append({"kind": "legacy", "index": index,
                             "other": "", "entry": entry})
            for kind, other, _path in list_episode_files(sku, stem):
                for index, entry in enumerate(
                        load_episodes(sku, stem, kind, other)):
                    rows.append({"kind": kind, "index": index,
                                 "other": other, "entry": entry})
            # 对话原文：每轮一条，附当时的好感变化；摘要可能还没蒸馏出来
            for rec in raw_records(scope_key(sku, stem))[-200:]:
                user = str(rec.get("user") or "")
                reply = str(rec.get("reply") or "")
                entry = {
                    "at": rec.get("at"),
                    "text": f"我：{user}\n它：{reply}".strip(),
                    "source": "chat",
                }
                if rec.get("affinity"):
                    entry["affinity"] = rec["affinity"]
                rows.append({"kind": "raw", "index": -1, "other": "",
                             "entry": entry})
        rows.sort(key=lambda r: str(r["entry"].get("at") or ""))
        self._rows = rows
        self._entries = [r["entry"] for r in rows]   # 兼容旧引用
        self._apply_filter()
        self._reload_relations()

    @staticmethod
    def _split_key(key: str) -> tuple[str, str]:
        """``<sku>--<stem>`` → (sku, stem)；没有 stem 时返回空串。"""
        text = str(key or "")
        if "--" in text:
            sku, stem = text.split("--", 1)
            return sku, stem
        return text, ""

    def _target_label(self, target) -> str:
        """把关系表内部键换成看得懂的名字：owner → 主人，sku::stem → 桌宠名。"""
        text = str(target or "").strip()
        if not text:
            return "?"
        if text == "owner":
            return "主人"
        if "::" in text:
            sku, stem = text.split("::", 1)
        else:                          # 群聊 episode 只记了 SKU
            sku, stem = text, ""
        name = ""
        try:
            card = load_persona(sku, stem=stem) or {}
            name = str(card.get("name") or "").strip()
        except Exception:              # noqa: BLE001 —— 人设缺失就用标签兜底
            name = ""
        if not name:
            name = _asset_label(sku, stem)
        if not name:
            name = self._labels.get(f"{sku}--{stem}" if stem else sku) or ""
        if not name:
            for key, value in self._labels.items():
                if key.split("--", 1)[0] == sku:
                    name = value
                    break
        return name or _display(text)

    # ---------------------------------------------------------------- 关系
    def _reload_relations(self):
        key = self._current_key()
        self.list_rel.clear()
        if not key:
            return
        sku, stem = self._split_key(key)
        if relation_path(sku, stem) is None:
            return
        data = load_relations(sku, stem)
        hearts = data.get("hearts") or {}
        if not hearts:
            item = QListWidgetItem(
                "还没有关系记录；开始对话后会自动建立「对主人 2 心」。")
            item.setForeground(QColor("#7b8798"))
            self.list_rel.addItem(item)
        for target, value in sorted(hearts.items()):
            source = source_of(data, target)
            fam = familiarity_of(data, target)
            mutual = ""
            if target != "owner" and "::" in str(target):
                tsku, tstem = str(target).split("::", 1)
                other = load_relations(tsku, tstem)
                mutual = (f" · 对方对我 "
                          f"{hearts_of(other, target_key(sku, stem))} 心")
            impression = impression_of(data, target)
            extra = f" · 印象：{impression}" if impression else ""
            item = QListWidgetItem(
                f"对 {self._target_label(target)}：{value} 心 · "
                f"熟悉度 {fam} · source: {source}{mutual}{extra}")
            if source == "user_explicit":
                item.setForeground(QColor("#2f7d4f"))
            self.list_rel.addItem(item)
        known = data.get("known_lore") or []
        if known:
            hint = QListWidgetItem(
                f"已知对方故事 {len(known)} 条（只代表「知道」，不会自动进 prompt）")
            hint.setForeground(QColor("#7b8798"))
            self.list_rel.addItem(hint)

    def _edit_persona(self):
        key = self._current_key()
        if not key:
            return
        sku, stem = self._split_key(key)
        try:
            from .persona_editor_ui import PersonaEditorDialog
        except ImportError:
            from persona_editor_ui import PersonaEditorDialog
        dialog = PersonaEditorDialog(self, sku, stem)
        if dialog.exec():
            self._reload_relations()

    # ---------------------------------------------------------------- 列表
    def _badge(self, row: dict) -> str:
        kind = row.get("kind")
        if kind == "legacy":
            return "[长期]"
        if kind == "owner":
            return "[摘要]"
        if kind == "raw":
            return "[对话]"
        if kind == "meeting":
            return "[群聊]"
        return f"[对 {self._target_label(row.get('other'))}]"

    def _apply_filter(self):
        sku = self._current_key()
        keyword = self.ed_search.text().strip().lower() if hasattr(
            self, "ed_search") else ""
        self.list_items.clear()
        shown = 0
        for pos, row in enumerate(getattr(self, "_rows", [])):
            entry = row["entry"]
            text = str(entry.get("text") or "")
            if keyword and keyword not in text.lower():
                continue
            source = str(entry.get("source") or "")
            lines = [f"{self._badge(row)}  "
                     f"{_stamp(entry.get('at')) or '（无时间）'}", text or "（空）"]
            if source:
                lines.append(f"  source: {source}")
            delta = entry.get("affinity")
            if isinstance(delta, bool) or not isinstance(delta, int):
                delta = 0
            item = QListWidgetItem("\n".join(lines))
            item.setData(DELTA_ROLE, delta)
            if entry.get("unverified"):
                item.setForeground(QColor("#9aa3ad"))     # inferred 灰显
            item.setData(Qt.ItemDataRole.UserRole, pos)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_items.addItem(item)
            shown += 1
        rows = getattr(self, "_rows", [])
        total = len(rows)
        legacy = sum(1 for r in rows if r.get("kind") == "legacy")
        raw = sum(1 for r in rows if r.get("kind") == "raw")
        episodes = total - legacy - raw
        off = "" if self.chk_memory.isChecked() else \
            " · 自动记忆关：勾选上方「自动记忆」后每轮写入"
        if not sku:
            self.status.setText("还没有可查看的桌宠。")
        elif total == 0:
            self.status.setText(
                f"{_display(sku)}：还没有记忆；说「记住…」，"
                f"或勾选上方「自动记忆」{off}")
        elif keyword:
            self.status.setText(
                f"{_display(sku)}：匹配 {shown} / {total} 条"
                f"（长期 {legacy} · 原文 {raw} · 摘要 {episodes}）{off}")
        else:
            self.status.setText(
                f"{_display(sku)}：共 {total} 条"
                f"（长期 {legacy} · 原文 {raw} · 摘要 {episodes}），"
                f"最新的在最后；双击可编辑{off}")

    def _toggle_all(self):
        if not self.list_items.count():
            return
        target = (Qt.CheckState.Checked
                  if any(self.list_items.item(i).checkState()
                         != Qt.CheckState.Checked
                         for i in range(self.list_items.count()))
                  else Qt.CheckState.Unchecked)
        for i in range(self.list_items.count()):
            self.list_items.item(i).setCheckState(target)

    def _checked(self) -> list[int]:
        out = []
        for i in range(self.list_items.count()):
            item = self.list_items.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(int(item.data(Qt.ItemDataRole.UserRole) or 0))
        return sorted(set(out))

    def _edit_item(self, item):
        item.setCheckState(Qt.CheckState.Checked)
        self._edit_selected()

    def _add(self):
        key = self._current_key()
        if not key:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "新增记忆", "要记住的内容", "")
        text = str(text or "").strip()
        if not ok or not text:
            return
        if append_memory(key, text) is None:
            self.status.setText("没有写入：内容为空或与已有记忆重复。")
            return
        self.reload()

    def _edit_selected(self):
        key = self._current_key()
        picked = self._checked()
        if not key or len(picked) != 1:
            self.status.setText("先勾选一条要编辑的记忆。")
            return
        rows = getattr(self, "_rows", [])
        if not 0 <= picked[0] < len(rows):
            return
        row = rows[picked[0]]
        if row["kind"] == "raw":
            self.status.setText("对话原文只读；摘要生成后可双击摘要编辑。")
            return
        entry = row["entry"]
        text, ok = QInputDialog.getMultiLineText(
            self, "编辑记忆", "内容", str(entry.get("text") or ""))
        if not ok:
            return
        text = str(text or "").strip()
        if row["kind"] == "legacy":
            if not update_entry(key, row["index"], text):
                self.status.setText("没有写入：内容为空、重复或与其它条相同。")
                return
        else:
            sku, stem = self._split_key(key)
            kind, other = row["kind"], row["other"]
            entries = load_episodes(sku, stem, kind, other)
            if not text or not 0 <= row["index"] < len(entries):
                self.status.setText("没有写入：内容为空或条目已不存在。")
                return
            entries[row["index"]]["text"] = text[:200]
            if not save_episodes(sku, stem, kind, other, entries):
                self.status.setText("没有写入：episodes 文件保存失败。")
                return
        self.reload()

    def _delete_selected(self):
        key = self._current_key()
        picked = self._checked()
        if not key or not picked:
            self.status.setText("先勾选要删除的记忆。")
            return
        if QMessageBox.question(
                self, "删除选中记忆",
                f"确定删除「{_display(key)}」里选中的 {len(picked)} 条？") \
                != QMessageBox.StandardButton.Yes:
            return
        rows = getattr(self, "_rows", [])
        chosen = [rows[pos] for pos in picked if 0 <= pos < len(rows)]
        legacy = [r["index"] for r in chosen if r["kind"] == "legacy"]
        if legacy:
            delete_entries(key, legacy)
        sku, stem = self._split_key(key)
        raw_ats = [r["entry"].get("at") for r in chosen
                   if r["kind"] == "raw"]
        if raw_ats:
            delete_raw_at(scope_key(sku, stem), raw_ats)
        groups: dict[tuple[str, str], list[int]] = {}
        for row in chosen:
            if row["kind"] in ("legacy", "raw"):
                continue
            groups.setdefault((row["kind"], row["other"]), []).append(
                row["index"])
        for (kind, other), indices in groups.items():
            entries = load_episodes(sku, stem, kind, other)
            for index in sorted(set(indices), reverse=True):
                if 0 <= index < len(entries):
                    del entries[index]
            save_episodes(sku, stem, kind, other, entries)
        self.reload()

    def _clear(self):
        key = self._current_key()
        if not key:
            return
        if QMessageBox.question(
                self, "清空长期记忆",
                f"确定删除「{_display(key)}」的全部本地记忆"
                "（含长期、对话原文与摘要）？") \
                != QMessageBox.StandardButton.Yes:
            return
        sku, stem = self._split_key(key)
        clear_memory(key)
        removed = clear_episodes(sku, stem)
        raw_gone = clear_raw(scope_key(sku, stem))
        self.status.setText(
            f"已清空：长期记忆 + {removed} 个摘要文件 + {raw_gone} 条原文。")
        self.reload()

    def _reset(self):
        """把这只桌宠的底层数据整个清掉：记忆、聊天记录、好感度。"""
        key = self._current_key()
        if not key:
            return
        if QMessageBox.warning(
                self, "重置这只桌宠",
                f"确定重置「{_display(key)}」？\n\n"
                "会永久删除这只桌宠的长期记忆、对话原文、摘要、聊天记录，"
                "以及好感度 / 熟悉度。\n"
                "底层文件直接清空，无法找回。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        sku, stem = self._split_key(key)
        scope = scope_key(sku, stem)
        clear_memory(key)
        removed = clear_episodes(sku, stem)
        raw_gone = clear_raw(scope)
        pending = load_pending()
        rest = [x for x in pending
                if str(x.get("scope") or "") != scope]
        if len(rest) != len(pending):
            rewrite_pending(rest)
        gone = []
        rel_error = ""
        rel = relation_path(sku, stem)
        if rel is not None:
            try:
                rel.unlink()
                gone.append("关系")
            except FileNotFoundError:
                pass
            except OSError as exc:
                rel_error = str(exc)
        tier = epoch_path(sku, stem)
        if tier is not None:
            try:
                tier.unlink()
            except (FileNotFoundError, OSError):
                pass
        history_gone = clear_history(key)
        self.reload()
        if rel_error:
            self.status.setText(
                f"记忆与聊天记录已重置，但关系文件删除失败：{rel_error}")
            return
        self.status.setText(
            f"已重置：长期记忆 + {removed} 个摘要文件 + {raw_gone} 条原文"
            f" + {'聊天记录' if history_gone else '无聊天记录'}"
            f" + {'好感度' if gone else '无关系文件'}，已无法找回。")
