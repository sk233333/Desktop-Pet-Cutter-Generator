"""v0.5.1（TIER1-01）：钥匙串写入 / 删除 / 从 0600 文件迁移。

Qt-free；keyring 用假模块注入，不碰真实系统钥匙串、不写用户目录。
"""

from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import secrets_store as ss                                   # noqa: E402


class _DeleteError(Exception):
    pass


class _FakeKeyring(types.ModuleType):
    def __init__(self):
        super().__init__("keyring")
        self.store = {}
        self.calls = []

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        self.calls.append(("set", service, name))
        self.store[(service, name)] = value

    def delete_password(self, service, name):
        self.calls.append(("del", service, name))
        if (service, name) not in self.store:
            raise _DeleteError("not found")
        del self.store[(service, name)]


@pytest.fixture
def fake_ring(monkeypatch):
    mod = _FakeKeyring()
    monkeypatch.setitem(sys.modules, "keyring", mod)
    monkeypatch.setattr(ss, "keyring_available", lambda: True)
    return mod


def _cfg(**chat):
    base = {"key_env": "V051_KEY"}
    base.update(chat)
    return {"chat": base}


# ---------------------------------------------------------------- 写入
def test_save_writes_keyring_and_hides_secret(fake_ring):
    res = ss.save_keyring_key(_cfg(keyring=True), "  sk-v051-secret  ")
    assert res["ok"] is True and res["reason"] == "ok"
    assert fake_ring.store == {("desktop_pet", "V051_KEY"): "sk-v051-secret"}
    assert "sk-v051-secret" not in json.dumps(res, ensure_ascii=False)


def test_save_requires_switch_dependency_and_key(fake_ring, monkeypatch):
    assert ss.save_keyring_key(_cfg(keyring=False), "x")["reason"] == "disabled"
    assert ss.save_keyring_key(_cfg(keyring=True), "   ")["reason"] == "empty"
    assert fake_ring.calls == []
    monkeypatch.setattr(ss, "keyring_available", lambda: False)
    assert ss.save_keyring_key(_cfg(keyring=True), "x")["reason"] == "unavailable"


def test_save_backend_error_does_not_leak_secret(fake_ring):
    def boom(service, name, value):
        raise RuntimeError("backend down")

    fake_ring.set_password = boom
    res = ss.save_keyring_key(_cfg(keyring=True), "sk-hidden")
    assert res["ok"] is False and res["reason"] == "error"
    assert "backend down" in res["detail"]
    assert "sk-hidden" not in json.dumps(res, ensure_ascii=False)


# ---------------------------------------------------------------- 删除
def test_delete_keyring_key_success(fake_ring):
    cfg = _cfg(keyring=True)
    ss.save_keyring_key(cfg, "sk-delete-me")
    res = ss.delete_keyring_key(cfg)
    assert res == {"ok": True, "reason": "ok", "detail": ""}
    assert fake_ring.store == {}


def test_delete_missing_is_ok_and_error_is_reported(fake_ring):
    cfg = _cfg(keyring=True)
    assert ss.delete_keyring_key(cfg)["reason"] == "missing"
    fake_ring.store[("desktop_pet", "V051_KEY")] = "sk-keep"

    def locked(service, name):
        raise RuntimeError("keyring locked")

    fake_ring.delete_password = locked
    res = ss.delete_keyring_key(cfg)
    assert res["ok"] is False and res["reason"] == "error"
    assert "sk-keep" not in json.dumps(res, ensure_ascii=False)


# ---------------------------------------------------------------- 迁移
def test_migrate_file_requires_0600_and_keeps_source(tmp_path, fake_ring):
    key = tmp_path / "key.txt"
    key.write_text("sk-file", encoding="utf-8")
    os.chmod(key, 0o644)
    cfg = _cfg(keyring=True, key_file=str(key))
    assert ss.migrate_file_key(cfg)["reason"] == "insecure"
    assert fake_ring.calls == []

    os.chmod(key, 0o600)
    res = ss.migrate_file_key(cfg)
    assert res["ok"] is True and res["removed"] is False
    assert fake_ring.store[("desktop_pet", "V051_KEY")] == "sk-file"
    assert key.exists()                       # 默认保留源文件，便于回退

    res = ss.migrate_file_key(cfg, delete_source=True)
    assert res["ok"] is True and res["removed"] is True
    assert not key.exists()


def test_migrate_reports_switch_and_missing_file(tmp_path):
    assert ss.migrate_file_key(_cfg(keyring=False))["reason"] == "disabled"
    assert ss.migrate_file_key(_cfg(keyring=True))["reason"] == "no_file"
    empty = tmp_path / "empty.txt"
    empty.write_text("  ", encoding="utf-8")
    os.chmod(empty, 0o600)
    assert ss.migrate_file_key(
        _cfg(keyring=True, key_file=str(empty)))["reason"] == "empty"


# ---------------------------------------------------------------- 状态与接线
def test_keyring_status_never_returns_secret(fake_ring):
    cfg = _cfg(keyring=True)
    assert ss.keyring_status(cfg)["has_key"] is False
    ss.save_keyring_key(cfg, "sk-status")
    st = ss.keyring_status(cfg)
    assert st["enabled"] is True and st["available"] is True
    assert st["has_key"] is True
    assert "sk-status" not in json.dumps(st, ensure_ascii=False)


def test_pet_key_file_wins_over_shared_keyring_slot(tmp_path, fake_ring,
                                                    monkeypatch):
    """桌宠专属 key_file 不能被全局钥匙串槽位盖掉（否则绑定后一直 401）。"""
    import chat_provider as cp

    fake_ring.store[("desktop_pet", "V051_KEY")] = "sk-global"
    key = tmp_path / "pet.key"
    key.write_text("sk-pet", encoding="utf-8")
    os.chmod(key, 0o600)
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")

    def fake(req, timeout):
        seen["auth"] = req.get_header("Authorization")
        return _Resp()

    monkeypatch.setattr(cp.urllib.request, "urlopen", fake)
    cfg = {
        "chat": {"enabled": True, "base_url": "https://global.invalid/v1",
                 "model": "m0", "key_env": "V051_KEY", "keyring": True,
                 "timeout_ms": 1000},
        "provider": "p0",
        "profiles": {"p0": {"surface": "openai_chat", "stream": "none",
                            "auth": "bearer"}},
        "skus": {"custom": {"pets": {"stem1": {"chat": {
            "base_url": "https://pet.invalid/v1", "model": "m1",
            "key_env": "V051_KEY", "key_file": str(key)}}}}},
    }
    out = "".join(cp.stream_chat(
        cfg, "s", [{"role": "user", "content": "hi"}],
        sku="custom", stem="stem1"))
    assert out == "ok"
    assert seen["auth"] == "Bearer sk-pet"


def test_ui_wires_keyring_write_delete_migrate():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "同时写入系统钥匙串" in src
    assert "save_keyring_key" in src
    assert "migrate_file_key" in src
    assert "delete_keyring_key" in src