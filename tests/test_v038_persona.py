"""v0.3.8：桌宠空间「人设」——名字 + 按 SKU 保存的人设。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys

if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

from chat_contract import (load_agent_config, resolve_persona,  # noqa: E402
                          write_pet_persona, write_sku_persona)


def _src(name: str) -> str:
    return (ROOT / "desktop_pet" / name).read_text(encoding="utf-8")


def test_write_sku_persona_keeps_other_fields(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"skus": {
        "cat": {"persona": "旧人设", "style": "短", "mood_default": "calm"},
        "dog": {"persona": "狗"},
    }}), encoding="utf-8")

    write_sku_persona("cat", " 小灰 ", " 话少、爱盯着人看 ", p)

    cfg = load_agent_config(p)
    cat = cfg["skus"]["cat"]
    assert cat["name"] == "小灰"
    assert cat["persona"] == "话少、爱盯着人看"
    assert cat["style"] == "短"                 # 未知 / 其它字段原样保留
    assert cfg["skus"]["dog"] == {"persona": "狗"}   # 其它 SKU 不受影响


def test_write_sku_persona_clears_empty_fields(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"skus": {
        "cat": {"name": "小灰", "persona": "旧", "style": "短"},
        "bird": {"name": "小鸟", "persona": "叽叽"}}}),
        encoding="utf-8")

    cfg = write_sku_persona("cat", "", "", p)
    assert cfg["skus"]["cat"] == {"style": "短"}

    cfg = write_sku_persona("bird", "", "", p)
    assert "bird" not in cfg["skus"]            # 全空条目直接移除


def test_pet_persona_is_isolated_per_stem(tmp_path):
    """同一个 SKU 下的两只桌宠各存各的人设，互不覆盖。"""
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"skus": {"cat": {"persona": "SKU 旧人设"}}}),
                 encoding="utf-8")

    write_pet_persona("cat", "a", "甲", "话少", p)
    write_pet_persona("cat", "b", "乙", "爱撒娇", p)

    cfg = load_agent_config(p)
    assert resolve_persona(cfg, "cat", "a")["persona"] == "话少"
    assert resolve_persona(cfg, "cat", "a")["name"] == "甲"
    assert resolve_persona(cfg, "cat", "b")["persona"] == "爱撒娇"
    assert cfg["skus"]["cat"]["persona"] == "SKU 旧人设"   # SKU 级默认没被改

    # 没写过的桌宠仍回落到 SKU 级旧人设
    assert resolve_persona(cfg, "cat", "c")["persona"] == "SKU 旧人设"


def test_write_pet_persona_clears_only_that_pet(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"skus": {"cat": {"pets": {
        "a": {"name": "甲", "persona": "话少"},
        "b": {"name": "乙", "persona": "爱撒娇"}}}}}), encoding="utf-8")

    cfg = write_pet_persona("cat", "a", "", "", p)

    assert "a" not in cfg["skus"]["cat"]["pets"]
    assert cfg["skus"]["cat"]["pets"]["b"]["persona"] == "爱撒娇"


def test_pet_space_uses_persona_button_and_dialog():
    src = _src("ui_app.py")
    assert "class PersonaDialog(QDialog)" in src
    assert 'QPushButton("人设")' in src
    assert "def _persona_one(self" in src
    assert "write_pet_persona(sku, stem, new or stem, persona," in src
    assert "story=story" in src
    assert 'QPushButton("改名")' not in src


def test_apply_chat_profile_keeps_skus_and_persona(tmp_path):
    """换模型只动 chat / provider，不动 SKU 人设。"""
    from chat_contract import apply_chat_profile

    p = tmp_path / "agent.json"
    p.write_text(json.dumps({
        "chat": {"base_url": "https://old/v1", "model": "old-model"},
        "profiles": {"a": {"base_url": "https://a/v1"}},
        "skus": {"cat": {"name": "小灰", "persona": "话少", "style": "短"}},
    }), encoding="utf-8")

    cfg = apply_chat_profile({
        "base_url": "https://new/v1", "model": "new-model",
        "key_env": "NEW_KEY", "provider": "new-provider"}, p)

    assert cfg["chat"]["base_url"] == "https://new/v1"
    assert cfg["chat"]["model"] == "new-model"
    assert cfg["chat"]["key_env"] == "NEW_KEY"
    assert cfg["provider"] == "new-provider"
    assert cfg["skus"]["cat"] == {"name": "小灰", "persona": "话少",
                                  "style": "短"}
    assert cfg["profiles"] == {"a": {"base_url": "https://a/v1"}}


def test_chat_send_reloads_pet_persona():
    src = _src("pet_window.py")
    assert "self._chat_cfg = load_agent_config()" in src
    assert ("persona = resolve_persona(self._chat_cfg, self.sku, self.stem)"
            in src)
    assert "sku=self.sku, stem=self.stem" in src
