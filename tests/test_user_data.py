#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用户数据目录：XDG 路径、旧版一次性迁移、不覆盖新数据。"""

from __future__ import annotations

import json

import user_data


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("DESKTOP_PET_DATA_DIR", raising=False)
    monkeypatch.delenv("DESKTOP_PET_CONFIG_DIR", raising=False)


def test_paths_follow_xdg(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    assert user_data.assets_root() == tmp_path / "data" / "desktop_pet" / "assets"
    assert user_data.config_root() == tmp_path / "cfg" / "desktop_pet"


def test_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("DESKTOP_PET_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("DESKTOP_PET_CONFIG_DIR", str(tmp_path / "c"))
    assert user_data.assets_root() == tmp_path / "d" / "assets"
    assert user_data.config_root() == tmp_path / "c"


def test_migrate_copies_legacy_once(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    legacy = tmp_path / "program"
    (legacy / "assets" / "cat").mkdir(parents=True)
    (legacy / "assets" / "cat" / "cat_01.png").write_bytes(b"png")
    (legacy / "agent.json").write_text('{"chat": {"enabled": true}}',
                                       encoding="utf-8")

    summary = user_data.ensure_migrated(legacy)
    assert summary["assets"] == 1 and summary["config"] == 1
    new_pet = user_data.assets_root() / "cat" / "cat_01.png"
    assert new_pet.read_bytes() == b"png"
    new_cfg = user_data.config_root() / "agent.json"
    assert json.loads(new_cfg.read_text(encoding="utf-8"))["chat"]["enabled"]

    # 用户在新路径改过的内容，下次启动不能被旧文件覆盖
    new_cfg.write_text('{"chat": {"enabled": false}}', encoding="utf-8")
    summary2 = user_data.ensure_migrated(legacy)
    assert summary2["assets"] == 0 and summary2["config"] == 0
    assert json.loads(new_cfg.read_text(encoding="utf-8"))["chat"]["enabled"] is False
    assert (user_data.config_root() / "data_version").read_text().strip() == "1"


def test_resolve_config_prefers_user_dir(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    legacy = tmp_path / "program"
    legacy.mkdir()
    (legacy / "ai_motion.json").write_text('{"old": true}', encoding="utf-8")
    monkeypatch.setattr(user_data, "program_root", lambda: legacy)
    assert user_data.resolve_config("ai_motion.json") == legacy / "ai_motion.json"

    new = user_data.config_root() / "ai_motion.json"
    new.parent.mkdir(parents=True)
    new.write_text('{"new": true}', encoding="utf-8")
    assert user_data.resolve_config("ai_motion.json") == new
