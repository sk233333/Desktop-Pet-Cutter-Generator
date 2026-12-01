#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""长期记忆窗口：按桌宠浏览、编辑、删除或清空本地记忆。

单独成模块是为了同时被编辑器（ui_app）和桌宠右键（pet_window）引用，
避免 ui_app ←→ pet_window 的循环导入。数据只经 ``memory_store`` 操作
同一份用户层 0600 文件；这里不新增状态源，也不碰 manifest / arbiter。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QSpinBox, QTabWidget,
                             QVBoxLayout, QWidget)

try:
    from .memory_store import (clear_memory, delete_entries, list_skus,
                               load_memory, update_entry)
    from .relation_store import (familiarity_of, hearts_of, load_relations,
                                 relation_path, save_relations, set_hearts,
                                 source_of, target_key)
    from .memory_writer import load_episodes
except ImportError:
    from memory_store import (clear_memory, delete_entries, list_skus,
                              load_memory, update_entry)
    from relation_store import (familiarity_of, hearts_of, load_relations,
                                relation_path, save_relations, set_hearts,
                                source_of, target_key)
    from memory_writer import load_episodes


def _stamp(at: str) -> str:
    return str(at or "").replace("T", " ")


def _display(key: str) -> str:
    """落盘键 ``<sku>--<stem>`` 在界面上显示成「sku / stem」。"""
    return str(key or "").replace("--", " / ")


class MemoryWindow(QWidget):
    """选桌宠 → 看记忆；可编辑单条、删除选中，或清空当前桌宠。"""

    def __init__(self, parent, skus=None, current: str = "", labels=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("长期记忆")
        self.resize(640, 560)
        self.setMinimumSize(500, 400)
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
        root.setSpacing(10)

        title = QLabel("长期记忆")
        title.setStyleSheet("font-size:18px;font-weight:800;color:#3f4d5f;")
        root.addWidget(title)
        sub = QLabel("只存在本机（0600），按桌宠隔离；改写 / 删除只动这一份文件。")
        sub.setStyleSheet("color:#7b8798;")
        root.addWidget(sub)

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
        self.list_items.itemDoubleClicked.connect(lambda *_: self._edit_selected())

        tools = QHBoxLayout()
        self.btn_all = QPushButton("全选 / 取消")
        self.btn_all.clicked.connect(self._toggle_all)
        tools.addWidget(self.btn_all)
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
            "心数只读，由代码维护；只有手动校正会写 source: user_explicit。"))
        self.list_rel = QListWidget()
        self.list_rel.setWordWrap(True)
        rel_lay.addWidget(self.list_rel, 1)
        fix = QHBoxLayout()
        fix.addWidget(QLabel("对主人"))
        self.spin_hearts = QSpinBox()
        self.spin_hearts.setRange(0, 5)
        self.spin_hearts.setValue(2)
        fix.addWidget(self.spin_hearts)
        btn_fix = QPushButton("校正心数")
        btn_fix.clicked.connect(self._fix_owner_hearts)
        fix.addWidget(btn_fix)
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
        root.addWidget(self.status)

        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        self._extra_skus = [str(s) for s in (skus or []) if str(s)]
        self._labels = {str(k): str(v) for k, v in (labels or {}).items()}
        self._fill_skus(current)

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
        sku = self._current_key()
        self._entries = load_memory(sku) if sku else []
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

    def _reload_relations(self):
        key = self._current_key()
        self.list_rel.clear()
        if not key:
            return
        sku, stem = self._split_key(key)
        data = load_relations(sku, stem)
        if relation_path(sku, stem) is None:
            return
        for target, value in sorted((data.get("hearts") or {}).items()):
            source = source_of(data, target)
            fam = familiarity_of(data, target)
            mutual = ""
            if target != "owner" and "::" in str(target):
                tsku, tstem = str(target).split("::", 1)
                other = load_relations(tsku, tstem)
                mutual = (f" · 对方对我 "
                          f"{hearts_of(other, target_key(sku, stem))} 心")
            item = QListWidgetItem(
                f"对 {target}：{value} 心 · 熟悉度 {fam} · "
                f"source: {source}{mutual}")
            if source == "user_explicit":
                item.setForeground(QColor("#2f7d4f"))
            self.list_rel.addItem(item)
        known = data.get("known_lore") or []
        if known:
            hint = QListWidgetItem(
                f"已知对方故事 {len(known)} 条（只代表「知道」，不会自动进 prompt）")
            hint.setForeground(QColor("#7b8798"))
            self.list_rel.addItem(hint)
        for entry in load_episodes(sku, stem)[-8:]:
            item = QListWidgetItem(
                f"[{entry.get('source')}] {entry.get('text')}")
            if entry.get("unverified"):
                item.setForeground(QColor("#9aa3ad"))     # inferred 灰显
            self.list_rel.addItem(item)
        self.spin_hearts.setValue(hearts_of(data, "owner"))

    def _fix_owner_hearts(self):
        key = self._current_key()
        if not key:
            return
        sku, stem = self._split_key(key)
        data = load_relations(sku, stem)
        if not set_hearts(data, "owner", int(self.spin_hearts.value()),
                          "user_explicit"):
            return
        save_relations(data)
        self._reload_relations()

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

    def _apply_filter(self):
        sku = self._current_key()
        keyword = self.ed_search.text().strip().lower() if hasattr(
            self, "ed_search") else ""
        self.list_items.clear()
        shown = 0
        for index, entry in enumerate(getattr(self, "_entries", [])):
            text = str(entry.get("text") or "")
            if keyword and keyword not in text.lower():
                continue
            item = QListWidgetItem("\n".join([
                _stamp(entry.get("at")) or "（无时间）",
                text or "（空）",
            ]))
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_items.addItem(item)
            shown += 1
        total = len(getattr(self, "_entries", []))
        if not sku:
            self.status.setText("还没有可查看的桌宠。")
        elif total == 0:
            self.status.setText(
                f"{_display(sku)}：还没有记忆；在对话里说「记住…」才会写入。")
        elif keyword:
            self.status.setText(
                f"{_display(sku)}：匹配 {shown} / {total} 条；"
                "勾选删除按原顺序生效。")
        else:
            self.status.setText(
                f"{_display(sku)}：共 {total} 条，最新的在最后；"
                "双击可编辑单条。")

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

    def _edit_selected(self):
        sku = self._current_key()
        picked = self._checked()
        if not sku or len(picked) != 1:
            self.status.setText("先勾选一条要编辑的记忆。")
            return
        index = picked[0]
        entries = getattr(self, "_entries", [])
        if not 0 <= index < len(entries):
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "编辑记忆", "内容", str(entries[index].get("text") or ""))
        if not ok:
            return
        if not update_entry(sku, index, text):
            self.status.setText("没有写入：内容为空、重复或与其它条相同。")
            return
        self.reload()

    def _delete_selected(self):
        sku = self._current_key()
        picked = self._checked()
        if not sku or not picked:
            self.status.setText("先勾选要删除的记忆。")
            return
        if QMessageBox.question(
                self, "删除选中记忆",
                f"确定删除「{_display(sku)}」里选中的 {len(picked)} 条？") \
                != QMessageBox.StandardButton.Yes:
            return
        delete_entries(sku, picked)
        self.reload()

    def _clear(self):
        sku = self._current_key()
        if not sku:
            return
        if QMessageBox.question(
                self, "清空长期记忆",
                f"确定删除「{_display(sku)}」的全部本地记忆？") \
                != QMessageBox.StandardButton.Yes:
            return
        clear_memory(sku)
        self.reload()
