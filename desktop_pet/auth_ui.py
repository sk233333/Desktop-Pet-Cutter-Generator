#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AUTH-01/02/03 的界面入口：只调用既有模块，不新增能力。

三块界面共用同一套底线：

* 默认关：配置未就绪只展示原因，不发起网络 / 子进程 / 模型调用；
* 网络与推理全部放 ``QThread``，GUI 线程只做确认、展示与派发；
* 云收件箱动作只走 ``actions_allow`` 白名单，执行仍交给 ``ActionBridge``。

表情不设独立入口：对话回复自带的 ``emotion`` 已由 ``pet_window`` 直接交给
``arbiter.request("interaction", "expr")``，不再单独调模型选表情。

本模块顶层 import PyQt6，因此 Qt-free 测试不得收集；无 PyQt6 的环境
需要整体跳过，不能为了测试往五包里加 Qt。
"""

from __future__ import annotations

import os

from PyQt6.QtCore import QObject, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog,
                             QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

_QSS = """
QDialog { background: #fbfeff; }
QLabel#head { font-size: 18px; font-weight: 800; color: #3f4d5f; }
QLabel#hint { color: #7b8798; }
QLabel#state { color: #4a5568; }
QGroupBox {
    background: #ffffff; border: 2px dashed #dfeaf8; border-radius: 18px;
    margin-top: 16px; padding: 14px 12px 12px 12px;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 12px; padding: 2px 10px;
    background: #fff1d6; border-radius: 10px; color: #9b6a1c;
    font-weight: 700;
}
QPushButton {
    background: #ffffff; border: 2px solid #e3ecf9; border-radius: 14px;
    padding: 6px 12px; color: #4a5568; font-weight: 600;
}
QPushButton:hover { background: #f3fbff; border-color: #b9ddf6; }
QPushButton:disabled {
    color: #b9c2d0; background: #f8fafd; border-color: #eef2f8;
}
QPushButton#primary {
    background: #ffb057; color: #ffffff; border: 2px solid #f29a3f;
    font-weight: 700;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #ffffff; border: 2px solid #e3ecf9; border-radius: 10px;
    padding: 4px 8px; color: #3f4d5f;
}
"""

_REASON_TEXT = {
    "disabled": "开关未开",
    "not_ready": "配置未就绪",
    "fetch_failed": "拉取失败",
    "backend_failed": "识别后端失败",
    "receipt_off": "回执开关未开",
    "post_failed": "回执投递失败",
    "ok": "成功",
}


def _reason_text(reason) -> str:
    return _REASON_TEXT.get(str(reason or ""), str(reason or "未知"))


def _load_cfg() -> dict:
    try:
        from .chat_contract import load_agent_config
    except ImportError:
        from chat_contract import load_agent_config
    try:
        return load_agent_config()
    except Exception:
        return {}


class _Worker(QThread):
    """把一次阻塞调用放到后台；成功值走 object 信号，异常只带文本。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
        except Exception as exc:                     # noqa: BLE001
            self.failed.emit(str(exc) or exc.__class__.__name__)
        else:
            self.done.emit(result)


def _confirm(parent, title: str, text: str) -> bool:
    return QMessageBox.question(
        parent, title, text) == QMessageBox.StandardButton.Yes


# ---------------------------------------------------------------- AUTH-01
class _InboxRelay(QObject):
    """轮询线程 → GUI 线程的唯一通道；跨线程 emit 由 Qt 排队。"""

    arrived = pyqtSignal(str, object)


class CloudInboxDialog(QDialog):
    """云办公收件箱：就绪检查、手动拉取、白名单执行、回执、可选轮询。"""

    def __init__(self, parent=None, cfg=None, executor=None):
        super().__init__(parent)
        self.cfg = cfg if isinstance(cfg, dict) else _load_cfg()
        self._executor = executor
        try:
            from . import cloud_inbox as ci
        except ImportError:
            import cloud_inbox as ci
        self._ci = ci
        cloud = self.cfg.get("cloud") if isinstance(self.cfg, dict) else None
        inbox = cloud.get("inbox") if isinstance(cloud, dict) else None
        self._conf = ci.InboxConfig.from_dict(inbox)
        self._ready = ci.inbox_ready(self._conf)
        self._events: list[dict] = []
        self._last_executed: list[str] = []
        self._exec_summary = ""
        self._worker = None
        self._poller = None
        self._relay = None
        self._receipt_workers: list[QThread] = []
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._refresh_poll_status)

        self.setWindowTitle("云办公收件箱")
        self.resize(760, 640)
        self.setMinimumSize(620, 520)
        self.setStyleSheet(_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(10)

        head = QLabel("云办公收件箱")
        head.setObjectName("head")
        root.addWidget(head)
        hint = QLabel("默认关；只有 enabled / consent / https 地址 / 密钥环境变量"
                      "四项都满足才会联网。执行只认 actions_allow 白名单，"
                      "动作仍由桌宠的 ActionBridge 负责；不显示 key 内容。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        box = QGroupBox("就绪状态")
        bl = QVBoxLayout(box)
        self.lbl_state = QLabel(self._state_text())
        self.lbl_state.setObjectName("state")
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.lbl_state)
        root.addWidget(box)

        self.tb_events = QTableWidget(0, 4)
        self.tb_events.setHorizontalHeaderLabels(
            ["动作 ID", "类型", "文本", "情绪"])
        self.tb_events.horizontalHeader().setStretchLastSection(True)
        self.tb_events.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers)
        self.tb_events.setMinimumHeight(170)
        root.addWidget(self.tb_events, 1)

        self.lbl_status = QLabel("还没有拉取。")
        self.lbl_status.setObjectName("hint")
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)
        self.lbl_poll = QLabel("")
        self.lbl_poll.setObjectName("hint")
        self.lbl_poll.setWordWrap(True)
        root.addWidget(self.lbl_poll)

        row = QHBoxLayout()
        self.btn_pull = QPushButton("拉取一次…")
        self.btn_pull.clicked.connect(self._pull)
        self.btn_run = QPushButton("执行白名单动作…")
        self.btn_run.clicked.connect(self._execute)
        self.btn_receipt = QPushButton("发送回执…")
        self.btn_receipt.clicked.connect(self._send_receipts)
        self.btn_poll = QPushButton("开始后台轮询")
        self.btn_poll.clicked.connect(self._toggle_poll)
        row.addWidget(self.btn_pull)
        row.addWidget(self.btn_run)
        row.addWidget(self.btn_receipt)
        row.addWidget(self.btn_poll)
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        row.addWidget(btn_close)
        root.addLayout(row)
        self._refresh_buttons()

    def _state_text(self) -> str:
        conf = self._conf
        key_state = "未配置"
        if conf.key_env:
            key_state = ("已设置" if os.environ.get(conf.key_env)
                         else "未设置")
        allow = "、".join(conf.actions_allow) or "空（不会执行任何动作）"
        key_line = ("密钥环境变量：未配置" if not conf.key_env
                    else f"密钥环境变量：{conf.key_env}（{key_state}）")
        return "\n".join([
            f"开关 enabled：{'开' if conf.enabled else '关'}",
            f"用户同意 consent：{'已确认' if conf.consent else '未确认'}",
            "地址 base_url："
            + ("https 已配置" if conf.base_url.startswith("https://")
               else "未配置 https"),
            key_line,
            f"动作白名单 actions_allow：{allow}",
            f"回执 receipt：{'开' if conf.receipt else '关'}",
            f"轮询间隔：{conf.poll_ms} ms · 单次上限 {conf.max_events} 条",
        ])

    def _refresh_buttons(self):
        busy = self._worker is not None and self._worker.isRunning()
        polling = self._poller is not None
        self.btn_pull.setEnabled(self._ready and not busy and not polling)
        self.btn_run.setEnabled(
            bool(self._events) and not busy and self._executor is not None)
        self.btn_receipt.setEnabled(
            bool(self._last_executed) and self._conf.receipt and not busy)
        self.btn_poll.setEnabled(
            self._ready and self._executor is not None and not busy)
        self.btn_poll.setText("停止后台轮询" if polling else "开始后台轮询")

    def _start_worker(self, fn, on_done):
        if self._worker is not None and self._worker.isRunning():
            return
        worker = _Worker(fn, self)
        worker.done.connect(on_done)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(lambda: self._on_worker_finished(worker))
        self._worker = worker
        self._refresh_buttons()
        worker.start()

    def _on_worker_failed(self, message: str):
        self.lbl_status.setText(f"失败：{message}")

    def _on_worker_finished(self, worker):
        if self._worker is worker:
            self._worker = None
        worker.deleteLater()
        self._refresh_buttons()

    # ------------------------------------------------------------ 拉取
    def _pull(self):
        if not self._ready:
            QMessageBox.information(
                self, "云办公收件箱", "配置未就绪，不会联网。\n"
                "需要 enabled=true、consent=true、https 地址，"
                "且 key_env 指向的环境变量非空。")
            return
        if not _confirm(
                self, "云办公收件箱",
                f"将向已配置的服务发起一次 GET /inbox。\n"
                f"最多读取 {self._conf.max_events} 条事件，"
                "只保留 kind / text / emotion / action_id / ts。继续？"):
            return
        self.lbl_status.setText("正在拉取…")
        self._start_worker(
            lambda: self._ci.fetch_events(
                self._conf,
                logger=lambda line: print(f"[inbox] {line}", flush=True)),
            self._on_fetched)

    def _on_fetched(self, result):
        result = result if isinstance(result, dict) else {}
        if result.get("fetched") is not True:
            self._events = []
            self.tb_events.setRowCount(0)
            self.lbl_status.setText(
                f"未拉取：{_reason_text(result.get('reason'))}")
            self._refresh_buttons()
            return
        events = result.get("events") or []
        self._events = [item for item in events if isinstance(item, dict)]
        self._fill_events()
        self.lbl_status.setText(
            f"已拉取 {len(self._events)} 条事件；执行前还会再确认一次。")
        self._refresh_buttons()

    def _fill_events(self):
        self.tb_events.setRowCount(0)
        for event in self._events:
            row = self.tb_events.rowCount()
            self.tb_events.insertRow(row)
            for col, key in enumerate(("action_id", "kind", "text",
                                       "emotion")):
                item = QTableWidgetItem(str(event.get(key) or ""))
                self.tb_events.setItem(row, col, item)

    # ------------------------------------------------------------ 执行
    def _execute(self):
        if self._executor is None:
            QMessageBox.information(self, "云办公收件箱",
                                    "当前窗口没有动作入口，无法执行。")
            return
        if not self._events:
            return
        allow = "、".join(self._conf.actions_allow) or "（空）"
        if not _confirm(
                self, "执行白名单动作",
                f"将按 actions_allow 执行：{allow}\n"
                f"白名单外的事件只记为跳过，不会猜测或执行。\n"
                "动作仍由 ActionBridge 判断是否需要二次确认。继续？"):
            return

        def handler(action_id, event):
            ok = bool(self._executor(action_id, event))
            if not ok:
                raise RuntimeError("动作未执行")

        outcome = self._ci.dispatch_events(
            self._events, handler, allow=self._conf.actions_allow)
        self._last_executed = list(outcome.get("executed") or [])
        skipped = list(outcome.get("skipped") or [])
        failed = list(outcome.get("failed") or [])
        skipped_text = ""
        if skipped:
            shown = "、".join(skipped[:3]) + ("…" if len(skipped) > 3 else "")
            skipped_text = f"（{shown}）"
        self._exec_summary = (
            f"执行完成：执行 {len(self._last_executed)}，"
            f"跳过 {len(skipped)}{skipped_text}，失败 {len(failed)}。")
        self.lbl_status.setText(self._exec_summary)
        self._refresh_buttons()

    # ------------------------------------------------------------ 回执
    def _send_receipts(self):
        ids = list(self._last_executed)
        if not ids:
            return
        if self._conf.receipt is not True:
            QMessageBox.information(
                self, "云办公收件箱",
                "回执开关未开；在 cloud.inbox.receipt=true 后才会投递。")
            return
        if not _confirm(
                self, "发送回执",
                f"将为 {len(ids)} 条已执行动作投递回执，"
                "每条约 action_id / status 两个字段。继续？"):
            return
        self.lbl_status.setText("正在投递回执…")
        self._start_worker(lambda: self._post_receipts(ids),
                           self._on_receipts)

    def _post_receipts(self, ids):
        out = []
        for action_id in ids:
            out.append(self._ci.post_receipt(
                self._conf, {"action_id": action_id, "status": "done"}))
        return out

    def _on_receipts(self, results):
        results = results if isinstance(results, list) else []
        delivered = sum(1 for item in results
                        if isinstance(item, dict)
                        and item.get("delivered") is True)
        prefix = f"{self._exec_summary} " if self._exec_summary else ""
        self.lbl_status.setText(
            f"{prefix}回执：成功 {delivered} / {len(results)}。")

    # ------------------------------------------------------------ 轮询
    def _toggle_poll(self):
        if self._poller is not None:
            self._poller.stop()
            self._poller = None
            self._poll_timer.stop()
            self.lbl_poll.setText("后台轮询已停止。")
            self._refresh_buttons()
            return
        if not _confirm(
                self, "开始后台轮询",
                f"将每 {self._conf.poll_ms} ms 拉取一次，"
                "并自动执行 actions_allow 内的动作。\n"
                "白名单外的动作只跳过；回执按 receipt 开关投递。\n"
                "关闭本窗口会停止轮询。继续？"):
            return
        relay = _InboxRelay(self)
        relay.arrived.connect(self._on_poll_event,
                              Qt.ConnectionType.QueuedConnection)
        self._relay = relay
        poller = self._ci.InboxPoller(
            self._conf,
            handler=lambda action_id, event: relay.arrived.emit(
                str(action_id), event))
        poller.start()
        self._poller = poller
        self._poll_timer.start(1000)
        self.lbl_poll.setText("后台轮询已启动。")
        self._refresh_buttons()

    def _on_poll_event(self, action_id: str, event):
        """GUI 线程执行；回执放后台线程，避免卡住轮询展示。"""
        if self._executor is None:
            return
        try:
            ok = bool(self._executor(action_id, event))
        except Exception as exc:                     # noqa: BLE001
            self.lbl_poll.setText(f"动作 {action_id} 失败：{exc}")
            return
        self.lbl_poll.setText(
            f"最近动作：{action_id} → {'已执行' if ok else '未执行'}")
        if ok and self._conf.receipt is True:
            worker = _Worker(
                lambda: self._ci.post_receipt(
                    self._conf, {"action_id": action_id, "status": "done"}),
                self)
            self._receipt_workers.append(worker)
            worker.finished.connect(
                lambda w=worker: self._drop_receipt_worker(w))
            worker.start()

    def _drop_receipt_worker(self, worker):
        if worker in self._receipt_workers:
            self._receipt_workers.remove(worker)
        worker.deleteLater()

    def _refresh_poll_status(self):
        if self._poller is None:
            return
        status = self._poller.status()
        self.lbl_poll.setText(
            f"轮询{'运行中' if status.get('running') else '已停'} · "
            f"拉取 {status.get('polls', 0)} 次 · "
            f"派发 {status.get('executed', 0)} · "
            f"跳过 {status.get('skipped', 0)} · "
            f"失败 {status.get('failed', 0)} · "
            f"{_reason_text(status.get('last_reason'))}")

    def _stop_poll(self):
        if self._poller is not None:
            self._poller.stop()
            self._poller = None
        self._poll_timer.stop()

    def _busy(self) -> bool:
        return ((self._worker is not None and self._worker.isRunning())
                or any(worker.isRunning()
                       for worker in self._receipt_workers))

    def reject(self):
        self._stop_poll()
        if self._busy():
            self.lbl_status.setText("正在执行请求，请等当前请求结束后再关闭。")
            return
        super().reject()

    def closeEvent(self, event):
        self._stop_poll()
        if self._busy():
            self.lbl_status.setText("正在执行请求，请等当前请求结束后再关闭。")
            event.ignore()
            return
        super().closeEvent(event)


# ---------------------------------------------------------------- AUTH-02
class TextGuideDialog(QDialog):
    """文本引导框选：选图 + 文本提示 → 调用 ai_cut_box.detect_boxes。"""

    def __init__(self, parent=None, cfg=None, image_path: str = ""):
        super().__init__(parent)
        self.cfg = cfg if isinstance(cfg, dict) else _load_cfg()
        try:
            from . import ai_cut_box as cb
        except ImportError:
            import ai_cut_box as cb
        self._cb = cb
        self._conf = cb.text_guide_config(self.cfg)
        self._boxes: list[dict] = []
        self._worker = None

        self.setWindowTitle("文本引导框选")
        self.resize(760, 700)
        self.setMinimumSize(620, 560)
        self.setStyleSheet(_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(10)

        head = QLabel("文本引导框选主体")
        head.setObjectName("head")
        root.addWidget(head)
        hint = QLabel("默认关；只在本地运行配置好的命令后端或本地权重，"
                      "不下载权重、不联网。结果只读预览，不自动改切割框。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QGroupBox("输入")
        grid = QGridLayout(form)
        self.ed_image = QLineEdit(image_path or "")
        self.ed_image.setPlaceholderText("选择一张手办照片")
        btn_pick = QPushButton("选择图片…")
        btn_pick.clicked.connect(self._pick_image)
        self.ed_prompt = QLineEdit(self._conf.prompt)
        self.ed_prompt.setPlaceholderText("例如：中间的手办人物")
        self.cb_backend = QComboBox()
        self.cb_backend.addItems(list(cb.BACKENDS))
        self.cb_backend.setCurrentText(self._conf.backend)
        grid.addWidget(QLabel("图片"), 0, 0)
        grid.addWidget(self.ed_image, 0, 1)
        grid.addWidget(btn_pick, 0, 2)
        grid.addWidget(QLabel("文本提示"), 1, 0)
        grid.addWidget(self.ed_prompt, 1, 1, 1, 2)
        grid.addWidget(QLabel("后端"), 2, 0)
        grid.addWidget(self.cb_backend, 2, 1)
        root.addWidget(form)

        self.lbl_conf = QLabel(self._config_text())
        self.lbl_conf.setObjectName("hint")
        self.lbl_conf.setWordWrap(True)
        root.addWidget(self.lbl_conf)

        self.preview = QLabel("识别后在这里预览框")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(260)
        self.preview.setStyleSheet(
            "background:#ffffff;border:2px dashed #dfeaf8;border-radius:16px;"
            "color:#8d99a8;")
        root.addWidget(self.preview, 1)

        self.lbl_status = QLabel("还没有识别。")
        self.lbl_status.setObjectName("hint")
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        row = QHBoxLayout()
        self.btn_run = QPushButton("开始识别")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self._run)
        self.btn_copy = QPushButton("复制最高分坐标")
        self.btn_copy.setEnabled(False)
        self.btn_copy.clicked.connect(self._copy_box)
        row.addWidget(self.btn_run)
        row.addWidget(self.btn_copy)
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        row.addWidget(btn_close)
        root.addLayout(row)

    def _config_text(self) -> str:
        conf = self._conf
        runner = " ".join(conf.runner) if conf.runner else "（未配置）"
        return (f"配置：enabled={'开' if conf.enabled else '关'} · "
                f"backend={conf.backend} · runner={runner} · "
                f"权重键={conf.weight_key} · 阈值={conf.score_threshold}")

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择手办照片", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*)")
        if path:
            self.ed_image.setText(path)
            self.preview.setText("识别后在这里预览框")

    def _run(self):
        if self._worker is not None and self._worker.isRunning():
            return
        path = self.ed_image.text().strip()
        prompt = self.ed_prompt.text().strip()
        if not path:
            QMessageBox.information(self, "文本引导框选", "先选择一张图片。")
            return
        if not prompt:
            QMessageBox.information(self, "文本引导框选", "先写文本提示。")
            return
        backend = self.cb_backend.currentText().strip()
        self.lbl_status.setText("正在识别…")
        self.btn_run.setEnabled(False)
        self._worker = _Worker(
            lambda: self._cb.detect_boxes(
                self.cfg, path, prompt, backend=backend),
            self)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_done(self, result):
        result = result if isinstance(result, dict) else {}
        if result.get("detected") is not True:
            self._boxes = []
            self.btn_copy.setEnabled(False)
            self.preview.setPixmap(QPixmap())
            self.preview.setText("未识别到框")
            reason = result.get("reason")
            extra = ""
            if reason == "not_ready":
                extra = ("\n需要在 agent.json 的 cutout.text_guide 填 "
                         "enabled=true，并配置 runner 或本地权重路径。")
            self.lbl_status.setText(
                f"未识别：{_reason_text(reason)}{extra}")
            return
        boxes = [item for item in (result.get("boxes") or [])
                 if isinstance(item, dict)]
        self._boxes = boxes
        best = self._cb.pick_box(boxes)
        if boxes:
            self.lbl_status.setText(
                f"识别到 {len(boxes)} 个框；最高分 "
                f"{best.get('score') if best else '-'}。")
        else:
            self.lbl_status.setText("后端返回成功，但没有符合条件的框。")
        self.btn_copy.setEnabled(best is not None)
        self._render_preview(best)

    def _on_failed(self, message: str):
        self.lbl_status.setText(f"识别失败：{message}")

    def _on_finished(self):
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.btn_run.setEnabled(True)

    def _render_preview(self, best):
        pix = QPixmap(self.ed_image.text().strip())
        if pix.isNull():
            self.preview.setText("图片无法预览")
            return
        original_w, original_h = pix.width(), pix.height()
        shown = pix.scaled(
            680, 420, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        canvas = QPixmap(shown.size())
        canvas.fill(QColor("#ffffff"))
        painter = QPainter(canvas)
        painter.drawPixmap(0, 0, shown)
        if original_w > 0 and original_h > 0:
            sx = shown.width() / original_w
            sy = shown.height() / original_h
            for box in self._boxes:
                is_best = best is not None and box is best
                pen = QPen(QColor("#2ecc71" if is_best else "#ff9f43"),
                           3 if is_best else 2)
                painter.setPen(pen)
                painter.drawRect(
                    int(box.get("x1", 0) * sx), int(box.get("y1", 0) * sy),
                    max(1, int((box.get("x2", 0) - box.get("x1", 0)) * sx)),
                    max(1, int((box.get("y2", 0) - box.get("y1", 0)) * sy)))
        painter.end()
        self.preview.setPixmap(canvas)

    def _copy_box(self):
        best = self._cb.pick_box(self._boxes)
        if not best:
            return
        text = (f"{best.get('x1')},{best.get('y1')},"
                f"{best.get('x2')},{best.get('y2')}")
        QApplication.clipboard().setText(text)
        self.lbl_status.setText(f"已复制最高分坐标：{text}")

    def reject(self):
        if self._worker is not None and self._worker.isRunning():
            self.lbl_status.setText("正在识别，请等当前请求结束。")
            return
        super().reject()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            self.lbl_status.setText("正在识别，请等当前请求结束。")
            event.ignore()
            return
        super().closeEvent(event)


# ---------------------------------------------------------------- AUTH-03
class ExprAliasDialog(QDialog):
    """表情别名表：只读展示 + 归一测试；不新增 STATES。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        try:
            from . import expr_alias as ea
        except ImportError:
            import expr_alias as ea
        self._ea = ea
        table = ea.dump_table()

        self.setWindowTitle("表情别名表")
        self.resize(560, 560)
        self.setMinimumSize(460, 420)
        self.setStyleSheet(_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(10)

        head = QLabel("表情别名表")
        head.setObjectName("head")
        root.addWidget(head)
        hint = QLabel("别名只把新名字映射到既有状态或 5 个覆盖层键；"
                      "不新增 STATES、不改 expr_state.py、不联网。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.tb = QTableWidget(len(table), 2)
        self.tb.setHorizontalHeaderLabels(["别名", "对应状态"])
        self.tb.horizontalHeader().setStretchLastSection(True)
        self.tb.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, (alias, target) in enumerate(sorted(table.items())):
            self.tb.setItem(row, 0, QTableWidgetItem(alias))
            self.tb.setItem(row, 1, QTableWidgetItem(target))
        root.addWidget(self.tb, 1)

        box = QGroupBox("归一测试")
        grid = QGridLayout(box)
        self.ed_alias = QLineEdit()
        self.ed_alias.setPlaceholderText("输入别名，例如 happy")
        self.ed_allowed = QLineEdit("joy,sleepy,angry,sad,shy")
        btn = QPushButton("归一")
        btn.clicked.connect(self._resolve)
        self.lbl_result = QLabel("—")
        self.lbl_result.setWordWrap(True)
        grid.addWidget(QLabel("别名"), 0, 0)
        grid.addWidget(self.ed_alias, 0, 1)
        grid.addWidget(QLabel("允许范围"), 1, 0)
        grid.addWidget(self.ed_allowed, 1, 1)
        grid.addWidget(btn, 2, 0, 1, 2)
        grid.addWidget(self.lbl_result, 3, 0, 1, 2)
        root.addWidget(box)

        row = QHBoxLayout()
        row.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_close)
        root.addLayout(row)

    def _resolve(self):
        name = self.ed_alias.text()
        allowed = tuple(part.strip()
                        for part in self.ed_allowed.text().split(",")
                        if part.strip())
        target = self._ea.normalize(name)
        if target is None:
            self.lbl_result.setText("未命中别名表。")
            return
        hit = self._ea.resolve(name, allowed)
        state = ("在允许范围内" if hit is not None
                 else "归一成功，但不在允许范围")
        self.lbl_result.setText(f"{name.strip()} → {target}（{state}）")


