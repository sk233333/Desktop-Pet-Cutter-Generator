#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""串行播放门禁：播放完成 → gap → 才放行下一席思考请求。

``speaking_slot`` 只活在 orchestrator 进程内存里，不落盘、不进 ``arbiter``、
不进 ``STATES``。表现层只读 ``mouth_level()`` / ``audio_active()``，不反向
写状态。超时看门狗保证音频设备卡住时不死锁；取消要同时断当前音频并且
不发起下一个请求。本模块零 Qt、零第三方依赖。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

DEFAULT_GAP_MS = 200
DEFAULT_TIMEOUT_MS = 15000

STATE_IDLE = "idle"
STATE_PLAYING = "playing"
STATE_COMPLETED = "completed"
STATE_TIMEOUT = "timeout"
STATE_CANCELLED = "cancelled"


@dataclass
class SpeakingSlot:
    """当前发言席；只在内存里，用于显示与超时判断。"""

    sku: str
    token: int
    started_at: float
    deadline: float
    duration: float
    mark_total: int = 0
    mark_index: int = 0


class PlaybackGate:
    """一个进程内门禁实例；每次「开始播放」发一个单调递增 token。"""

    def __init__(self, gap_ms: int = DEFAULT_GAP_MS,
                 timeout_ms: int = DEFAULT_TIMEOUT_MS, *,
                 clock=time.monotonic, sleep=time.sleep):
        self.gap_ms = max(0, min(2000, int(gap_ms)))
        self.timeout_ms = max(1000, min(120000, int(timeout_ms)))
        self._clock = clock
        self._sleep = sleep
        self._cond = threading.Condition()
        self._state = STATE_IDLE
        self._token = 0
        self._slot: SpeakingSlot | None = None
        self._stop_callback = None

    # ---------- 查询 ----------
    @property
    def state(self) -> str:
        with self._cond:
            self._expire_locked()
            return self._state

    @property
    def slot(self) -> SpeakingSlot | None:
        with self._cond:
            self._expire_locked()
            return self._slot

    def audio_active(self) -> bool:
        """正在播放且未超时；播放完成后立刻为 False（gap 不驱动嘴型）。"""
        with self._cond:
            self._expire_locked()
            return self._state == STATE_PLAYING

    def progress(self) -> float:
        """0–1 的播放进度：有 mark 时按 mark 计数，否则按时长估算。"""
        with self._cond:
            self._expire_locked()
            slot = self._slot
            if slot is None:
                return 0.0
            if slot.mark_total > 0:
                return max(0.0, min(1.0, slot.mark_index / slot.mark_total))
            if slot.duration > 0:
                elapsed = self._clock() - slot.started_at
                return max(0.0, min(1.0, elapsed / slot.duration))
            return 0.0

    def mouth_level(self, levels) -> str | None:
        """按进度取一个嘴型档位；不在播放中返回 None（交给文本回退）。"""
        ordered = [str(x) for x in (levels or []) if str(x)]
        if not ordered or not self.audio_active():
            return None
        index = min(len(ordered) - 1, int(self.progress() * len(ordered)))
        return ordered[index]

    # ---------- 生命周期 ----------
    def begin(self, sku: str = "", duration: float | None = None,
              mark_total: int = 0) -> int:
        """开始一席播放；若上一段还在跑，先按取消处理，避免双轨。"""
        stopped = False
        with self._cond:
            if self._state == STATE_PLAYING:
                self._state = STATE_CANCELLED
                stopped = True
            self._token += 1
            now = self._clock()
            duration = float(duration or 0.0)
            self._slot = SpeakingSlot(
                sku=str(sku or ""), token=self._token, started_at=now,
                deadline=now + self.timeout_ms / 1000.0,
                duration=max(0.0, duration),
                mark_total=max(0, int(mark_total or 0)))
            self._state = STATE_PLAYING
            self._cond.notify_all()
            callback = self._stop_callback
        if stopped and callback is not None:
            self._safe_stop(callback)
        return self._token

    def on_mark(self, name: str = "") -> bool:
        """播放器回报一个 ``<mark>``；过期 token 或非播放态直接忽略。"""
        del name
        with self._cond:
            if self._state != STATE_PLAYING or self._slot is None:
                return False
            if self._slot.mark_total:
                self._slot.mark_index = min(
                    self._slot.mark_total, self._slot.mark_index + 1)
            else:
                self._slot.mark_index += 1
            self._cond.notify_all()
            return True

    def complete(self, token: int | None = None) -> bool:
        """播放完成；只接受当前 token，迟到/重复完成不会放行错的一席。"""
        with self._cond:
            if self._state != STATE_PLAYING:
                return False
            if token is not None and token != self._token:
                return False
            self._state = STATE_COMPLETED
            self._cond.notify_all()
            return True

    def cancel(self) -> bool:
        """取消：断当前音频、通知等待方；调用方据此不发起下一个请求。"""
        callback = None
        with self._cond:
            if self._state != STATE_PLAYING:
                return False
            self._state = STATE_CANCELLED
            callback = self._stop_callback
            self._cond.notify_all()
        if callback is not None:
            self._safe_stop(callback)
        return True

    def wait(self, timeout: float | None = None) -> str:
        """阻塞到完成 / 超时 / 取消；完成时再等 gap。

        返回 ``completed`` / ``timeout`` / ``cancelled``。超时不会抛异常，
        调用方据返回值决定「放行并标记未完成」还是「交人」。
        """
        with self._cond:
            self._expire_locked()
            if self._state == STATE_IDLE:
                return STATE_IDLE
            slot = self._slot
            limit = slot.deadline if slot is not None else self._clock()
            if timeout is not None:
                limit = min(limit, self._clock() + max(0.0, float(timeout)))
            while self._state == STATE_PLAYING:
                remaining = limit - self._clock()
                if remaining <= 0:
                    self._state = STATE_TIMEOUT
                    break
                self._cond.wait(min(0.05, remaining))
            state = self._state
        if state == STATE_COMPLETED:
            if self.gap_ms:
                self._sleep(self.gap_ms / 1000.0)
            return STATE_COMPLETED
        if state == STATE_CANCELLED:
            return STATE_CANCELLED
        return STATE_TIMEOUT if state != STATE_IDLE else STATE_IDLE

    def set_stop_callback(self, callback) -> None:
        """注册「断当前音频」的回调；由 player 提供，门禁不直接碰设备。"""
        with self._cond:
            self._stop_callback = callback if callable(callback) else None

    def reset(self) -> None:
        with self._cond:
            self._state = STATE_IDLE
            self._slot = None
            self._cond.notify_all()

    # ---------- 内部 ----------
    def _expire_locked(self) -> None:
        if (self._state == STATE_PLAYING and self._slot is not None
                and self._clock() > self._slot.deadline):
            self._state = STATE_TIMEOUT
            self._cond.notify_all()

    @staticmethod
    def _safe_stop(callback) -> None:
        try:
            callback()
        except Exception:              # noqa: BLE001 —— 停音频失败不能掀翻会话
            pass


# ---------- 进程内当前门禁（表现层只读） ----------
_ACTIVE: PlaybackGate | None = None
_ACTIVE_LOCK = threading.Lock()


def set_active(gate: PlaybackGate | None) -> None:
    global _ACTIVE
    with _ACTIVE_LOCK:
        _ACTIVE = gate


def active_gate() -> PlaybackGate | None:
    with _ACTIVE_LOCK:
        return _ACTIVE


def clear_active(gate: PlaybackGate | None = None) -> None:
    """只清除自己注册的那个门禁，避免误清别人的会话。"""
    global _ACTIVE
    with _ACTIVE_LOCK:
        if gate is None or _ACTIVE is gate:
            _ACTIVE = None


class FakePlayer:
    """测试 / 无音频设备时用：记录播放，按需立即完成。"""

    def __init__(self, gate: PlaybackGate, auto_complete: bool = True,
                 duration: float = 1.0):
        self.gate = gate
        self.auto_complete = auto_complete
        self.duration = duration
        self.played: list[dict] = []
        self.stopped = 0
        gate.set_stop_callback(self.stop)

    def play(self, text: str, sku: str = "", *, token: int | None = None,
             on_mark=None, on_done=None, on_error=None) -> int:
        """兼容两种用法：直接播放（自动 begin）或由门禁先 begin 再传 token。"""
        if token is None:
            token = self.gate.begin(sku, duration=self.duration)
        self.played.append({"sku": sku, "text": text, "token": token})
        if callable(on_mark):
            on_mark()
        if self.auto_complete:
            if callable(on_done):
                on_done()
            else:
                self.gate.complete(token)
        return token

    def stop(self) -> None:
        self.stopped += 1
