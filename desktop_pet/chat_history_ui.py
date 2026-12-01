#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""聊天记录窗口：按桌宠浏览本地问答，可勾选删除部分轮次或清空当前桌宠。

单独成模块是为了同时被编辑器（ui_app）和桌宠右键（pet_window）引用，
避免 ui_app ←→ pet_window 的循环导入。记录本身由 chat_history_store
写在用户层 0600 文件里，这里只读不写业务数据。
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QVBoxLayout, QWidget)

try:
    from .chat_history_store import (clear_history, delete_turns, list_skus,
                                     load_turns)
except ImportError:
    from chat_history_store import (clear_history, delete_turns, list_skus,
                                    load_turns)


def _stamp(at: str) -> str:
    return str(at or "").replace("T", " ")


def _display(key: str) -> str:
    """落盘键 ``<sku>--<stem>`` 在界面上显示成「sku / stem」。"""
    return str(key or "").replace("--", " / ")


class ChatHistoryWindow(QWidget):
    """选桌宠 → 看时间线；勾选删除部分轮次，或清空当前桌宠。"""

    def __init__(self, parent, skus=None, current: str = "", labels=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("聊天记录")
        self.resize(680, 600)
        self.setMinimumSize(520, 420)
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

        title = QLabel("聊天记录")
        title.setStyleSheet("font-size:18px;font-weight:800;color:#3f4d5f;")
        root.addWidget(title)
        sub = QLabel("只存在本机（0600），不含 key / 地址；勾选后可以只删除选中的轮次。")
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
        self.ed_search.setPlaceholderText("按关键词过滤这只桌宠的问答")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._apply_filter)
        search.addWidget(self.ed_search, 1)
        root.addLayout(search)

        self.list_turns = QListWidget()
        self.list_turns.setWordWrap(True)
        self.list_turns.setUniformItemSizes(False)
        self.list_turns.setSelectionMode(
            QListWidget.SelectionMode.NoSelection)
        root.addWidget(self.list_turns, 1)

        tools = QHBoxLayout()
        self.btn_all = QPushButton("全选 / 取消")
        self.btn_all.clicked.connect(self._toggle_all)
        tools.addWidget(self.btn_all)
        self.btn_delete = QPushButton("删除选中")
        self.btn_delete.setObjectName("danger")
        self.btn_delete.clicked.connect(self._delete_selected)
        tools.addWidget(self.btn_delete)
        btn_export = QPushButton("导出…")
        btn_export.clicked.connect(self._export)
        tools.addWidget(btn_export)
        tools.addStretch(1)
        btn_clear = QPushButton("清空这只桌宠")
        btn_clear.setObjectName("danger")
        btn_clear.clicked.connect(self._clear)
        tools.addWidget(btn_clear)
        root.addLayout(tools)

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
        """下拉显示人设名，真正落盘用 itemData 里的完整键。"""
        data = self.cb_sku.currentData()
        return str(data if data is not None else self.cb_sku.currentText()).strip()

    def _fill_skus(self, current: str = ""):
        keep = current or self._current_key()
        names = list(self._skus())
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
        self._turns = load_turns(sku) if sku else []
        self._apply_filter()

    def _apply_filter(self):
        sku = self._current_key()
        keyword = self.ed_search.text().strip().lower() if hasattr(
            self, "ed_search") else ""
        self.list_turns.clear()
        shown = 0
        for index, turn in enumerate(getattr(self, "_turns", [])):
            text = "\n".join([str(turn.get("user") or ""),
                              str(turn.get("assistant") or "")]).lower()
            if keyword and keyword not in text:
                continue
            item = QListWidgetItem("\n".join([
                _stamp(turn.get("at")),
                "你：" + (turn.get("user") or "（空）"),
                "它：" + (turn.get("assistant") or "（没有回复）"),
            ]))
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_turns.addItem(item)
            shown += 1
        total = len(getattr(self, "_turns", []))
        if not sku:
            self.status.setText("还没有可查看的桌宠。")
        elif total == 0:
            self.status.setText(
                f"{_display(sku)}：还没有聊天记录；开启 AI 对话后说一句才会写入。")
        elif keyword:
            self.status.setText(
                f"{_display(sku)}：匹配 {shown} / {total} 轮；"
                "勾选删除按原顺序生效。")
        else:
            self.status.setText(
                f"{_display(sku)}：共 {total} 轮，最新的在最后；"
                "勾选可只删选中。")

    def _export(self):
        sku = self._current_key()
        turns = getattr(self, "_turns", [])
        if not sku or not turns:
            self.status.setText("当前桌宠没有可导出的记录。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出聊天记录", f"{sku.replace('--', '_')}_chat.txt",
            "文本 (*.txt);;Markdown (*.md)")
        if not path:
            return
        lines = [f"# {_display(sku)} 聊天记录", ""]
        for turn in turns:
            lines += [f"[{_stamp(turn.get('at'))}]",
                      "你：" + (turn.get("user") or ""),
                      "它：" + (turn.get("assistant") or ""), ""]
        try:
            Path(path).write_text("\n".join(lines), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "导出聊天记录", f"写入失败：{exc}")
            return
        self.status.setText(f"已导出 {len(turns)} 轮到 {path}")

    def _toggle_all(self):
        if not self.list_turns.count():
            return
        target = (Qt.CheckState.Checked
                  if any(self.list_turns.item(i).checkState()
                         != Qt.CheckState.Checked
                         for i in range(self.list_turns.count()))
                  else Qt.CheckState.Unchecked)
        for i in range(self.list_turns.count()):
            self.list_turns.item(i).setCheckState(target)

    def _checked(self) -> list[int]:
        out = []
        for i in range(self.list_turns.count()):
            item = self.list_turns.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(int(item.data(Qt.ItemDataRole.UserRole) or 0))
        return sorted(set(out))

    def _delete_selected(self):
        sku = self._current_key()
        picked = self._checked()
        if not sku or not picked:
            self.status.setText("先勾选要删除的轮次。")
            return
        if QMessageBox.question(
                self, "删除选中记录",
                f"确定删除「{_display(sku)}」里选中的 {len(picked)} 轮？") \
                != QMessageBox.StandardButton.Yes:
            return
        delete_turns(sku, picked)
        self.reload()

    def _clear(self):
        sku = self._current_key()
        if not sku:
            return
        if QMessageBox.question(
                self, "清空聊天记录",
                f"确定删除「{_display(sku)}」的全部本地聊天记录？") \
                != QMessageBox.StandardButton.Yes:
            return
        clear_history(sku)
        self.reload()
