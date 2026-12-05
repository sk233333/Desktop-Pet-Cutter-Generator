"""v0.5.2 B5：人设 / 记忆 skill（声明式、可安装可替换）。"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_contract as cc          # noqa: E402
import memory_writer as mw          # noqa: E402
import persona_card as pc           # noqa: E402
import persona_context as pctx      # noqa: E402
import skills as sk                 # noqa: E402


@pytest.fixture
def skill_root(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKTOP_PET_CONFIG_DIR", str(tmp_path))
    return tmp_path


def _manifest(kind="persona", name="my_skill", **extra):
    raw = {"spec": sk.SPEC, "spec_version": sk.SPEC_VERSION,
           "kind": kind, "name": name, "title": "测试", "params": {}}
    raw.update(extra)
    return raw


def _write(path: Path, data) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _card(sku="demo", stem="idle") -> dict:
    return {"spec": pc.SPEC, "spec_version": "1.0", "sku": sku,
            "stem": stem, "name": "小灰",
            "answer_shape": "第一句只给结论值。", "voice_preset": "sharp"}


# ---------- schema ----------

def test_builtin_catalog_and_validation():
    names = {(item["kind"], item["name"]) for item in sk.list_skills()}
    assert {("persona", "persona_form"), ("memory", "memory_default")} <= names
    assert sk.normalize_skill(_manifest())["name"] == "my_skill"
    assert sk.normalize_skill(_manifest(field="x")) is None
    assert sk.normalize_skill(_manifest(kind="other")) is None
    assert sk.normalize_skill(_manifest(name="Bad Name")) is None
    assert sk.normalize_skill(_manifest(params={"nope": 1})) is None
    assert sk.normalize_skill(
        _manifest(kind="persona", params={"suppress_lore": "yes"})) is None
    assert sk.normalize_skill(
        _manifest(kind="memory", params={"distill_every": 0})) is None
    assert sk.normalize_skill(
        _manifest(kind="memory", params={"distill_every": True})) is None
    assert sk.normalize_skill(_manifest(prompt="x" * 301)) is None


def test_install_uninstall_and_0600(skill_root):
    source = _write(skill_root / "in.json",
                    _manifest(name="persona_form", prompt="覆盖版"))
    ok, info = sk.install_skill(source)
    assert ok and info == "persona_form"
    path = sk.skill_path("persona", "persona_form")
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = sk.load_skill("persona", "persona_form")
    assert loaded["prompt"] == "覆盖版"
    assert any(item["name"] == "persona_form" and not item["builtin"]
               for item in sk.list_skills("persona"))
    assert sk.uninstall_skill("persona", "persona_form") is True
    assert not path.exists()
    assert sk.load_skill("persona", "persona_form")["prompt"] != "覆盖版"


def test_install_rejects_bad_file_without_partial_write(skill_root):
    source = _write(skill_root / "bad.json", {"spec": "x"})
    ok, info = sk.install_skill(source)
    assert not ok and "不合规" in info
    assert not list((skill_root / "skills").rglob("*.json"))


# ---------- selection ----------

def test_selection_and_defaults(skill_root):
    assert sk.selected_skill({}, "persona") is None
    assert sk.persona_overlay({}) == ""
    assert sk.suppress_lore({}) is False
    cfg = {"skills": {"persona": "persona_form",
                      "memory": "memory_every_turn"}}
    assert sk.suppress_lore(cfg) is True
    assert "只表现性格" in sk.persona_overlay(cfg)
    assert sk.memory_distill_every(cfg, 5) == 1
    assert sk.memory_recall_enabled(cfg) is True
    assert sk.selected_skill({"skills": {"persona": "missing"}},
                             "persona") is None
    assert sk.memory_distill_every(
        {"skills": {"memory": "missing"}}, 5) == 5


def test_installed_memory_skill_can_disable_recall(skill_root):
    source = _write(skill_root / "m.json",
                    _manifest(kind="memory", name="quiet",
                              params={"recall": False}))
    assert sk.install_skill(source)[0]
    cfg = {"skills": {"memory": "quiet"}}
    assert sk.memory_recall_enabled(cfg) is False
    assert mw.recall_skill_enabled(cfg) is False


# ---------- wiring ----------

def test_persona_block_appends_skill_overlay(tmp_path, skill_root):
    card = _write(tmp_path / "demo__idle.json", _card())
    base_cfg = {"persona": {"enabled": True}, "persona_v5": {"enabled": False}}
    base = pc.persona_block("demo", base_cfg, path=str(card), stem="idle")
    cfg = dict(base_cfg, skills={"persona": "persona_form"})
    with_skill = pc.persona_block("demo", cfg, path=str(card), stem="idle")
    assert "只表现性格" not in base
    assert "只表现性格" in with_skill


def test_persona_skill_suppresses_lore(tmp_path, skill_root):
    lore = {"entries": [{"id": "rain", "trigger": ["下雨"],
                         "min_hearts": 2, "min_familiarity": 0,
                         "fact": "不喜欢被雨淋", "sayable": "下雨别站外面",
                         "unsayable": "身世", "source": "user_explicit"}]}
    lore_root = tmp_path / "lore"
    lore_root.mkdir()
    _write(lore_root / "demo__idle.json", lore)
    cfg = {"persona_v5": {"enabled": True}}
    assert pctx.lore_section(cfg, "demo", "idle", "下雨",
                             root=lore_root) != ""
    cfg["skills"] = {"persona": "persona_form"}
    assert pctx.lore_section(cfg, "demo", "idle", "下雨",
                             root=lore_root) == ""


def test_memory_skill_overrides_distill_every(skill_root):
    assert mw.distill_every({}) == 5
    assert mw.distill_every({"skills": {"memory": "memory_every_turn"}}) == 1
    assert mw.distill_every(
        {"memory_autowrite": {"distill_every": 7},
         "skills": {"memory": "memory_default"}}) == 7


def test_agent_config_whitelist_keeps_skills(tmp_path):
    path = _write(tmp_path / "agent.json", {
        "skills": {"persona": "persona_form", "memory": "memory_default"}})
    cfg = cc.load_agent_config(path)
    assert cfg["skills"]["persona"] == "persona_form"

    # 缺省 / 没写 skills 时默认选中内置 skill
    default = cc.load_agent_config(tmp_path / "missing.json")
    assert default["skills"] == {"persona": "persona_form",
                                 "memory": "memory_default"}
    assert sk.selected_name(default, "persona") == "persona_form"
    assert sk.selected_name(default, "memory") == "memory_default"
    assert sk.selected_skill(default, "persona")["name"] == "persona_form"
    assert sk.suppress_lore(default) is True

    # 显式空串 = 用户主动关闭，不再回填默认
    off = _write(tmp_path / "off.json",
                 {"skills": {"persona": "", "memory": ""}})
    assert cc.load_agent_config(off)["skills"] == {"persona": "",
                                                   "memory": ""}
    assert sk.selected_name(cc.load_agent_config(off), "persona") == ""


# ---------- 安全与 UI ----------

def test_skill_module_never_executes_code():
    src = (ROOT / "desktop_pet" / "skills.py").read_text(encoding="utf-8")
    for banned in ("exec(", "eval(", "importlib", "subprocess",
                   "__import__"):
        assert banned not in src


def test_ai_panel_has_skill_entry_and_dialog():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "人设 / 记忆 skill…" in src
    assert "def _open_skills" in src
    assert "class SkillsDialog" in src
    assert 'cfg["skills"]' in src


def test_no_new_dependency_in_skill_module():
    src = (ROOT / "desktop_pet" / "skills.py").read_text(encoding="utf-8")
    for banned in ("import requests", "import numpy", "PyQt6"):
        assert banned not in src