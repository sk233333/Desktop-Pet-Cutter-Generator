"""TIER1-02：路由回执、AI 标注「视觉候选 → 推理整理」编排、路由配置 UI。

全部 Qt-free、不联网（completer 注入）；UI 只做源码守卫，不实例化窗口。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import ai_annotate as aa                                  # noqa: E402
import model_router as mr                                 # noqa: E402
from ai_motion_contract import AIMotionConfig             # noqa: E402


def _agent(routing=None, chat_enabled=False):
    cfg = {
        "provider": "top",
        "chat": {"model": "legacy-model", "enabled": chat_enabled,
                 "base_url": "https://example.invalid"},
        "profiles": {"fast": {}, "slow": {}},
    }
    if routing is not None:
        cfg["routing"] = routing
    return cfg


def _routing(**tasks):
    return {"enabled": True, "tasks": tasks}


def _report():
    return aa.AnnotationReport(
        eyes=[{"cx": 0.5, "cy": 0.4, "rx": 0.05, "ry": 0.04}],
        warnings=["视觉提示"])


# ---------------------------------------------------------------- 回执
def test_route_receipt_default_off_is_legacy():
    out = mr.route_receipt(_agent(), "vision")
    assert out["task"] == "vision"
    assert out["routed"] is False
    assert out["enabled"] is False
    assert out["source"] == "legacy"
    assert out["provider"] == "top"
    assert out["model"] == "legacy-model"


def test_route_receipt_reports_explicit_task():
    cfg = _agent(_routing(reasoning={"provider": "slow",
                                     "model": "deep-reasoner"}))
    out = mr.route_receipt(cfg, "reasoning")
    assert out["routed"] is True
    assert out["source"] == "routing.tasks.reasoning"
    assert out["provider"] == "slow"
    assert out["model"] == "deep-reasoner"


def test_route_receipt_unknown_task_falls_back_to_chat():
    out = mr.route_receipt(_agent(_routing()), "no-such-task")
    assert out["task"] == "chat"


def test_vision_receipt_keeps_ai_motion_source_when_not_routed():
    motion = AIMotionConfig(base_url="https://vision.invalid",
                            model="fast-vision")
    out = aa.vision_receipt(motion, _agent())
    assert out["provider"] == "ai_motion.json"
    assert out["model"] == "fast-vision"
    assert out["source"] == "ai_motion.json"
    assert out["status"] == "ok"


def test_vision_receipt_marks_routing_source_when_routed():
    motion = AIMotionConfig(base_url="https://vision.invalid",
                            model="fast-vision-2")
    cfg = _agent(_routing(vision={"model": "fast-vision-2"}))
    out = aa.vision_receipt(motion, cfg)
    assert out["routed"] is True
    assert out["source"] == "routing.tasks.vision"
    assert out["model"] == "fast-vision-2"


# ---------------------------------------------------------------- 推理整理
def test_refine_skips_when_reasoning_not_configured():
    calls = []

    def completer(*args, **kwargs):
        calls.append(args)
        raise AssertionError("不应发起请求")

    report, receipt = aa.refine_report(
        _report(), _agent(_routing(vision={"model": "fast"})),
        completer=completer)
    assert calls == []
    assert receipt["status"] == "skipped"
    assert report.warnings == ["视觉提示"]


def test_refine_uses_reasoning_and_merges_warnings():
    seen = {}

    def completer(cfg, sys_msg, messages, *, task="chat"):
        seen["cfg"] = cfg
        seen["task"] = task
        seen["payload"] = json.loads(messages[0]["content"])
        return {"content": json.dumps({
            "eyes": [{"cx": 0.5, "cy": 0.4, "rx": 0.04, "ry": 0.03}],
            "mouth": None, "hair": [], "sway": {},
            "warnings": ["推理提示"],
        })}

    cfg = _agent(_routing(reasoning={"provider": "slow", "model": "deep"}))
    report, receipt = aa.refine_report(_report(), cfg, completer=completer)
    assert seen["task"] == "reasoning"
    assert seen["cfg"]["chat"]["enabled"] is True      # 仅请求副本
    assert cfg["chat"]["enabled"] is False             # 原配置不变
    assert seen["payload"]["eyes"][0]["rx"] == 0.05
    assert receipt["status"] == "ok"
    assert receipt["task"] == "reasoning"
    assert report.eyes[0]["rx"] == 0.04
    assert report.warnings == ["视觉提示"]        # 视觉提示保留


def test_refine_failure_is_visible_not_silent():
    def completer(*args, **kwargs):
        raise RuntimeError("boom")

    cfg = _agent(_routing(reasoning={"model": "deep"}))
    report, receipt = aa.refine_report(_report(), cfg, completer=completer)
    assert receipt["status"] == "failed"
    assert "boom" in receipt["error"]
    assert any("推理整理失败" in w and "boom" in w for w in report.warnings)
    assert report.eyes, "失败时保留视觉候选"


# ---------------------------------------------------------------- UI 守卫
def test_ui_has_routing_dialog_entry_and_receipts():
    src = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "class RoutingDialog" in src
    assert '("多模型路由…", self._open_routing)' in src
    assert "def _receipt_lines" in src
    assert "def _routing_tail" in src
    assert "refine_report(report, agent_cfg)" in src
    assert "vision_receipt(config, agent_cfg)" in src
    # 旧的「路由开关混进开关区」写法不得回归
    assert '("多模型路由", ("routing", "enabled")' not in src