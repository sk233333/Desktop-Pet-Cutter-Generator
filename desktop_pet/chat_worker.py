#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 QThread 壳：只负责把 provider 的增量转成 Qt 信号。

顶层 import PyQt6，因此 **禁止** 被 tests 收集（C-A13）。
纯逻辑全部在 chat_contract / chat_provider，本文件不写状态、不碰 arbiter。
"""

from __future__ import annotations

import json
import sys
import time

from PyQt6.QtCore import QThread, pyqtSignal

try:
    from .agent_core import loop_config, parse_step_reply, run_loop
    from .chat_contract import (bubble_chars, build_system_prompt, clamp,
                                parse_json_reply, retry_attempts)
    from .chat_history_store import append_turn, pet_key
    from .chat_provider import search_enabled, stream_chat
    from .persona_card import guard_reply, persona_block
    from .usage_meter import record_usage
except ImportError:  # 直接以脚本 / 平铺 sys.path 运行时
    from agent_core import loop_config, parse_step_reply, run_loop
    from chat_contract import (bubble_chars, build_system_prompt, clamp,
                               parse_json_reply, retry_attempts)
    from chat_history_store import append_turn, pet_key
    from chat_provider import search_enabled, stream_chat
    from persona_card import guard_reply, persona_block
    from usage_meter import record_usage


class _Interrupted(Exception):
    """用户中断流式输出；只用于跳出循环，不上报 failed。"""


class SpeakWorker(QThread):
    """TTS 外部命令放后台跑；只回报成功与否，不碰状态与气泡。"""

    done = pyqtSignal(bool)

    def __init__(self, cfg: dict, text: str, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.text = text

    def run(self):
        try:
            try:
                from .voice_io import speak
            except ImportError:
                from voice_io import speak
            self.done.emit(bool(speak(self.cfg, self.text)))
        except Exception:
            self.done.emit(False)


class AsrWorker(QThread):
    """ASR 外部命令后台线程；空结果用空串回报，由调用方回「没听清」。"""

    done = pyqtSignal(str)

    def __init__(self, cfg: dict, path: str, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.path = path

    def run(self):
        try:
            try:
                from .voice_io import transcribe
            except ImportError:
                from voice_io import transcribe
            self.done.emit(transcribe(self.cfg, self.path) or "")
        except Exception:
            self.done.emit("")


def _reason(exc) -> str:
    """把异常压成一句能放到气泡里的原因；不带 key、不带整段响应。"""
    import urllib.error
    if isinstance(exc, urllib.error.HTTPError):
        detail = ""
        try:
            body = exc.read().decode("utf-8", "replace")
            data = json.loads(body)
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif isinstance(data, dict):
                detail = str(data.get("message") or "")
        except Exception:                    # noqa: BLE001 —— 只用于展示
            detail = ""
        return f"HTTP {exc.code}" + (f"：{detail[:80]}" if detail else "")
    if isinstance(exc, urllib.error.URLError):
        return f"网络错误：{exc.reason}"
    text = str(exc).strip()
    return text[:80] or exc.__class__.__name__


class ChatWorker(QThread):
    chunk = pyqtSignal(str)      # 逐字 → 气泡 UI
    done = pyqtSignal(dict)      # clamp 后的 reply
    failed = pyqtSignal(str)     # 一句话原因（HTTP 状态 / 缺 key / 网络）

    def __init__(self, cfg: dict, persona: dict, allowed: dict,
                 messages: list[dict], parent=None, *, sku: str = "",
                 stem: str = "", memories=None):
        super().__init__(parent)
        self.cfg = cfg
        self.persona = persona or {}
        self.allowed = allowed or {}
        self.messages = list(messages or [])
        self.sku = sku or ""
        self.stem = stem or ""
        self.memories = list(memories or [])

    def _collect(self, sys_msg: str, messages: list[dict], *, emit: bool,
                 emitted: list):
        """跑一次 provider；``emitted[0]`` 记录是否已吐字。"""
        buf: list[str] = []
        for token in stream_chat(self.cfg, sys_msg, messages,
                                 sku=self.sku, stem=self.stem):
            if self.isInterruptionRequested():
                raise _Interrupted
            if not token:
                continue
            emitted[0] = True
            buf.append(token)
            if emit:
                self.chunk.emit(token)
        return "".join(buf)

    def _deliver(self, sys_msg: str, messages: list[dict], reply: dict):
        """唯一落点：先记类别用量（默认关），再 clamp 后发 done。"""
        text_in = sys_msg + "".join(
            str(m.get("content") or "") for m in messages
            if isinstance(m, dict))
        for line in record_usage(self.cfg, "chat", text_in,
                                 str(reply.get("text") or "")):
            print(f"[usage] {line}", file=sys.stderr)
        self._save_turn(reply)
        self.done.emit(clamp(reply, self.allowed, bubble_chars(self.cfg)))

    def _save_turn(self, reply: dict):
        """把本轮问答写到本地聊天记录；键为空 / 写盘失败都静默跳过。"""
        user = ""
        for m in reversed(self.messages):
            if isinstance(m, dict) and m.get("role") == "user":
                content = str(m.get("content") or "").strip()
                if content and content != "继续下一步":
                    user = content
                    break
        from .chat_history_store import pet_key
        append_turn(pet_key(self.sku, self.stem), user,
                    str(reply.get("text") or ""))

    def run(self):
        sys_msg = build_system_prompt(
            self.persona, self.allowed, self.memories,
            persona_block=persona_block(self.sku, self.cfg))
        loop = loop_config(self.cfg)
        try:
            if loop["enabled"]:
                self._run_loop(sys_msg, loop)
            else:
                self._run_once(sys_msg)
        except _Interrupted:
            return

    def _run_once(self, sys_msg: str):
        attempts = retry_attempts(self.cfg)
        emitted = [False]
        # 默认 retry=0 只跑一次；已吐出片段后不再重试，避免气泡重复。
        for attempt in range(attempts):
            try:
                raw = self._collect(sys_msg, self.messages, emit=True,
                                    emitted=emitted)
                reply = parse_json_reply(raw, None)
                if reply is None and search_enabled(
                        self.cfg, sku=self.sku, stem=self.stem):
                    # 联网搜索常让服务端忽略 response_format，直接返回带引用
                    # 的普通文本；此时按正文显示，表情回中性，不算连接失败。
                    plain = raw.strip()
                    if plain:
                        reply = {"text": plain, "emotion": "normal",
                                 "action": "none"}
                if reply is None:
                    raise ValueError("回复不是合法 JSON")
                reply["text"] = guard_reply(
                    str(reply.get("text") or ""), self.sku, self.cfg)
                self._deliver(sys_msg, self.messages, reply)
                return
            except _Interrupted:
                raise
            except Exception as exc:             # noqa: BLE001 —— 失败要能看见原因
                if emitted[0] or attempt == attempts - 1:
                    self.failed.emit(_reason(exc))
                    return
                time.sleep(0.4)

    def _run_loop(self, sys_msg: str, loop: dict):
        """agent.enabled 且 max_steps>1 时走 L2 循环；默认关。"""
        prev = ""
        continued = True

        def step(index: int):
            nonlocal prev, continued
            if index > 0 and not continued:
                return None
            extra = list(self.messages)
            if index > 0:
                extra.extend([
                    {"role": "assistant", "content": prev},
                    {"role": "user", "content": "继续下一步"},
                ])
            raw = self._collect(sys_msg, extra, emit=(index == 0),
                                emitted=[False])
            reply = parse_step_reply(raw)
            if not reply:
                raise ValueError("回复不是合法 JSON")
            prev = str(reply.get("text") or "") or prev
            continued = isinstance(reply.get("change_set"), dict) \
                or bool(reply.get("report"))
            fields = ("text", "emotion", "action", "mood_hint", "remember",
                      "change_set", "report")
            return {"tool": "notify_bubble",
                    **{k: v for k, v in reply.items() if k in fields}}

        try:
            result = run_loop(step, max_steps=loop["max_steps"],
                              timeout_ms=loop["timeout_ms"])
        except _Interrupted:
            raise
        except Exception as exc:                 # noqa: BLE001 —— 失败要能看见原因
            self.failed.emit(_reason(exc))
            return
        if not result.text and not result.change_set and not result.report:
            self.failed.emit("模型没有返回正文")
            return
        self._deliver(sys_msg, self.messages, {
            "text": guard_reply(result.text, self.sku, self.cfg),
            "emotion": result.emotion,
            "action": result.action,
            "mood_hint": result.mood_hint,
            "remember": result.remember,
        })
