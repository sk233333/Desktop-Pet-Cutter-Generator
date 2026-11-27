#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云办公收件箱：默认关闭的轮询、按 action 白名单执行与回执。

配置默认全关：``enabled`` / ``consent`` 都必须是布尔 ``True``，``base_url``
必须以 ``https://`` 开头，``key_env`` 指向的环境变量非空，才认为就绪；
任何一项缺失都不会发起网络请求。所有网络出口都由调用方注入 ``opener`` /
``poster``，测试不触碰真实网络。日志只写脱敏后的固定类别文本，不含 URL、
路径或 key。本模块不加载 Qt、不写盘、不派生额外进程。
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from dataclasses import dataclass

import cloud_office

DEFAULT_POLL_MS = 30000
DEFAULT_MAX_EVENTS = 5
DEFAULT_TIMEOUT_MS = 8000
DEFAULT_MAX_TEXT = 400
_JOIN_TIMEOUT_S = 1.0
_EVENT_FIELDS = ("kind", "text", "emotion", "action_id", "ts")


@dataclass(frozen=True)
class InboxConfig:
    enabled: bool = False
    consent: bool = False
    base_url: str = ""
    key_env: str = ""
    poll_ms: int = DEFAULT_POLL_MS
    max_events: int = DEFAULT_MAX_EVENTS
    actions_allow: tuple = ()
    receipt: bool = False
    timeout_ms: int = DEFAULT_TIMEOUT_MS

    @classmethod
    def from_dict(cls, raw) -> "InboxConfig":
        if isinstance(raw, cls):
            return raw
        data = raw if isinstance(raw, dict) else {}

        def _flag(key: str) -> bool:
            return data.get(key) is True

        def _text(key: str) -> str:
            val = data.get(key)
            return val if isinstance(val, str) else ""

        def _positive_int(key: str, default: int) -> int:
            val = data.get(key)
            if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
                return default
            return val

        allow_raw = data.get("actions_allow")
        allow = tuple(item for item in allow_raw
                      if isinstance(item, str)) \
            if isinstance(allow_raw, (list, tuple)) else ()
        return cls(enabled=_flag("enabled"), consent=_flag("consent"),
                   base_url=_text("base_url"), key_env=_text("key_env"),
                   poll_ms=_positive_int("poll_ms", DEFAULT_POLL_MS),
                   max_events=_positive_int("max_events", DEFAULT_MAX_EVENTS),
                   actions_allow=allow, receipt=_flag("receipt"),
                   timeout_ms=_positive_int("timeout_ms", DEFAULT_TIMEOUT_MS))


def _as_config(cfg) -> InboxConfig:
    if isinstance(cfg, InboxConfig):
        return cfg
    return InboxConfig.from_dict(cfg)


def _env_key(conf: InboxConfig) -> str:
    if not conf.key_env:
        return ""
    return os.environ.get(conf.key_env, "") or ""


def _timeout_seconds(conf: InboxConfig) -> float:
    try:
        return max(0.1, float(conf.timeout_ms) / 1000.0)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_MS / 1000.0


def _max_events(conf: InboxConfig) -> int:
    val = conf.max_events
    if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
        return 0
    return val


def _log(logger, message: str) -> None:
    if logger is None:
        return
    try:
        logger(cloud_office.redact(message))
    except Exception:
        pass


def inbox_ready(cfg) -> bool:
    """四项全部满足才算就绪；任何一项缺失都返回 False。"""
    conf = _as_config(cfg)
    return (
        conf.enabled is True
        and conf.consent is True
        and conf.base_url.startswith("https://")
        and bool(_env_key(conf))
    )


def _clean_event(raw):
    """只保留五个字符串字段；text 先截断再过脱敏。"""
    if not isinstance(raw, dict):
        return None
    out = {}
    for key in _EVENT_FIELDS:
        val = raw.get(key)
        if not isinstance(val, str):
            continue
        if key == "text":
            val = cloud_office.redact(val[:DEFAULT_MAX_TEXT])
        out[key] = val
    return out


def fetch_events(cfg, *, opener=None, logger=None) -> dict:
    """未就绪直接返回且不联网；就绪时 GET ``/inbox`` 并裁剪事件。"""
    conf = _as_config(cfg)
    if conf.enabled is not True:
        _log(logger, "inbox disabled")
        return {"fetched": False, "reason": "disabled", "events": []}
    if not inbox_ready(conf):
        _log(logger, "inbox not_ready")
        return {"fetched": False, "reason": "not_ready", "events": []}

    url = conf.base_url.rstrip("/") + "/inbox"
    key = _env_key(conf)
    open_url = opener or urllib.request.urlopen
    req = urllib.request.Request(
        url, method="GET",
        headers={"Authorization": f"Bearer {key}",
                 "Accept": "application/json"})
    try:
        with open_url(req, timeout=_timeout_seconds(conf)) as resp:
            body = resp.read()
        text = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) \
            else body
        data = json.loads(text)
    except Exception:
        _log(logger, "inbox fetch_failed")
        return {"fetched": False, "reason": "fetch_failed", "events": []}

    if isinstance(data, dict):
        raw_events = data.get("events")
        raw_events = raw_events if isinstance(raw_events, list) else []
    elif isinstance(data, list):
        raw_events = data
    else:
        _log(logger, "inbox fetch_failed")
        return {"fetched": False, "reason": "fetch_failed", "events": []}

    cleaned = [item for item in (_clean_event(raw) for raw in raw_events)
               if item is not None]
    cleaned = cleaned[:_max_events(conf)]
    _log(logger, "inbox fetched")
    return {"fetched": True, "reason": "ok", "events": cleaned}


def dispatch_events(events, handler, *, allow=()) -> dict:
    """只执行 ``allow`` 内的 action_id；handler 异常只记入 failed。"""
    allowed = {item for item in allow if isinstance(item, str)} \
        if isinstance(allow, (list, tuple, set, frozenset)) else set()
    executed, skipped, failed = [], [], []
    for event in events if isinstance(events, (list, tuple)) else ():
        raw = event if isinstance(event, dict) else {}
        action_id = raw.get("action_id")
        action_id = action_id if isinstance(action_id, str) else ""
        if action_id not in allowed:
            skipped.append(action_id)
            continue
        try:
            handler(action_id, event)
        except Exception:
            failed.append(action_id)
        else:
            executed.append(action_id)
    return {"executed": executed, "skipped": skipped, "failed": failed}


def _receipt_payload(receipt) -> dict:
    raw = receipt if isinstance(receipt, dict) else {}
    out = {}
    for key in ("action_id", "status"):
        val = raw.get(key)
        out[key] = val if isinstance(val, str) else ""
    return out


def _receipt_poster(conf: InboxConfig):
    """默认回执投递：只在 post_receipt 判定就绪后才会被调用。"""
    url = conf.base_url.rstrip("/") + "/receipt"
    key = _env_key(conf)
    timeout = _timeout_seconds(conf)

    def post(payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()

    return post


def post_receipt(cfg, receipt, *, poster=None, logger=None) -> dict:
    """仅就绪且 ``receipt`` 开关为 True 时投递两个字段的回执。"""
    conf = _as_config(cfg)
    if conf.enabled is not True:
        _log(logger, "inbox receipt disabled")
        return {"delivered": False, "reason": "disabled"}
    if not inbox_ready(conf):
        _log(logger, "inbox receipt not_ready")
        return {"delivered": False, "reason": "not_ready"}
    if conf.receipt is not True:
        _log(logger, "inbox receipt off")
        return {"delivered": False, "reason": "receipt_off"}

    payload = _receipt_payload(receipt)
    send = poster or _receipt_poster(conf)
    try:
        send(payload)
    except Exception:
        _log(logger, "inbox receipt post_failed")
        return {"delivered": False, "reason": "post_failed"}
    _log(logger, "inbox receipt posted")
    return {"delivered": True, "reason": "ok"}


class InboxPoller:
    """后台轮询收件箱：单个 daemon 线程，异常不退出循环。"""

    def __init__(self, cfg, *, fetch=None, dispatch=None, sleep=None,
                 handler=None):
        self._cfg = _as_config(cfg)
        self._fetch = fetch or fetch_events
        self._dispatch = dispatch or dispatch_events
        self._stop = threading.Event()
        self._sleep = sleep or self._wait
        self._lock = threading.Lock()
        self._handler = handler or _noop_handler
        self._thread = None
        self._polls = 0
        self._executed = 0
        self._skipped = 0
        self._failed = 0
        self._last_reason = "idle"

    # ------------------------------------------------------------ 线程控制
    def _wait(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run,
                                            name="inbox-poller", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=_JOIN_TIMEOUT_S)

    def status(self) -> dict:
        with self._lock:
            thread = self._thread
            return {"running": bool(thread is not None and thread.is_alive()),
                    "polls": self._polls,
                    "executed": self._executed,
                    "skipped": self._skipped,
                    "failed": self._failed,
                    "last_reason": self._last_reason}

    # ------------------------------------------------------------ 轮询主循环
    def _run(self) -> None:
        seconds = self._interval()
        while not self._stop.is_set():
            try:
                self._poll_once()
            except Exception:
                self._note("error")
            try:
                self._sleep(seconds)
            except Exception:
                pass

    def _interval(self) -> float:
        try:
            return max(0.01, float(self._cfg.poll_ms) / 1000.0)
        except (TypeError, ValueError):
            return DEFAULT_POLL_MS / 1000.0

    def _note(self, reason: str) -> None:
        with self._lock:
            self._last_reason = reason

    def _poll_once(self) -> None:
        conf = self._cfg
        if not inbox_ready(conf):
            self._note("disabled" if conf.enabled is not True else "not_ready")
            return
        with self._lock:
            self._polls += 1
        try:
            result = self._fetch(conf)
        except Exception:
            self._note("fetch_failed")
            return
        if not isinstance(result, dict) or result.get("fetched") is not True:
            reason = result.get("reason") if isinstance(result, dict) else ""
            self._note(reason if isinstance(reason, str) and reason
                       else "fetch_failed")
            return

        events = result.get("events")
        events = events if isinstance(events, list) else []
        try:
            outcome = self._dispatch(events, self._handler,
                                     allow=conf.actions_allow)
        except Exception:
            self._note("dispatch_failed")
            return
        got = outcome if isinstance(outcome, dict) else {}
        with self._lock:
            self._executed += len(got.get("executed") or ())
            self._skipped += len(got.get("skipped") or ())
            self._failed += len(got.get("failed") or ())
            self._last_reason = "ok"


def _noop_handler(action_id, event) -> None:
    return None
