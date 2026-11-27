"""AI 表情与半眼的可达性：缺覆盖层降级、时间轴半眼、菜单启用提示。

Qt-free：只做纯函数断言 + 源码接线守卫，不实例化窗口。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import ai_expression as ae                                  # noqa: E402
import expr_state                                           # noqa: E402


def test_overlay_keys_fall_back_to_base_states():
    assert ae.fallback_state("joy") == "smile"
    assert ae.fallback_state("shy") == "smile"
    assert ae.fallback_state("sleepy") == "half"
    assert ae.fallback_state("sad") == "half"
    assert ae.fallback_state("angry") == "surprise"
    # 没有微笑覆盖层时退到半眼，至少不是完全不动
    assert ae.fallback_state("joy", has_smile=False) == "half"
    assert ae.fallback_state("shy", has_smile=False) == "half"
    for base in ("normal", "half", "surprise", "wink_l", "blink"):
        assert ae.fallback_state(base) is None
    # 降级目标必须都是真实基态，不能是 AI 模块自己发明的名字
    for key in ae.OVERLAY_KEYS:
        assert ae.fallback_state(key) in expr_state.STATES


def test_pet_window_uses_fallback_and_shows_help():
    src = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert "fallback_state(state, self._smile is not None)" in src
    assert "render_state" in src
    # 没有眼眶 mask 时不再整项消失：给禁用提示 + 可点的启用说明
    assert "需先标眼眶" in src
    assert "如何启用表情…" in src


def test_blink_timeline_can_set_half():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert '"半眼"' in src
    assert '"half": half' in src
    assert "ItemFlag.ItemIsUserCheckable" in src
    assert 'bool(it.get("half"))' in src
    anim_src = (ROOT / "desktop_pet" / "anim.py").read_text(encoding="utf-8")
    assert "half" in anim_src
