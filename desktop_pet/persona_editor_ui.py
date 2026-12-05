#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人设编辑最小集：对主人 / 性格形式层 / 故事层三个 tab。

只改用户自备的 ``persona/<sku>__<stem>.json`` 与
``lore/<sku>__<stem>.json``；不碰 manifest / schema / agent.json。
故事层带 ``min_hearts`` / ``min_familiarity`` 门槛与 ``sayable`` 预览，
保存前复用 ``persona_card`` / ``persona_lore`` 的封闭白名单校验。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QTabWidget, QVBoxLayout, QWidget)

try:
    from .persona_card import (SPEC as CARD_SPEC, default_root as card_root,
                               load_persona, normalize_persona, persona_path)
    from .persona_lore import (SPEC as LORE_SPEC, default_root as lore_root,
                               load_lore, lore_path, normalize_entry)
except ImportError:
    from persona_card import (SPEC as CARD_SPEC, default_root as card_root,
                              load_persona, normalize_persona, persona_path)
    from persona_lore import (SPEC as LORE_SPEC, default_root as lore_root,
                              load_lore, lore_path, normalize_entry)

COLUMNS = ("id", "trigger", "min_hearts", "min_familiarity", "fact",
           "sayable", "unsayable", "source")
SOURCES = ("user_explicit", "observed", "inferred")


def _write_json(path: Path, payload: dict) -> bool:
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError:
        return False
    return True


def save_layers(sku, stem, layers, root=None) -> bool:
    """只替换 ``layers``，其余字段沿用现有卡；空列表表示删掉该字段。"""
    card = load_persona(sku, None, stem) or {}
    payload = {"spec": card.get("spec") or CARD_SPEC,
               "spec_version": card.get("spec_version") or "1.0",
               "sku": str(sku)}
    if stem:
        payload["stem"] = str(stem)
    for key in ("name", "contradiction", "answer_shape", "never_says",
                "interaction_examples", "style_metrics", "voice_preset",
                "owner_identity"):
        if key in card:
            payload[key] = card[key]
    if layers:
        payload["layers"] = layers
    if normalize_persona(payload, sku, stem) is None:
        return False
    p = persona_path(sku, None, stem)
    return bool(p) and _write_json(Path(root) / p.name if root else p, payload)


def save_owner_identity(sku, stem, text, root=None) -> bool:
    """只替换「对主人」段，其余字段（含 layers）沿用现有卡；空串表示删除。"""
    card = load_persona(sku, None, stem) or {}
    payload = {"spec": card.get("spec") or CARD_SPEC,
               "spec_version": card.get("spec_version") or "1.0",
               "sku": str(sku)}
    if stem:
        payload["stem"] = str(stem)
    for key in ("name", "contradiction", "answer_shape", "never_says",
                "interaction_examples", "style_metrics", "voice_preset"):
        if key in card:
            payload[key] = card[key]
    if card.get("layers"):
        payload["layers"] = card["layers"]
    value = str(text or "").strip()
    if value:
        payload["owner_identity"] = value
    if normalize_persona(payload, sku, stem) is None:
        return False
    p = persona_path(sku, None, stem)
    return bool(p) and _write_json(Path(root) / p.name if root else p, payload)


def save_lore_entries(sku, stem, entries, root=None) -> bool:
    """逐条白名单校验；非法条目直接丢弃，写 0600。"""
    clean = [e for e in (normalize_entry(x) for x in entries or []) if e]
    p = lore_path(sku, stem, root)
    if p is None:
        return False
    return _write_json(p, {"spec": LORE_SPEC, "spec_version": "1.0",
                           "sku": str(sku), "stem": str(stem or ""),
                           "entries": clean})


class PersonaLayerTab(QWidget):
    def __init__(self, layers=()):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "2–3 层；击穿条件只写形态（如「被替着作答」），"
            "不要写身世 / 童年 / 遭遇等事件词。"))
        self.rows = []
        for i in range(3):
            row = QHBoxLayout()
            row.addWidget(QLabel(f"第 {i + 1} 层"))
            edits = []
            for hint in ("触发", "表达", "击穿条件"):
                edit = QLineEdit()
                edit.setPlaceholderText(hint)
                row.addWidget(edit, 1)
                edits.append(edit)
            lay.addLayout(row)
            self.rows.append(edits)
        for index, item in enumerate(list(layers or [])[:3]):
            for edit, key in zip(self.rows[index],
                                 ("trigger", "expression", "break_condition")):
                edit.setText(str(item.get(key) or ""))
        lay.addStretch(1)

    def layers(self) -> list[dict]:
        out = []
        for trigger, expression, broken in self.rows:
            values = [x.text().strip() for x in (trigger, expression, broken)]
            if not any(values):
                continue
            out.append({"trigger": values[0], "expression": values[1],
                        "break_condition": values[2]})
        return out


class PersonaLoreTab(QWidget):
    def __init__(self, entries=()):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "触发词用逗号分隔；门槛双满足才注入。sayable 可预览，"
            "unsayable 永不进 prompt。"))
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        lay.addWidget(self.table, 1)
        tools = QHBoxLayout()
        add = QPushButton("加一条")
        add.clicked.connect(lambda: self.table.insertRow(self.table.rowCount()))
        tools.addWidget(add)
        drop = QPushButton("删选中")
        drop.clicked.connect(self._drop)
        tools.addWidget(drop)
        self.preview = QLabel("选中一行可预览 sayable")
        self.preview.setWordWrap(True)
        tools.addWidget(self.preview, 1)
        lay.addLayout(tools)
        self.table.itemSelectionChanged.connect(self._show_preview)
        for entry in entries or ():
            self._add(entry)

    def _add(self, entry: dict):
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [entry.get("id"), ",".join(entry.get("trigger") or []),
                  entry.get("min_hearts"), entry.get("min_familiarity"),
                  entry.get("fact"), entry.get("sayable"),
                  entry.get("unsayable"), entry.get("source")]
        for col, value in enumerate(values):
            self.table.setItem(row, col, QTableWidgetItem(
                "" if value is None else str(value)))

    def _drop(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def _show_preview(self):
        row = self.table.currentRow()
        if row < 0:
            return
        say = self.table.item(row, COLUMNS.index("sayable"))
        self.preview.setText(f"sayable 预览：{say.text() if say else ''}")

    def entries(self) -> list[dict]:
        out = []
        for row in range(self.table.rowCount()):
            def cell(name):
                item = self.table.item(row, COLUMNS.index(name))
                return item.text().strip() if item else ""
            triggers = [x.strip() for x in cell("trigger").replace("，", ",")
                        .split(",") if x.strip()]
            out.append({
                "id": cell("id"), "trigger": triggers,
                "min_hearts": cell("min_hearts") or 0,
                "min_familiarity": cell("min_familiarity") or 0,
                "fact": cell("fact"), "sayable": cell("sayable"),
                "unsayable": cell("unsayable"),
                "source": cell("source") or "observed",
            })
        return out


class PersonaOwnerTab(QWidget):
    """「对主人」：用户自述身份与共同故事，单聊每轮注入。"""

    def __init__(self, text=""):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            "写下你是这只桌宠的谁、你们之间的故事或约定。"
            "单聊时每轮都会带上；对话结束后仍按「关系 / 自动记忆」"
            "开关累计好感度与记忆。"))
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "例如：我是你的主人，也是每天陪你整理桌面的朋友。"
            "我们约好不替对方做决定，遇到难事可以先说结论。")
        self.editor.setPlainText(str(text or ""))
        lay.addWidget(self.editor, 1)

    def text(self) -> str:
        return self.editor.toPlainText().strip()


class PersonaEditorDialog(QDialog):
    def __init__(self, parent, sku: str, stem: str = ""):
        super().__init__(parent)
        self.sku, self.stem = sku, stem
        self.setWindowTitle(f"编辑人设 · {sku}__{stem}" if stem
                            else f"编辑人设 · {sku}")
        self.resize(760, 520)
        card = load_persona(sku, None, stem) or {}
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tab_owner = PersonaOwnerTab(card.get("owner_identity") or "")
        self.tab_layers = PersonaLayerTab(card.get("layers") or [])
        self.tab_lore = PersonaLoreTab(load_lore(sku, stem))
        self.tabs.addTab(self.tab_owner, "对主人")
        self.tabs.addTab(self.tab_layers, "性格形式层")
        self.tabs.addTab(self.tab_lore, "故事层")
        layout.addWidget(self.tabs, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self):
        layers = self.tab_layers.layers()
        if layers and not 2 <= len(layers) <= 3:
            QMessageBox.warning(self, "格式不对", "性格形式层需要 2–3 层。")
            return
        if not save_owner_identity(self.sku, self.stem, self.tab_owner.text()):
            QMessageBox.warning(self, "保存失败", "「对主人」没有写入。")
            return
        if not save_layers(self.sku, self.stem, layers):
            QMessageBox.warning(self, "保存失败",
                                "人设卡校验没通过（检查击穿条件与必填项）。")
            return
        if not save_lore_entries(self.sku, self.stem, self.tab_lore.entries()):
            QMessageBox.warning(self, "保存失败", "故事层没有写入。")
            return
        self.accept()
