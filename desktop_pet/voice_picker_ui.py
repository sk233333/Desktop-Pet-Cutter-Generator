#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌宠音色：Qwen3-TTS 内置音色 / 自定义参考音频克隆 + 语言 + 语速。

只在用户点「保存」时写盘；参考音频由 ``save_voice_card()`` 复制进配置目录。
没装 Qwen3-TTS（隔离 venv / 模型）也能保存，真正播放时由 SpeakWorker 判断
可用性并回退外部 TTS。
"""

from __future__ import annotations

import re
import weakref
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QDoubleSpinBox, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QVBoxLayout)

try:
    from . import voice_card
except ImportError:                    # 平铺 sys.path
    import voice_card

CUSTOM = "__custom__"
_PREVIEW_WORKERS: set = set()          # 试听线程在对话框关闭后也要活到播完
_AUDIO_FILTER = "参考音频 (*.wav *.flac *.mp3 *.m4a *.ogg)"


def _clone_speaker(sku: str, path: str) -> str:
    """参考音频对应的 speaker_id：带 sku 前缀，保证多席之间不重名。"""
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(path).stem)[:32] or "ref"
    prefix = re.sub(r"[^A-Za-z0-9_.-]", "_", str(sku or ""))[:24]
    return re.sub(r"[^A-Za-z0-9_.-]", "_", f"{prefix}_{stem}" if prefix else stem)[:64]


class _TranscribeWorker(QThread):
    """后台调用本机 ASR 命令，避免卡住音色对话框。"""

    done = pyqtSignal(str, str)        # (文本, 错误)

    def __init__(self, cfg, path: str, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.path = path

    def run(self):
        try:
            try:
                from . import voice_io
            except ImportError:
                import voice_io
            text = voice_io.transcribe(self.cfg, self.path)
        except Exception as exc:        # noqa: BLE001 —— 后台线程不能抛
            self.done.emit("", str(exc))
            return
        if text:
            self.done.emit(text.strip(), "")
        else:
            self.done.emit("", "没有识别结果（请检查 ASR 配置或音频内容）")


class VoicePickerDialog(QDialog):
    """一只桌宠的音色；``values()`` 返回可直接交给 save_voice_card 的 dict。"""

    def __init__(self, parent, sku: str, card=None, pool=None, cfg=None):
        super().__init__(parent)
        self.setWindowTitle(f"音色 · {sku}" if sku else "音色")
        self.resize(540, 440)
        self.sku = str(sku or "")
        self.cfg = cfg if isinstance(cfg, dict) else {}
        card = card if isinstance(card, dict) else {}
        pool = [c for c in (pool or []) if isinstance(c, dict)]
        self._loading = True
        self.ref_audio = str(card.get("ref_audio") or "")
        self.ref_text = str(card.get("ref_text") or "")

        known = [sid for sid, _label in voice_card.BUILTIN_VOICES]
        used = {str(c.get("speaker_id") or "") for c in pool
                if str(c.get("sku") or "") != self.sku}
        current = str(card.get("speaker_id") or "")
        if not current:
            free = [sid for sid in known if sid not in used]
            current = free[0] if free else voice_card.DEFAULT_SPEAKER
        is_clone = str(card.get("mode") or "") == "clone" and bool(self.ref_audio)

        self.combo = QComboBox()
        for sid, label in voice_card.BUILTIN_VOICES:
            self.combo.addItem(label, sid)
        self.combo.addItem("自定义参考音频（零样本克隆）…", CUSTOM)
        if is_clone:
            self.combo.setCurrentIndex(self.combo.findData(CUSTOM))
        else:
            index = self.combo.findData(current)
            self.combo.setCurrentIndex(index if index >= 0 else 0)
        self.combo.setToolTip("Qwen3-TTS 的 9 个内置音色；或选自己的参考音频做克隆")
        self.combo.currentIndexChanged.connect(self._on_pick)

        self.ref_edit = QLineEdit(self.ref_audio)
        self.ref_edit.setReadOnly(True)
        self.ref_edit.setPlaceholderText("未选择参考音频")
        self.btn_ref = QPushButton("选择…")
        self.btn_ref.setFixedWidth(72)
        self.btn_ref.clicked.connect(self._choose_ref)
        ref_row = QHBoxLayout()
        ref_row.addWidget(self.ref_edit, 1)
        ref_row.addWidget(self.btn_ref)

        self.ref_text_edit = QLineEdit(self.ref_text)
        self.ref_text_edit.setPlaceholderText("参考音频里说的原话（留空则只克隆音色）")
        self.ref_text_edit.setMaxLength(voice_card.MAX_REF_TEXT)
        self.btn_asr = QPushButton("识别")
        self.btn_asr.setFixedWidth(72)
        self.btn_asr.setToolTip("用本机已配置的 ASR 自动转写参考文本")
        self.btn_asr.clicked.connect(self._transcribe)
        ref_text_row = QHBoxLayout()
        ref_text_row.addWidget(self.ref_text_edit, 1)
        ref_text_row.addWidget(self.btn_asr)
        self._asr_worker = None

        self.chk_consent = QCheckBox(
            "我确认已获得声音本人的明确授权，仅在本机娱乐使用")
        self.chk_consent.setChecked(
            bool(str(card.get("reference_consent") or "").strip()))

        self.lang = QComboBox()
        for code, label in voice_card.available_langs():
            self.lang.addItem(label, code)
        lang = str(card.get("lang") or "") or voice_card.infer_lang(current)
        li = self.lang.findData(lang)
        self.lang.setCurrentIndex(li if li >= 0 else 0)
        self.lang.setToolTip("Qwen3-TTS 支持 10 种语言")

        self.spin = QDoubleSpinBox()
        self.spin.setRange(*voice_card.RATE_RANGE)
        self.spin.setDecimals(2)
        self.spin.setSingleStep(0.01)
        prosody = card.get("prosody") if isinstance(card.get("prosody"), dict) else {}
        rate = prosody.get("rate")
        rate = float(rate) if isinstance(rate, (int, float)) else 1.0
        self.spin.setValue(max(voice_card.RATE_RANGE[0],
                               min(voice_card.RATE_RANGE[1], rate)))
        self.spin.setToolTip("0.85 更慢，1.10 更快")

        self.spin_pitch = QDoubleSpinBox()
        self.spin_pitch.setRange(*voice_card.PITCH_RANGE)
        self.spin_pitch.setDecimals(1)
        self.spin_pitch.setSingleStep(1.0)
        self.spin_pitch.setSuffix(" 半音")
        pitch = prosody.get("pitch")
        pitch = float(pitch) if isinstance(pitch, (int, float)) else 0.0
        self.spin_pitch.setValue(max(voice_card.PITCH_RANGE[0],
                                     min(voice_card.PITCH_RANGE[1], pitch)))
        self.spin_pitch.setToolTip("负值更低沉，正值更明亮；±12 为上限")

        self.spin_volume = QDoubleSpinBox()
        self.spin_volume.setRange(*voice_card.VOLUME_RANGE)
        self.spin_volume.setDecimals(2)
        self.spin_volume.setSingleStep(0.05)
        volume = prosody.get("volume")
        volume = float(volume) if isinstance(volume, (int, float)) else 1.0
        self.spin_volume.setValue(max(voice_card.VOLUME_RANGE[0],
                                      min(voice_card.VOLUME_RANGE[1], volume)))
        self.spin_volume.setToolTip("0.50 更轻，1.50 更响")

        self.form = QFormLayout()
        self.form.addRow(QLabel("音色"), self.combo)
        self.row_ref = QLabel("参考音频")
        self.form.addRow(self.row_ref, ref_row)
        self.row_ref_text = QLabel("参考文本")
        self.form.addRow(self.row_ref_text, ref_text_row)
        self.row_consent = QLabel("授权确认")
        self.form.addRow(self.row_consent, self.chk_consent)
        self.form.addRow(QLabel("语言"), self.lang)
        self.form.addRow(QLabel("语速"), self.spin)
        self.form.addRow(QLabel("音高"), self.spin_pitch)
        self.form.addRow(QLabel("音量"), self.spin_volume)

        self.btn_try = QPushButton("试听")
        self.btn_try.setFixedWidth(72)
        self.btn_try.clicked.connect(self._preview)
        self._try_worker = None
        self.form.addRow(QLabel("试听"), self.btn_try)

        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        try:
            from . import tts_adapter
        except ImportError:
            import tts_adapter
        self._qwen_ready = tts_adapter.QwenTTSPlayer.available()
        self.btn_try.setToolTip("用当前音色试听一句")
        hint = QLabel(
            "保存后，这只桌宠下一条回复就会用该音色。"
            if self._qwen_ready else
            "当前环境未装好 Qwen3-TTS（隔离 venv / 模型）。设置会先保存，"
            "装好后重启应用自动生效。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#7b8798;")
        lay.addWidget(hint)
        if not self._qwen_ready:
            self.btn_install = QPushButton("查看安装步骤…")
            self.btn_install.clicked.connect(self._show_install)
            lay.addWidget(self.btn_install)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#7b8798;")
        lay.addWidget(self.status)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._loading = False
        self._sync_rows()

    # ------------------------------------------------------------------
    def _is_clone(self) -> bool:
        return self.combo.currentData() == CUSTOM

    def _sync_rows(self):
        clone = self._is_clone()
        for widget in (self.row_ref, self.ref_edit, self.btn_ref,
                       self.row_ref_text, self.ref_text_edit, self.btn_asr,
                       self.row_consent, self.chk_consent):
            widget.setVisible(clone)
        if clone:
            self.btn_asr.setEnabled(self._asr_ready())

    def _asr_ready(self) -> bool:
        try:
            try:
                from . import voice_io
            except ImportError:
                import voice_io
            return voice_io.asr_ready(self.cfg)
        except Exception:              # noqa: BLE001 —— 未配置就是不可用
            return False

    def _transcribe(self):
        if self._asr_worker is not None or not self.ref_audio:
            if not self.ref_audio:
                self.status.setText("请先选择参考音频。")
                self.status.setStyleSheet("color:#c0392b;")
            return
        if not self._asr_ready():
            self.status.setText("本机没有配置 ASR 命令（agent.json → voice.asr）。")
            self.status.setStyleSheet("color:#c0392b;")
            return
        worker = _TranscribeWorker(self.cfg, self.ref_audio, self)
        self._asr_worker = worker
        self.btn_asr.setEnabled(False)
        self.btn_asr.setText("识别中…")
        self.status.setText("正在转写参考文本…")
        self.status.setStyleSheet("color:#7b8798;")

        def _done(text, error):
            self._asr_worker = None
            self.btn_asr.setEnabled(self._asr_ready())
            self.btn_asr.setText("识别")
            if text:
                self.ref_text_edit.setText(text)
                self.status.setText("已填入识别结果，可手动修正。")
                self.status.setStyleSheet("color:#2e7d32;")
            else:
                self.status.setText("识别失败：" + (error or "未知原因"))
                self.status.setStyleSheet("color:#c0392b;")

        worker.done.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _show_install(self):
        try:
            from . import tts_adapter
        except ImportError:
            import tts_adapter
        steps = "\n".join(tts_adapter.install_steps())
        box = QMessageBox(self)
        box.setWindowTitle("安装 Qwen3-TTS（可选）")
        box.setText("在终端逐条执行以下命令；装好后重启桌宠应用。")
        box.setDetailedText(steps)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _on_pick(self, _index: int):
        if self._loading:
            return
        if self._is_clone():
            self._sync_rows()
            self._choose_ref()
            return
        self.ref_audio = ""
        self.ref_text = ""
        self.ref_edit.clear()
        self.ref_text_edit.clear()
        self._sync_rows()
        speaker = str(self.combo.currentData() or "")
        li = self.lang.findData(voice_card.infer_lang(speaker))
        if li >= 0:
            self.lang.setCurrentIndex(li)

    def _choose_ref(self):
        start = str(Path(self.ref_audio).parent) if self.ref_audio else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择参考音频", start, _AUDIO_FILTER)
        if not path:                   # 取消选择：退回内置音色
            if not self.ref_audio:
                self._loading = True
                self.combo.setCurrentIndex(0)
                self._loading = False
                self._sync_rows()
            return
        self.ref_audio = path
        self.ref_edit.setText(path)
        if not self.ref_text_edit.text().strip():
            self.ref_text = ""
        self._sync_rows()

    # ------------------------------------------------------------------
    def _preview(self):
        """用当前设置试听一句；合成期间按钮禁用，避免叠加。"""
        if self._try_worker is not None:
            return
        if not self._qwen_ready:
            self.status.setText(
                "试听失败：当前环境没有装好 Qwen3-TTS（隔离 venv 或模型缺失）。"
                "装好后请重启桌宠应用再试。")
            self.status.setStyleSheet("color:#c0392b;")
            return
        values = self.values()
        if values["mode"] == "clone" and not values["ref_audio"]:
            self.status.setText("试听失败：请先选择参考音频。")
            self.status.setStyleSheet("color:#c0392b;")
            return
        card = {
            "mode": values["mode"],
            "speaker_id": values["speaker_id"],
            "ref_audio": values["ref_audio"],
            "ref_text": values["ref_text"],
            "lang": values["lang"],
            "prosody": {"rate": values["rate"], "pitch": values["pitch"],
                        "volume": values["volume"]},
        }
        label = (Path(values["ref_audio"]).stem if values["mode"] == "clone"
                 else values["speaker_id"])
        try:
            from .chat_worker import SpeakWorker
        except ImportError:
            from chat_worker import SpeakWorker
        worker = SpeakWorker(
            {}, f"你好，我是 {label}，这是我的声音。", card=card)
        self._try_worker = worker
        self.btn_try.setEnabled(False)
        self.btn_try.setText("合成中…")
        self.status.setText("正在合成，首次加载模型可能要十几秒…")
        self.status.setStyleSheet("color:#7b8798;")
        ref = weakref.ref(self)

        def _done(ok):
            dialog = ref()
            if dialog is not None:
                try:
                    dialog._try_worker = None
                    dialog.btn_try.setEnabled(True)
                    dialog.btn_try.setText("试听")
                    if ok:
                        dialog.status.setText("试听完成。")
                        dialog.status.setStyleSheet("color:#2e7d32;")
                    else:
                        dialog.status.setText(
                            "试听失败：" + (worker.error or "没有可用音频设备"))
                        dialog.status.setStyleSheet("color:#c0392b;")
                except RuntimeError:   # 对话框已销毁
                    pass

        worker.done.connect(_done)
        _PREVIEW_WORKERS.add(worker)
        worker.finished.connect(lambda: _PREVIEW_WORKERS.discard(worker))
        worker.start()

    def accept(self):
        if self._is_clone():
            if not self.ref_audio:
                self.status.setText("克隆模式需要先选择参考音频。")
                self.status.setStyleSheet("color:#c0392b;")
                return
            if not self.chk_consent.isChecked():
                self.status.setText(
                    "克隆真人声音前，请先勾选「已获得声音本人授权」。")
                self.status.setStyleSheet("color:#c0392b;")
                return
        super().accept()

    def _consent_text(self) -> str:
        if self.chk_consent.isChecked():
            return "用户确认已获得声音本人授权，仅限本机娱乐使用"
        return ""

    def values(self) -> dict:
        """返回给 ``save_voice_card()`` 的参数。"""
        if self._is_clone():
            mode = "clone"
            speaker = _clone_speaker(self.sku, self.ref_audio) \
                if self.ref_audio else ""
            ref_audio = self.ref_audio
            ref_text = self.ref_text_edit.text().strip()
        else:
            mode = "custom"
            speaker = str(self.combo.currentData() or "")
            ref_audio = ""
            ref_text = ""
        return {
            "mode": mode,
            "speaker_id": speaker,
            "rate": float(self.spin.value()),
            "pitch": float(self.spin_pitch.value()),
            "volume": float(self.spin_volume.value()),
            "ref_audio": ref_audio,
            "ref_text": ref_text,
            "lang": str(self.lang.currentData() or voice_card.DEFAULT_LANG),
            "consent": self._consent_text(),
        }
