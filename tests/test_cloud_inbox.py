"""AUTH-01：云办公收件箱轮询 / 白名单执行 / 回执。

全部离线：opener / poster / fetch / dispatch 都由测试注入，不发起真实连接。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import cloud_inbox as ci                                  # noqa: E402

KEY_ENV = "DESKTOP_PET_INBOX_KEY"


class _FakeResponse:
    """伪回应对象：支持 context manager 与 ``read()``。"""

    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _ready_cfg(**overrides):
    base = {"enabled": True, "consent": True,
            "base_url": "https://inbox.example/api/",
            "key_env": KEY_ENV, "poll_ms": 10, "max_events": 2,
            "actions_allow": ["open_mail"], "receipt": True}
    base.update(overrides)
    return base


def _opener_returning(payload, calls=None):
    def opener(req, timeout=None):
        if calls is not None:
            calls.append((req, timeout))
        return _FakeResponse(json.dumps(payload).encode("utf-8"))
    return opener


# ---------------------------------------------------------------- 默认关闭
def test_ainbox_default_config_is_disabled_and_never_fetches(monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    conf = ci.InboxConfig.from_dict({})
    assert conf.enabled is False
    assert conf.consent is False
    assert conf.base_url == ""
    assert conf.key_env == ""
    assert conf.poll_ms == 30000
    assert conf.max_events == 5
    assert conf.actions_allow == ()
    assert conf.receipt is False
    assert conf.timeout_ms == 8000
    assert ci.inbox_ready(conf) is False

    def opener(req, timeout=None):
        raise AssertionError("must not fetch")

    logs = []
    got = ci.fetch_events(conf, opener=opener, logger=logs.append)
    assert got == {"fetched": False, "reason": "disabled", "events": []}
    assert logs == ["inbox disabled"]


def test_ainbox_from_dict_is_tolerant():
    conf = ci.InboxConfig.from_dict({
        "enabled": 1, "consent": "yes", "base_url": 7, "key_env": None,
        "poll_ms": -5, "max_events": "x", "timeout_ms": 0, "receipt": 1,
        "actions_allow": ["open", 7, None]})
    assert conf.enabled is False
    assert conf.consent is False
    assert conf.base_url == ""
    assert conf.key_env == ""
    assert conf.poll_ms == 30000
    assert conf.max_events == 5
    assert conf.timeout_ms == 8000
    assert conf.receipt is False
    assert conf.actions_allow == ("open",)
    assert ci.InboxConfig.from_dict("nope").base_url == ""
    assert ci.InboxConfig.from_dict(None).poll_ms == 30000


# ---------------------------------------------------------------- 就绪条件
def test_ainbox_requires_consent_https_and_key(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    calls = []
    opener = _opener_returning({"events": []}, calls)
    for overrides in ({"consent": False},
                      {"base_url": "http://inbox.example"},
                      {"key_env": "DESKTOP_PET_MISSING_KEY"}):
        conf = ci.InboxConfig.from_dict(_ready_cfg(**overrides))
        assert ci.inbox_ready(conf) is False
        got = ci.fetch_events(conf, opener=opener)
        assert got == {"fetched": False, "reason": "not_ready", "events": []}
    assert calls == []


# ---------------------------------------------------------------- 拉取
def test_ainbox_fetch_trims_fields_truncates_and_redacts(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    long_text = "https://secret.example/x " + "a" * 600
    payload = {"events": [
        "not-a-dict",
        {"kind": "mail", "text": long_text, "emotion": "smile",
         "action_id": "open_mail", "ts": "1750000000", "extra": "drop"},
        {"kind": "chat", "text": "hi", "action_id": "reply",
         "ts": 1750000000},
        {"kind": "third", "text": "ignored", "action_id": "third"},
    ]}
    calls = []
    got = ci.fetch_events(ci.InboxConfig.from_dict(_ready_cfg()),
                          opener=_opener_returning(payload, calls))
    assert got["fetched"] is True
    assert got["reason"] == "ok"
    assert len(got["events"]) == 2

    first = got["events"][0]
    assert set(first) == {"kind", "text", "emotion", "action_id", "ts"}
    assert first["text"].startswith("[redacted]")
    assert "https://" not in first["text"]
    assert len(first["text"]) <= 400
    assert got["events"][1] == {"kind": "chat", "text": "hi",
                                "action_id": "reply"}

    req, timeout = calls[0]
    assert req.get_full_url() == "https://inbox.example/api/inbox"
    assert req.get_header("Authorization") == "Bearer test-key"
    assert timeout == 8.0


def test_ainbox_fetch_accepts_top_level_list(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    got = ci.fetch_events(
        ci.InboxConfig.from_dict(_ready_cfg(max_events=1)),
        opener=_opener_returning([{"action_id": "a", "text": "x"},
                                  {"action_id": "b"}]))
    assert got["fetched"] is True
    assert got["events"] == [{"action_id": "a", "text": "x"}]


def test_ainbox_fetch_failure_is_reported(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    conf = ci.InboxConfig.from_dict(_ready_cfg())

    def boom(req, timeout=None):
        raise OSError("offline")

    assert ci.fetch_events(conf, opener=boom) == {
        "fetched": False, "reason": "fetch_failed", "events": []}
    bad_json = _opener_returning(None)
    got = ci.fetch_events(conf, opener=bad_json)
    assert got["fetched"] is False
    assert got["reason"] == "fetch_failed"


# ---------------------------------------------------------------- 执行
def test_ainbox_dispatch_respects_allowlist_and_contains_errors():
    seen = []

    def handler(action_id, event):
        seen.append(action_id)
        if action_id == "boom":
            raise RuntimeError("handler failed")

    events = [{"action_id": "open_mail"}, {"action_id": "delete_all"},
              {"action_id": "boom"}, {"text": "no id"}]
    got = ci.dispatch_events(events, handler, allow=("open_mail", "boom"))
    assert got["executed"] == ["open_mail"]
    assert got["skipped"] == ["delete_all", ""]
    assert got["failed"] == ["boom"]
    assert seen == ["open_mail", "boom"]

    empty = ci.dispatch_events(events, handler)
    assert empty["executed"] == []
    assert empty["skipped"] == ["open_mail", "delete_all", "boom", ""]
    assert empty["failed"] == []


# ---------------------------------------------------------------- 回执
def test_ainbox_receipt_is_opt_in_and_minimal(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    posted = []

    off = ci.InboxConfig.from_dict(_ready_cfg(receipt=False))
    got = ci.post_receipt(off, {"action_id": "open_mail", "status": "ok"},
                          poster=posted.append)
    assert got["delivered"] is False
    assert posted == []

    on = ci.InboxConfig.from_dict(_ready_cfg())
    got = ci.post_receipt(on, {"action_id": "open_mail", "status": "ok",
                               "detail": "drop", "count": 3},
                          poster=posted.append)
    assert got == {"delivered": True, "reason": "ok"}
    assert posted == [{"action_id": "open_mail", "status": "ok"}]


def test_ainbox_receipt_post_failure_is_reported(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    conf = ci.InboxConfig.from_dict(_ready_cfg())

    def boom(payload):
        raise RuntimeError("post failed")

    got = ci.post_receipt(conf, {"action_id": "a", "status": "ok"},
                          poster=boom)
    assert got == {"delivered": False, "reason": "post_failed"}


# ---------------------------------------------------------------- 轮询器
def test_ainbox_poller_runs_dispatches_and_stops(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "test-key")
    cfg = ci.InboxConfig.from_dict(_ready_cfg(poll_ms=10))
    sleeps = []

    def fake_fetch(conf):
        return {"fetched": True, "reason": "ok",
                "events": [{"action_id": "open_mail"},
                           {"action_id": "nope"}]}

    def fake_dispatch(events, handler, *, allow=()):
        return ci.dispatch_events(events, handler, allow=allow)

    def fake_sleep(seconds):
        sleeps.append(seconds)
        time.sleep(0.005)

    poller = ci.InboxPoller(cfg, fetch=fake_fetch,
                            dispatch=fake_dispatch, sleep=fake_sleep)
    poller.start()
    first = poller._thread
    poller.start()
    assert poller._thread is first

    deadline = time.time() + 0.5
    while time.time() < deadline and poller.status()["executed"] < 2:
        time.sleep(0.005)
    poller.stop()

    assert first.is_alive() is False
    status = poller.status()
    assert status["running"] is False
    assert status["failed"] == 0
    assert status["executed"] >= 2
    assert status["executed"] == status["skipped"]
    assert status["polls"] >= status["executed"]
    assert status["last_reason"] == "ok"
    assert sleeps and sleeps[0] == 0.01


def test_ainbox_poller_injected_handler_receives_only_allowed(monkeypatch):
    """界面用 handler 接入：白名单外的事件不会到 handler。"""
    monkeypatch.setenv(KEY_ENV, "test-key")
    cfg = ci.InboxConfig.from_dict(_ready_cfg(poll_ms=10))
    seen = []

    def fake_fetch(conf):
        return {"fetched": True, "reason": "ok",
                "events": [{"action_id": "open_mail"},
                           {"action_id": "nope"}]}

    def handler(action_id, event):
        seen.append((action_id, event.get("action_id")))

    poller = ci.InboxPoller(cfg, fetch=fake_fetch,
                            sleep=lambda seconds: time.sleep(0.005),
                            handler=handler)
    poller.start()
    deadline = time.time() + 0.5
    while time.time() < deadline and poller.status()["executed"] < 1:
        time.sleep(0.005)
    poller.stop()

    assert seen
    assert seen[0] == ("open_mail", "open_mail")
    assert all(action_id == "open_mail" for action_id, _ in seen)


def test_ainbox_poller_disabled_never_fetches(monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    cfg = ci.InboxConfig.from_dict(_ready_cfg(consent=False))
    calls = []

    def fake_fetch(conf):
        calls.append(conf)
        return {"fetched": True, "reason": "ok", "events": []}

    poller = ci.InboxPoller(cfg, fetch=fake_fetch,
                            sleep=lambda seconds: time.sleep(0.005))
    poller.start()
    time.sleep(0.05)
    poller.stop()

    assert calls == []
    status = poller.status()
    assert status["running"] is False
    assert status["polls"] == 0
    assert status["last_reason"] == "not_ready"


# ---------------------------------------------------------------- 源码守卫
def test_ainbox_source_has_no_shell_or_server_tokens():
    src = (ROOT / "desktop_pet" / "cloud_inbox.py").read_text(encoding="utf-8")
    for token in ("shell=True", "http.server", "socket", "listen", "bind"):
        assert token not in src
