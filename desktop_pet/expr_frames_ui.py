#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""表情中间帧编辑器：在两张 PNG 之间插值，写入 manifest.expr_frames。

入口在 AI 助手面板「表情中间帧…」；只对当前画布正在编辑的 SKU / 素材生效。
写盘仍走 ``upgrade_core.commit_changes()`` 单一闸门。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                             QMessageBox, QPlainTextEdit, QPushButton,
                             QSpinBox, QVBoxLayout)

try:
    from .ai_motion_contract import EXPRESSION_STATES
    from .completers.base import ChangeSet
    from .expr_frames_build import build_expr_changeset
    from .frame_redraw import interleave
except ImportError:
    from ai_motion_contract import EXPRESSION_STATES
    from completers.base import ChangeSet
    from expr_frames_build import build_expr_changeset
    from frame_redraw import interleave


def _load_rgba(path: Path):
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"读不到图片：{path.name}")
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2RGBA)
    if img.shape[2] == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2RGBA)
    return cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)


class ExprFramesDialog(QDialog):
    """两帧之间插值；生成文件并登记到 items[].expr_frames。"""

    def __init__(self, parent, target):
        super().__init__(parent)
        self.sku, self.stem, self.out_dir, self.item_index, self.item = target
        self.setWindowTitle("表情中间帧")
        self.resize(620, 560)
        self.setMinimumSize(520, 460)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        head = QLabel(f"为「{self.stem}」生成表情过渡帧")
        head.setStyleSheet("font-size:17px;font-weight:800;")
        lay.addWidget(head)
        sub = QLabel("选两张同尺寸 PNG，在它们之间插值；结果写入 manifest 的 "
                     "expr_frames，运行时按 hold_ms 播放。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#7b8798;")
        lay.addWidget(sub)

        pngs = sorted(p.name for p in Path(self.out_dir).glob("*.png"))
        self._pngs = pngs

        row = QHBoxLayout()
        row.addWidget(QLabel("表情"))
        self.cb_state = QComboBox()
        self.cb_state.addItems(list(EXPRESSION_STATES))
        self.cb_state.currentTextChanged.connect(self._apply_defaults)
        row.addWidget(self.cb_state, 1)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("起始帧"))
        self.cb_start = QComboBox()
        self.cb_start.addItems(pngs)
        self.cb_start.currentTextChanged.connect(self._update_preview)
        row.addWidget(self.cb_start, 1)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("结束帧"))
        self.cb_end = QComboBox()
        self.cb_end.addItems(pngs)
        self.cb_end.currentTextChanged.connect(self._update_preview)
        row.addWidget(self.cb_end, 1)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("帧数"))
        self.sp_count = QSpinBox()
        self.sp_count.setRange(2, 8)
        self.sp_count.setValue(4)
        row.addWidget(self.sp_count)
        row.addSpacing(12)
        row.addWidget(QLabel("每帧保持"))
        self.sp_hold = QSpinBox()
        self.sp_hold.setRange(16, 2000)
        self.sp_hold.setSingleStep(10)
        self.sp_hold.setValue(120)
        self.sp_hold.setSuffix(" ms")
        row.addWidget(self.sp_hold)
        row.addStretch(1)
        lay.addLayout(row)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#7b8798;")
        lay.addWidget(self.status)

        self.preview = QLabel("预览不可用")
        self.preview.setMinimumHeight(150)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(
            "background:#ffffff;border:1px solid #dfeaf8;border-radius:10px;"
            "color:#8d99a8;")
        lay.addWidget(self.preview)

        preview = QLabel("生成后会覆盖该表情已有的中间帧；不会改 base 图或其它表情。")
        preview.setWordWrap(True)
        preview.setStyleSheet("color:#8d99a8;")
        lay.addWidget(preview)

        btns = QHBoxLayout()
        self.btn_del = QPushButton("删除该表情中间帧")
        self.btn_del.clicked.connect(self._delete_slot)
        self.btn_go = QPushButton("生成并写入")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._generate)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_del)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        btns.addWidget(self.btn_go)
        lay.addLayout(btns)

        self._apply_defaults(self.cb_state.currentText())
        if len(pngs) < 2:
            self.btn_go.setEnabled(False)
            self.status.setText("这个 SKU 至少需要两张 PNG；可先用 AI 生成参数"
                                "生成表情覆盖层，再来做中间帧。")

    def _apply_defaults(self, state: str):
        if getattr(self, "_applying", False):
            return
        self._applying = True
        try:
            self._pick_defaults(state)
        finally:
            self._applying = False

    def _pick_defaults(self, state: str):
        overlays = self.item.get("expr_overlays")
        target = ""
        if isinstance(overlays, dict) and isinstance(overlays.get(state), dict):
            target = str(overlays[state].get("overlay") or "")
        if target and self.cb_start.findText(target) < 0:
            self.cb_start.addItem(target)
            self.cb_end.addItem(target)
        if target and self.cb_start.findText(target) >= 0:
            self.cb_start.setCurrentText(target)
        if self._pngs:
            base_name = f"{self.stem}.png"
            other = next((n for n in self._pngs
                          if n not in (target, base_name)
                          and self._same_size(n, target or base_name)),
                         target or self._pngs[0])
            self.cb_end.setCurrentText(other)
        self._update_preview()

    def _same_size(self, name: str, ref: str) -> bool:
        """默认结束帧挑同尺寸的，避免一开窗就撞尺寸错误。"""
        try:
            root = Path(self.out_dir)
            a = cv2.imread(str(root / name), cv2.IMREAD_UNCHANGED)
            b = cv2.imread(str(root / ref), cv2.IMREAD_UNCHANGED)
            return (a is not None and b is not None
                    and a.shape[:2] == b.shape[:2])
        except (OSError, ValueError):
            return False

    def _update_preview(self):
        """把插值中点合成到浅灰底上预览；尺寸不一致时直接说明。"""
        if not hasattr(self, "preview"):
            return
        start_name = self.cb_start.currentText().strip()
        end_name = self.cb_end.currentText().strip()
        if not start_name or not end_name:
            self.preview.setText("预览不可用")
            return
        try:
            start = _load_rgba(Path(self.out_dir) / start_name)
            end = _load_rgba(Path(self.out_dir) / end_name)
        except (OSError, ValueError):
            self.preview.setText("预览不可用")
            return
        if start.shape != end.shape:
            self.preview.setText(
                f"尺寸不一致：{start.shape[1]}×{start.shape[0]} 与 "
                f"{end.shape[1]}×{end.shape[0]}")
            return
        mid = interleave(start, end, 3)[1]
        h, w = mid.shape[:2]
        if max(h, w) > 260:
            scale = 260.0 / max(h, w)
            mid = cv2.resize(mid, (max(1, int(w * scale)),
                                   max(1, int(h * scale))),
                             interpolation=cv2.INTER_AREA)
            h, w = mid.shape[:2]
        alpha = mid[..., 3:4].astype(np.float32) / 255.0
        rgb = (mid[..., :3].astype(np.float32) * alpha
               + 240.0 * (1.0 - alpha)).astype(np.uint8)
        img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(img))

    def _commit(self, changeset):
        import upgrade_core
        out_dir = Path(self.out_dir)
        info = next((s for s in upgrade_core.scan_skus(out_dir.parent)
                     if s.name == self.sku), None)
        if info is None:
            info = upgrade_core.SkuInfo(
                name=self.sku, dir=out_dir,
                manifest_path=out_dir / upgrade_core.MANIFEST_NAME,
                manifest={}, schema_version=2, sku_field=self.sku)
        try:
            result = upgrade_core.commit_changes(info, changeset)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "表情中间帧", f"写入失败：{exc}")
            return None
        if not result.report.ok:
            QMessageBox.warning(self, "表情中间帧",
                                "写入失败（已回滚）：\n" + result.report.text)
            return None
        return result

    def _generate(self):
        start_name = self.cb_start.currentText().strip()
        end_name = self.cb_end.currentText().strip()
        if not start_name or not end_name:
            return
        try:
            start = _load_rgba(Path(self.out_dir) / start_name)
            end = _load_rgba(Path(self.out_dir) / end_name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "表情中间帧", str(exc))
            return
        if start.shape != end.shape:
            QMessageBox.warning(
                self, "表情中间帧",
                f"两张图尺寸不同：{start.shape[1]}×{start.shape[0]} 与 "
                f"{end.shape[1]}×{end.shape[0]}，请先裁成同尺寸。")
            return
        state = self.cb_state.currentText()
        try:
            changeset, slot = build_expr_changeset(
                sku=self.sku, stem=self.stem, state=state,
                item_index=self.item_index, item=self.item,
                start=start, end=end, count=self.sp_count.value(),
                hold_ms=self.sp_hold.value())
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "表情中间帧", f"生成失败：{exc}")
            return
        result = self._commit(changeset)
        if result is None:
            return
        self.item["expr_frames"] = slot
        self.status.setText(
            f"已写入 {state} 的 {self.sp_count.value()} 帧："
            + "、".join(result.written or []))
        QMessageBox.information(
            self, "表情中间帧",
            f"已为「{state}」写入 {self.sp_count.value()} 帧。\n"
            "下次召唤这只桌宠时生效。")

    def _delete_slot(self):
        state = self.cb_state.currentText()
        slot = dict(self.item.get("expr_frames") or {})
        if state not in slot:
            self.status.setText(f"「{state}」还没有中间帧。")
            return
        if QMessageBox.question(
                self, "删除中间帧",
                f"删除「{state}」的 {len(slot[state])} 帧登记？\n"
                "PNG 文件会留在目录里，运行时不再播放。") \
                != QMessageBox.StandardButton.Yes:
            return
        slot.pop(state, None)
        cs = ChangeSet(
            sku=self.sku, completer="expr_frames",
            candidate_id="expr_frames_delete", files={},
            manifest_patch={
                f"items/{self.item_index}/expr_frames": slot},
            notes=f"删除表情中间帧：{state}")
        result = self._commit(cs)
        if result is None:
            return
        self.item["expr_frames"] = slot
        self.status.setText(f"已删除「{state}」的中间帧登记。")
