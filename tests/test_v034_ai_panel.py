"""v0.3.4：AI 图标面板、agent.json 开关持久化、对话默认关守卫。

Qt-free；只测纯逻辑与源码接线，GUI 冒烟在 offscreen 下手动跑。
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_contract as cc                                  # noqa: E402


def test_v034_save_agent_config_roundtrip_and_mode(tmp_path):
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"unknown": {"keep": 1},
                             "chat": {"enabled": False}}),
                 encoding="utf-8")
    cfg = cc.load_agent_config(p)
    cfg["chat"]["enabled"] = True
    cfg["routing"] = {"enabled": True}
    cc.save_agent_config(cfg, p)
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["chat"]["enabled"] is True
    assert raw["routing"]["enabled"] is True
    assert raw["unknown"] == {"keep": 1}
    if os.name == "posix":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_v034_save_agent_config_missing_file_creates_closed_defaults(tmp_path):
    p = tmp_path / "agent.json"
    cc.save_agent_config(cc.load_agent_config(p), p)
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["chat"]["enabled"] is False
    assert raw["chat"]["usage_log"] is False
    assert raw["routing"] == {}


def test_v034_ai_panel_is_the_icon_target():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "class AIPanelDialog" in src
    assert "clicked.connect(self._open_ai_panel)" in src
    assert "clicked.connect(self._open_ai_model)" not in src
    assert "def _open_ai_panel" in src


def test_v034_panel_has_chat_and_all_switches():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    for text in ('("对话", ("chat", "enabled")',
                 '("用量记录", ("chat", "usage_log")',
                 '("本地 Agent 循环", ("agent", "enabled")',
                 '("多 Agent 配置期", ("multi_agent", "enabled")',
                 '("人设两层", ("persona_v5", "enabled")'):
        assert text in src
    # 没有配置 UI 的三个开关不再占界面；配置键仍可手改 agent.json
    for text in ('("多模型路由", ("routing", "enabled")',
                 '("系统钥匙串", ("chat", "keyring")',
                 '("语音", ("voice", "enabled")',
                 '("云办公", ("cloud", "enabled")'):
        assert text not in src
    assert "save_agent_config(cfg)" in src


def test_v034_chat_only_starts_when_enabled():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    panel = src.split("class AIPanelDialog", 1)[1].split(
        "class AIModelButton", 1)[0]
    assert "if not chat_enabled(cfg):" in panel
    assert "ChatWorker(cfg, persona, self._allowed(), messages" in panel
    assert "self._worker is not None" in panel
    assert "保存对话模型" in panel
    assert "def _save_chat_model" in panel
    assert 'chat["base_url"]' in panel and 'chat["model"]' in panel


def test_v034_model_interface_is_a_panel_tool():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    panel = src.split("class AIPanelDialog", 1)[1].split(
        "class AIModelButton", 1)[0]
    assert '("办公桌开会…", self._open_meeting_room)' in panel
    for label in ("模型接口…", "AI 生成参数…", "AI 标注报告…",
                  "用量统计…", "密钥来源…", "聊天记录…",
                  "多 Agent 扇出…", "多 Agent 讨论…", "表情中间帧…",
                  "开会评审…", "云办公状态…"):
        assert label not in panel


def test_v034_defaults_still_off_in_example():
    cfg = json.loads((ROOT / "desktop_pet" / "agent.json.example").read_text(
        encoding="utf-8"))
    assert cfg["chat"]["enabled"] is False
    assert cfg["routing"]["enabled"] is False
    assert cfg["cloud"]["enabled"] is False
    assert cfg["multi_agent"]["enabled"] is False
    assert cfg["voice"]["enabled"] is False
