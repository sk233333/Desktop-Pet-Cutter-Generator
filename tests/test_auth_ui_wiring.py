"""AUTH 界面的 Qt-free 接线守卫：只读源码/签名，不 import PyQt6。"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import cloud_inbox  # noqa: E402

PET_WINDOW = ROOT / "desktop_pet" / "pet_window.py"
UI_APP = ROOT / "desktop_pet" / "ui_app.py"
AUTH_UI = ROOT / "desktop_pet" / "auth_ui.py"
MULTI_UI = ROOT / "desktop_pet" / "multi_agent_ui.py"


def test_auth_ui_has_all_three_dialogs_and_no_state_writes():
    src = AUTH_UI.read_text(encoding="utf-8")
    for name in ("CloudInboxDialog", "TextGuideDialog", "ExprAliasDialog"):
        assert f"class {name}" in src
    assert "class AiExpressionDialog" not in src
    for forbidden in ("import expr_state", "from .expr_state",
                      "manifest", "STATES =", "shell=True", "TODO"):
        assert forbidden not in src
    assert "QThread" in src


def test_pet_window_has_no_cloud_or_action_settings_entries():
    src = PET_WINDOW.read_text(encoding="utf-8")
    # 右键菜单已精简：办公事件 / 收件箱 / 动作设置三个入口移除
    for gone in ("云办公收件箱…", "_open_cloud_inbox",
                 "发送办公事件…", "_open_cloud_event",
                 "动作设置…", "_open_action_settings"):
        assert gone not in src
    # 只读别名表已从右键菜单移除；别名模块 API 仍保留给运行时
    assert "表情别名表…" not in src
    assert "_open_expr_alias" not in src
    # 表情不设独立入口：对话回复的 emotion 直接交给仲裁器
    assert "AI 表情…" not in src
    assert "_open_ai_expression" not in src
    assert 'arbiter.request("interaction", "expr", emotion' in src


def test_editor_has_text_guide_and_discuss_entries():
    src = UI_APP.read_text(encoding="utf-8")
    assert "文本引导框选…" in src
    assert "def _open_text_guide" in src
    assert "def _open_multi_agent_discuss" in src
    assert "TextGuideDialog" in src


def test_pet_windows_step_aside_for_settings_and_modal_dialogs():
    src = UI_APP.read_text(encoding="utf-8")
    assert "def _sync_pet_visibility" in src
    assert "WindowBlocked" in src and "WindowUnblocked" in src
    assert "_space_locked = True" in src
    assert "self._pets_visible_before" in src
    # 新建的桌宠在锁定期间也不能盖住设置窗口
    assert "if self._pets_locked:" in src
    # 桌宠空间里点缩略图是显式召唤：锁定期也要把这只重新 show + raise，
    # 否则刚召唤就被 _sync_pet_visibility 藏掉，看起来像没召唤成功
    summon = src.split("def _summon_pet", 1)[1].split(
        "def _rename_pet", 1)[0]
    assert "win = self._launch_pet(out_dir, item)" in summon
    assert "win.show()" in summon and "win.raise_()" in summon
    # 恢复可见后要重启 PetPack 定时器，否则桌宠会停在原地、表情不再切换
    assert "pack.start()" in src
    pet = PET_WINDOW.read_text(encoding="utf-8")
    assert "self.timer.stop()" in pet
    assert "self.windows = [w for w in self.windows if w.isVisible()]" not in pet


def test_multi_agent_ui_has_runtime_discuss_dialog():
    src = MULTI_UI.read_text(encoding="utf-8")
    assert "class DiscussWorker" in src
    assert "class MultiAgentDiscussDialog" in src
    assert "multi_agent_runtime" in src


def test_inbox_poller_accepts_handler_injection():
    params = inspect.signature(cloud_inbox.InboxPoller.__init__).parameters
    assert "handler" in params
