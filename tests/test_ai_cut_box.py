"""AUTH-02：文本引导框选主体；默认关闭、零网络、子进程不拼 shell。

全部 Qt-free / torch-free：命令后端用 ``sys.executable`` 跑临时脚本，
Python 后端用 monkeypatch 让惰性 import 失败，保证 CI 稳定。
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import ai_cut_box as cb                                 # noqa: E402


def _write_png(path: Path, width: int, height: int) -> None:
    """写一张纯白 PNG；测试只关心宽高，不依赖 Pillow。"""
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b""))


def _command_cfg(**overrides) -> dict:
    base = {"enabled": True, "backend": "command",
            "runner": [sys.executable, "-c", "pass", "{image}", "{prompt}"],
            "prompt": "手办"}
    base.update(overrides)
    return {"cutout": {"text_guide": base}}


# ---------------------------------------------------------------- 默认关闭
def test_ai_cut_box_default_config_is_disabled():
    conf = cb.TextGuideConfig.from_dict({})
    assert conf.enabled is False
    assert conf.backend == "command"
    assert conf.runner == ()
    assert conf.prompt == ""
    assert conf.weight_key == "grounding_dino"
    assert conf.timeout_ms == 15000
    assert conf.score_threshold == 0.3
    assert conf.device == "cpu"


def test_ai_cut_box_disabled_never_calls_backend():
    calls = []

    class Spy:
        def detect(self, image_path, prompt, cfg):
            calls.append((image_path, prompt))
            return [{"x1": 0, "y1": 0, "x2": 9, "y2": 9, "score": 1.0}]

    got = cb.detect_boxes({}, "a.png", "手办", backend=Spy())
    assert got == {"detected": False, "reason": "disabled", "boxes": []}
    assert calls == []

    # enabled 必须是布尔 True：字符串 / 1 都不算。
    cfg = _command_cfg(enabled="true")
    assert cb.detect_boxes(cfg, "a.png", backend=Spy())["reason"] == "disabled"
    assert calls == []


# ---------------------------------------------------------------- 配置
def test_ai_cut_box_config_rejects_string_runner_and_bad_values():
    assert cb.TextGuideConfig.from_dict(
        {"runner": "python detect.py"}).runner == ()
    assert cb.TextGuideConfig.from_dict(
        {"runner": ["python", " ", "detect.py"]}).runner == ()
    assert cb.TextGuideConfig.from_dict(
        {"runner": ["python", 3]}).runner == ()

    conf = cb.TextGuideConfig.from_dict({
        "enabled": True, "backend": "weird",
        "runner": [" /usr/bin/python ", "detect.py"],
        "prompt": 42, "timeout_ms": 0, "score_threshold": 9,
        "weight_key": "  ", "device": ""})
    assert conf.backend == "command"
    assert conf.runner == ("/usr/bin/python", "detect.py")
    assert conf.prompt == ""
    assert conf.timeout_ms == 15000
    assert conf.score_threshold == 1.0
    assert conf.weight_key == "grounding_dino"
    assert conf.device == "cpu"

    assert cb.TextGuideConfig.from_dict(
        {"score_threshold": -3}).score_threshold == 0.0
    assert cb.TextGuideConfig.from_dict(
        {"score_threshold": float("nan")}).score_threshold == 0.3
    assert cb.TextGuideConfig.from_dict(
        {"timeout_ms": True}).timeout_ms == 15000
    assert cb.TextGuideConfig.from_dict(
        {"timeout_ms": 2500}).timeout_ms == 2500
    assert cb.TextGuideConfig.from_dict(
        {"backend": "grounding_dino"}).backend == "grounding_dino"


def test_ai_cut_box_text_guide_config_is_tolerant():
    conf = cb.text_guide_config(_command_cfg())
    assert conf.enabled is True
    assert conf.prompt == "手办"

    assert cb.text_guide_config(None).enabled is False
    assert cb.text_guide_config({"cutout": "bad"}).enabled is False
    assert cb.text_guide_config(
        {"cutout": {"text_guide": "bad"}}).enabled is False
    assert cb.text_guide_config({"runner": ["x"]}).runner == ("x",)


# ---------------------------------------------------------------- argv
def test_ai_cut_box_build_argv_replaces_placeholders():
    conf = cb.TextGuideConfig.from_dict({
        "runner": ["/abs/python", "-u", "/s/detect.py",
                   "--image={image}", "--prompt", "{prompt}"]})
    argv = cb.build_argv(conf, "/tmp/photo 1.png", "红色 手办")
    assert argv == ["/abs/python", "-u", "/s/detect.py",
                    "--image=/tmp/photo 1.png", "--prompt", "红色 手办"]
    assert all(isinstance(arg, str) for arg in argv)

    # 单次替换：图片路径里的 {prompt} 不会被二次展开。
    single = cb.TextGuideConfig.from_dict({"runner": ["{image}"]})
    assert cb.build_argv(single, "{prompt}.png", "cat") == ["{prompt}.png"]


def test_ai_cut_box_build_argv_appends_without_placeholders():
    conf = cb.TextGuideConfig.from_dict({"runner": ["/abs/python", "detect.py"]})
    assert cb.build_argv(conf, "/tmp/a.png", "手办") == [
        "/abs/python", "detect.py", "/tmp/a.png", "手办"]

    with pytest.raises(cb.TextGuideError):
        cb.build_argv(conf, "", "手办")
    with pytest.raises(cb.TextGuideError):
        cb.build_argv(conf, "a.png", "   ")
    with pytest.raises(cb.TextGuideError):
        cb.build_argv(cb.TextGuideConfig.from_dict({}), "a.png", "手办")


# ---------------------------------------------------------------- 解析
def test_ai_cut_box_parse_boxes_accepts_three_shapes_and_clamps():
    assert cb.parse_boxes(
        [{"x1": 10, "y1": 12, "x2": 110, "y2": 80, "score": 0.8}], 100, 64
    ) == [{"x1": 10, "y1": 12, "x2": 100, "y2": 64, "score": 0.8}]

    assert cb.parse_boxes([[-5, 3, 40, 70, 0.5]], 100, 64) == [
        {"x1": 0, "y1": 3, "x2": 40, "y2": 64, "score": 0.5}]

    assert cb.parse_boxes(
        {"boxes": [[1, 2, 30, 40, 0.9]]}, 100, 64
    ) == [{"x1": 1, "y1": 2, "x2": 30, "y2": 40, "score": 0.9}]

    assert cb.parse_boxes({"nope": 1}, 100, 64) == []
    assert cb.parse_boxes([[1, 2, 3, 4, 0.5]], 0, 64) == []


def test_ai_cut_box_parse_boxes_drops_invalid_and_filters_threshold():
    raw = [
        [1, 2, 30, 40, 0.9],                     # 保留
        [10, 10, 10, 40, 0.9],                   # 零宽
        [20, 20, 10, 40, 0.9],                   # 负宽
        [float("nan"), 1, 30, 40, 0.9],          # NaN
        ["x", 1, 30, 40, 0.9],                   # 非数值
        [True, 2, 30, 40, 0.9],                  # bool 不算数值
        [1, 2, 30, 40, 0.1],                     # 低于阈值
        {"x1": 5, "y1": 5, "x2": 25, "y2": 25},  # 无 score，默认 1.0
        {"x1": 0, "y1": 0, "x2": 9, "y2": 9, "score": float("inf")},
    ]
    got = cb.parse_boxes(raw, 50, 50, score_threshold=0.5)
    assert [box["score"] for box in got] == [0.9, 1.0]
    assert got[0] == {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "score": 0.9}
    assert got[1] == {"x1": 5, "y1": 5, "x2": 25, "y2": 25, "score": 1.0}


def test_ai_cut_box_pick_box_returns_highest_score():
    boxes = [
        {"x1": 0, "y1": 0, "x2": 9, "y2": 9, "score": 0.2},
        {"x1": 1, "y1": 1, "x2": 8, "y2": 8, "score": 0.9},
        {"x1": 2, "y1": 2, "x2": 7, "y2": 7, "score": 0.5},
    ]
    assert cb.pick_box(boxes) is boxes[1]
    assert cb.pick_box([]) is None
    assert cb.pick_box([{"score": "bad"}]) is None


# ---------------------------------------------------------------- 命令后端
def test_ai_cut_box_command_backend_parses_json(tmp_path):
    image = tmp_path / "photo.png"
    _write_png(image, 64, 48)
    script = tmp_path / "detect.py"
    script.write_text(
        "import json\n"
        "print(json.dumps({'boxes': [[2, 3, 90, 70, 0.9],"
        " [5, 6, 20, 30, 0.2]]}))\n",
        encoding="utf-8")
    conf = cb.TextGuideConfig.from_dict({
        "enabled": True,
        "runner": [sys.executable, str(script), "{image}", "{prompt}"],
        "prompt": "手办", "score_threshold": 0.3})

    boxes = cb.CommandBackend().detect(str(image), "手办", conf)
    assert boxes == [{"x1": 2, "y1": 3, "x2": 64, "y2": 48, "score": 0.9}]

    cfg = _command_cfg(runner=[sys.executable, str(script), "{image}", "{prompt}"])
    got = cb.detect_boxes(cfg, str(image))
    assert got["detected"] is True
    assert got["reason"] == "ok"
    assert got["best"]["score"] == 0.9


def test_ai_cut_box_command_backend_failures_are_redacted(tmp_path):
    bad_exit = tmp_path / "exit3.py"
    bad_exit.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    conf = cb.TextGuideConfig.from_dict({
        "enabled": True,
        "runner": [sys.executable, str(bad_exit), "{image}", "{prompt}"]})

    with pytest.raises(cb.TextGuideError) as err:
        cb.CommandBackend().detect(
            str(tmp_path / "secret.png"), "cat", conf)
    assert "退出码 3" in str(err.value)
    assert str(tmp_path) not in str(err.value)

    bad_json = tmp_path / "notjson.py"
    bad_json.write_text("print('definitely not json')\n", encoding="utf-8")
    conf2 = cb.TextGuideConfig.from_dict({
        "enabled": True,
        "runner": [sys.executable, str(bad_json), "{image}", "{prompt}"]})
    with pytest.raises(cb.TextGuideError) as err2:
        cb.CommandBackend().detect(
            str(tmp_path / "secret.png"), "cat", conf2)
    assert "JSON" in str(err2.value)
    assert str(tmp_path) not in str(err2.value)
    assert "definitely not json" not in str(err2.value)


# ---------------------------------------------------------------- Python 后端
def test_ai_cut_box_grounding_dino_missing_deps(monkeypatch, tmp_path):
    for name in ("torch", "transformers", "PIL"):
        monkeypatch.setitem(sys.modules, name, None)
    conf = cb.TextGuideConfig.from_dict({
        "enabled": True, "backend": "grounding_dino", "prompt": "手办"})
    with pytest.raises(cb.TextGuideError) as err:
        cb.GroundingDinoBackend().detect(
            str(tmp_path / "a.png"), "手办", conf)
    assert "未安装 GroundingDINO" in str(err.value)


def test_ai_cut_box_not_ready_without_runner_or_weight(monkeypatch):
    monkeypatch.delenv("DESKTOP_PET_GROUNDING_DINO_WEIGHT", raising=False)
    cfg = {"cutout": {"text_guide": {"enabled": True, "backend": "command"}}}
    assert cb.detect_boxes(cfg, "a.png", "cat") == {
        "detected": False, "reason": "not_ready", "boxes": []}

    cfg2 = {"cutout": {"text_guide": {"enabled": True,
                                      "backend": "grounding_dino",
                                      "prompt": "cat"}},
            "weights": {"grounding_dino": "/nonexistent/dino"}}
    assert cb.detect_boxes(cfg2, "a.png")["reason"] == "not_ready"


def test_ai_cut_box_detect_boxes_uses_backend_and_picks_best():
    calls = []

    class Fake:
        def detect(self, image_path, prompt, cfg):
            calls.append((image_path, prompt))
            return [{"x1": 0, "y1": 0, "x2": 5, "y2": 5, "score": 0.4},
                    {"x1": 1, "y1": 1, "x2": 6, "y2": 6, "score": 0.8}]

    cfg = {"cutout": {"text_guide": {"enabled": True, "prompt": "红色 手办"}}}
    got = cb.detect_boxes(cfg, "/tmp/a.png", backend=Fake())
    assert got["detected"] is True
    assert got["reason"] == "ok"
    assert calls == [("/tmp/a.png", "红色 手办")]
    assert len(got["boxes"]) == 2
    assert got["best"]["score"] == 0.8


def test_ai_cut_box_detect_boxes_backend_failure_is_not_raised():
    class Boom:
        def detect(self, image_path, prompt, cfg):
            raise RuntimeError("boom")

    cfg = {"cutout": {"text_guide": {"enabled": True}}}
    assert cb.detect_boxes(cfg, "a.png", "cat", backend=Boom()) == {
        "detected": False, "reason": "backend_failed", "boxes": []}


# ---------------------------------------------------------------- 源码守卫
def test_ai_cut_box_source_never_uses_shell_true():
    src = (ROOT / "desktop_pet" / "ai_cut_box.py").read_text(encoding="utf-8")
    assert "shell=True" not in src
    assert "shell=False" in src
