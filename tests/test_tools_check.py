"""下载配置：工具检测与按部件安装的离线单测。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import pytest  # noqa: E402

import ffmpeg_install  # noqa: E402
import tts_adapter  # noqa: E402
import tts_install  # noqa: E402


def _isolate(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_MODELS", str(tmp_path / "models"))
    monkeypatch.setenv("DESKTOP_PET_TTS_TOOLS", str(tmp_path / "tools"))


def _fake_python() -> Path:
    python = tts_adapter.venv_python()
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("", encoding="utf-8")
    return python


def _mark_runtime():
    _fake_python()
    marker = tts_install.deps_marker()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok", encoding="utf-8")


def _mark_model(kind: str):
    target = tts_install.model_dir(kind)
    target.mkdir(parents=True, exist_ok=True)
    (target / "config.json").write_text("{}", encoding="utf-8")


def test_probe_parts_reports_local_files(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    assert tts_install.probe_parts() == {
        "runtime": False, "base": False, "custom": False}
    _mark_runtime()
    _mark_model("base")
    assert tts_install.probe_parts() == {
        "runtime": True, "base": True, "custom": False}


def test_install_selected_skips_ready_parts(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    _mark_runtime()
    _mark_model("custom")
    calls: list[str] = []

    def boom(*_args, **_kwargs):
        raise AssertionError("已就绪的部件不应再次下载")

    monkeypatch.setattr(tts_install, "_create_venv", boom)
    monkeypatch.setattr(tts_install, "_install_deps", boom)
    monkeypatch.setattr(tts_install, "_download_models", boom)
    logs: list[str] = []
    tts_install.install_selected(["runtime", "custom"], logs.append)
    assert any("跳过" in line for line in logs)
    assert any("已存在" in line for line in logs)


def test_install_selected_runtime_only(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    seen: list[str] = []

    def create_venv(log, cancel):
        log("建 venv")
        return [str(_fake_python())], None

    def install_deps(python, uv, log, cancel):
        seen.append("deps")

    def no_models(*_args, **_kwargs):
        raise AssertionError("只选运行时不应下载模型")

    monkeypatch.setattr(tts_install, "_create_venv", create_venv)
    monkeypatch.setattr(tts_install, "_install_deps", install_deps)
    monkeypatch.setattr(tts_install, "_download_models", no_models)
    tts_install.install_selected(["runtime"], lambda _line: None)
    assert seen == ["deps"]
    assert tts_install.runtime_ready()
    assert tts_install.deps_marker().is_file()


def test_install_selected_models_auto_add_runtime(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    created: list[str] = []

    def create_venv(log, cancel):
        created.append("venv")
        return [str(_fake_python())], None

    def download_models(python, log, cancel, kinds=None):
        created.append(f"models:{','.join(sorted(kinds or []))}")
        for kind in kinds or ():
            _mark_model(kind)

    monkeypatch.setattr(tts_install, "_create_venv", create_venv)
    monkeypatch.setattr(tts_install, "_install_deps",
                        lambda *a, **k: None)
    monkeypatch.setattr(tts_install, "_download_models", download_models)
    tts_install.install_selected(["custom"], lambda _line: None)
    assert created == ["venv", "models:custom"]
    assert tts_install.model_ready("custom")
    assert not tts_install.model_ready("base")


def test_worker_script_copied_out_of_frozen_bundle(monkeypatch, tmp_path):
    """冻结包里的 worker 要拷出 _MEIPASS，避免 3.12 解释器加载包内 3.11 模块。"""
    frozen = tmp_path / "bundle"
    frozen.mkdir()
    source = frozen / "qwen_tts_worker.py"
    source.write_text("print('worker')\n", encoding="utf-8")
    monkeypatch.setenv("DESKTOP_PET_TTS_TOOLS", str(tmp_path / "tools"))
    monkeypatch.setattr(sys, "_MEIPASS", str(frozen), raising=False)

    path = tts_adapter.worker_script()
    assert path == tmp_path / "tools" / "qwen_tts_worker.py"
    assert path.read_text(encoding="utf-8") == "print('worker')\n"
    assert tts_adapter.worker_script() == path       # 内容一致时不重复覆盖


def test_subprocess_env_drops_frozen_python_paths(monkeypatch):
    monkeypatch.setenv("PYTHONHOME", "/bundle")
    monkeypatch.setenv("PYTHONPATH", "/bundle")
    env = tts_adapter.subprocess_env({"DESKTOP_PET_QWEN_TTS_MODELS": "/m"})
    assert "PYTHONHOME" not in env
    assert "PYTHONPATH" not in env
    assert env["DESKTOP_PET_QWEN_TTS_MODELS"] == "/m"


def test_install_deps_falls_back_to_next_index(monkeypatch):
    """pypi.org 超时时换镜像重试，命令要带超时环境变量。"""
    calls: list[tuple[list[str], dict]] = []

    def fake_run(cmd, log, cancel, env=None):
        calls.append((cmd, env or {}))
        if len(calls) == 1:
            raise RuntimeError("operation timed out")

    monkeypatch.setattr(tts_install, "_run", fake_run)
    tts_install._install_deps(
        ["python"], Path("uv"), lambda _line: None, lambda: False)
    assert len(calls) == 2
    assert tts_install.PIP_INDEXES[0][1] in calls[0][0]
    assert tts_install.PIP_INDEXES[1][1] in calls[1][0]
    assert calls[0][1]["UV_HTTP_TIMEOUT"] == "120"


def test_install_deps_cancel_does_not_fall_back(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(cmd, log, cancel, env=None):
        calls.append(cmd)
        raise tts_install.InstallCancelled("已取消安装")

    monkeypatch.setattr(tts_install, "_run", fake_run)
    with pytest.raises(tts_install.InstallCancelled):
        tts_install._install_deps(
            ["python"], Path("uv"), lambda _line: None, lambda: True)
    assert len(calls) == 1


def test_ffmpeg_bin_prefers_local_tools_dir(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(ffmpeg_install.shutil, "which", lambda _name: None)
    assert ffmpeg_install.ffmpeg_bin() is None
    local = ffmpeg_install.install_dir() / ffmpeg_install.ffmpeg_name()
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text("", encoding="utf-8")
    assert ffmpeg_install.ffmpeg_bin() == local
    assert ffmpeg_install.ffmpeg_ready()


def test_defender_exclusions_cover_data_and_install_dir(monkeypatch, tmp_path):
    """排除项要覆盖数据目录（venv/模型/工具）和冻结包安装目录。"""
    import win_defender

    monkeypatch.setenv("DESKTOP_PET_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "DesktopPet.exe"))
    assert win_defender.exclusion_paths() == [
        tmp_path / "data", (tmp_path / "app").resolve()]
    command = win_defender.script()
    assert command.count("Add-MpPreference -ExclusionPath") == 2
    assert str(tmp_path / "data") in command


def test_defender_apply_skips_non_windows(monkeypatch):
    import win_defender

    monkeypatch.setattr(win_defender.sys, "platform", "linux")
    ok, message = win_defender.apply()
    assert ok is False
    assert "Windows" in message


def test_tools_dialog_shows_defender_button_on_windows(monkeypatch):
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app

    monkeypatch.setattr(ui_app.sys, "platform", "win32")
    monkeypatch.setattr(tts_install, "probe_parts", lambda: {
        "runtime": True, "base": True, "custom": True})
    monkeypatch.setattr(ffmpeg_install, "ffmpeg_ready", lambda: True)
    dlg = ui_app.ToolsDialog(None)
    assert dlg.btn_defender.isVisibleTo(dlg)
    dlg.deleteLater()


def test_tools_dialog_marks_ready_and_missing(monkeypatch):
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app

    monkeypatch.setattr(tts_install, "probe_parts", lambda: {
        "runtime": True, "base": False, "custom": False})
    monkeypatch.setattr(ffmpeg_install, "ffmpeg_ready", lambda: False)

    btn = ui_app.ToolsButton()
    assert "下载配置" in btn.toolTip()

    dlg = ui_app.ToolsDialog(None)
    assert dlg.rows["runtime"].icon.text() == "✓"
    assert dlg.rows["base"].icon.text() == "✗"
    assert not dlg.rows["runtime"].check.isEnabled()
    assert dlg.rows["base"].check.isChecked()
    assert dlg._selected() == ["custom", "base", "ffmpeg"]
    dlg.deleteLater()