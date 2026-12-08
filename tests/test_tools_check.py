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


def test_gpu_ready_reads_torch_version(monkeypatch, tmp_path):
    """只看 torch/version.py 里的 cuda 字段，不导入 torch。"""
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    torch_dir = tmp_path / "venv" / "Lib" / "site-packages" / "torch"
    torch_dir.mkdir(parents=True)
    version = torch_dir / "version.py"
    version.write_text('__version__ = "2.6.0+cu124"\ncuda = "12.4"\n',
                       encoding="utf-8")
    assert tts_install.gpu_ready()
    version.write_text('__version__ = "2.6.0+cpu"\ncuda = None\n',
                       encoding="utf-8")
    assert not tts_install.gpu_ready()


def test_gpu_ready_accepts_install_marker(monkeypatch, tmp_path):
    """装好并验证过 CUDA 后写标记，之后不再依赖 torch 内部文件格式。"""
    venv = tmp_path / "venv"
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(venv))
    assert not tts_install.gpu_ready()
    venv.mkdir(parents=True)
    tts_install.cuda_marker().write_text("ok", encoding="utf-8")
    assert tts_install.gpu_ready()


def test_gpu_ready_detects_cuda_dll_without_version_cuda(monkeypatch, tmp_path):
    """新版 torch 的 version.py 没有 cuda 字段时，用 CUDA 运行库判定。"""
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    lib = tmp_path / "venv" / "Lib" / "site-packages" / "torch" / "lib"
    lib.mkdir(parents=True)
    (lib / "torch_cuda.dll").write_bytes(b"")
    assert tts_install.gpu_ready()


def test_install_selected_gpu_installs_cuda_before_deps(monkeypatch, tmp_path):
    """选 GPU 且运行时缺失时：建 venv -> CUDA torch -> 其余依赖，避免重复下 CPU 版。"""
    _isolate(monkeypatch, tmp_path)
    calls: list[str] = []

    def create_venv(log, cancel):
        calls.append("venv")
        return [str(_fake_python())], None

    monkeypatch.setattr(tts_install, "_create_venv", create_venv)
    monkeypatch.setattr(tts_install, "_install_deps",
                        lambda *a, **k: calls.append("deps"))
    def fake_cuda(*a, **k):
        calls.append("cuda")
        tts_install.cuda_marker().parent.mkdir(parents=True, exist_ok=True)
        tts_install.cuda_marker().write_text("ok", encoding="utf-8")

    monkeypatch.setattr(tts_install, "_install_cuda_torch", fake_cuda)
    tts_install.install_selected(["gpu"], lambda _line: None)
    assert calls == ["venv", "cuda", "deps"]


def test_install_selected_reinstalls_cuda_after_deps_clobber(monkeypatch, tmp_path):
    """依赖里的 -U 把 cu128 换成 CPU 版后，要自动补装一次 CUDA 版。"""
    _isolate(monkeypatch, tmp_path)
    calls: list[str] = []

    def create_venv(log, cancel):
        calls.append("venv")
        return [str(_fake_python())], None

    def fake_cuda(*a, **k):
        calls.append("cuda")
        tts_install.cuda_marker().parent.mkdir(parents=True, exist_ok=True)
        tts_install.cuda_marker().write_text("ok", encoding="utf-8")

    def fake_deps(*a, **k):
        calls.append("deps")
        try:
            tts_install.cuda_marker().unlink()
        except OSError:
            pass

    monkeypatch.setattr(tts_install, "_create_venv", create_venv)
    monkeypatch.setattr(tts_install, "_install_deps", fake_deps)
    monkeypatch.setattr(tts_install, "_install_cuda_torch", fake_cuda)
    tts_install.install_selected(["gpu"], lambda _line: None)
    assert calls == ["venv", "cuda", "deps", "cuda"]


def test_install_selected_gpu_skips_when_ready(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    _mark_runtime()
    monkeypatch.setattr(tts_install, "gpu_ready", lambda: True)
    monkeypatch.setattr(tts_install, "_install_cuda_torch",
                        lambda *a, **k: pytest.fail("已装 CUDA 版不应重复下载"))
    logs: list[str] = []
    tts_install.install_selected(["gpu"], logs.append)
    assert any("跳过" in line for line in logs)


def test_install_selected_gpu_requires_nvidia(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(tts_install, "gpu_available", lambda: False)
    with pytest.raises(RuntimeError, match="NVIDIA"):
        tts_install.install_selected(["gpu"], lambda _line: None)


def test_install_cuda_torch_picks_channel_by_driver(monkeypatch):
    commands: list[list[str]] = []
    monkeypatch.setattr(tts_install, "_nvidia_cuda_version", lambda: (12, 4))
    monkeypatch.setattr(tts_install, "_run",
                        lambda cmd, log, cancel, env=None, cwd=None:
                        commands.append(cmd))
    monkeypatch.setattr(tts_install, "cuda_available", lambda: True)
    tts_install._install_cuda_torch(
        ["python"], None, lambda _line: None, lambda: False)
    assert tts_install.CUDA_INDEXES[-1][2] in commands[0]
    # PyPI 上的 CPU 版版本号可能更高，必须强制重装才能换成 CUDA 版
    assert "--force-reinstall" in commands[0]
    assert commands[0][-2:] == ["torch", "torchaudio"]


def test_install_cuda_torch_writes_marker_when_gpu_ok(monkeypatch, tmp_path):
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    monkeypatch.setattr(tts_install, "_nvidia_cuda_version", lambda: (12, 8))
    monkeypatch.setattr(tts_install, "_run", lambda *a, **k: None)
    monkeypatch.setattr(tts_install, "cuda_available", lambda: True)
    tts_install._install_cuda_torch(
        ["python"], None, lambda _line: None, lambda: False)
    assert tts_install.cuda_marker().is_file()
    assert tts_install.gpu_ready()


def test_install_cuda_torch_requires_nvidia_driver(monkeypatch):
    monkeypatch.setattr(tts_install, "_nvidia_cuda_version", lambda: None)
    with pytest.raises(RuntimeError, match="NVIDIA"):
        tts_install._install_cuda_torch(
            ["python"], None, lambda _line: None, lambda: False)


def test_tools_dialog_shows_windows_options(monkeypatch, tmp_path):
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app

    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(ui_app.sys, "platform", "win32")
    monkeypatch.setattr(tts_install, "probe_parts", lambda: {
        "runtime": True, "base": True, "custom": True})
    monkeypatch.setattr(tts_install, "gpu_ready", lambda: False)
    monkeypatch.setattr(tts_install, "gpu_available", lambda: False)
    monkeypatch.setattr(ffmpeg_install, "ffmpeg_ready", lambda: True)
    dlg = ui_app.ToolsDialog(None)
    assert dlg.btn_defender.isVisibleTo(dlg)
    gpu = dlg.rows["gpu"]
    assert gpu.isVisibleTo(dlg)
    assert gpu.icon.text() == "✗"
    assert not gpu.check.isChecked()        # 2.5 GB，默认不勾选
    assert not gpu.check.isEnabled()        # 没有 NVIDIA 显卡时不能下载
    assert "NVIDIA" in gpu.detail.text()
    assert "gpu" not in dlg._selected()
    dlg.deleteLater()


def test_detect_button_always_reports_result(monkeypatch, tmp_path):
    """点「一键检测」后状态栏必须有反馈（clicked 会带 bool 参数）。"""
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app

    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(tts_install, "probe_parts", lambda: {
        "runtime": True, "base": True, "custom": True})
    monkeypatch.setattr(tts_install, "gpu_ready", lambda: False)
    monkeypatch.setattr(ffmpeg_install, "ffmpeg_ready", lambda: True)
    dlg = ui_app.ToolsDialog(None)
    dlg.status.setText("")
    dlg.btn_detect.click()
    assert "检测完成" in dlg.status.text()
    dlg.deleteLater()


def test_gpu_row_hints_cpu_torch_when_nvidia_present(monkeypatch, tmp_path):
    pytest.importorskip("PyQt6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app

    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(ui_app.sys, "platform", "win32")
    monkeypatch.setattr(tts_install, "probe_parts", lambda: {
        "runtime": True, "base": True, "custom": True})
    monkeypatch.setattr(tts_install, "gpu_ready", lambda: False)
    monkeypatch.setattr(tts_install, "gpu_available", lambda: True)
    monkeypatch.setattr(ffmpeg_install, "ffmpeg_ready", lambda: True)
    dlg = ui_app.ToolsDialog(None)
    gpu = dlg.rows["gpu"]
    assert gpu.check.isEnabled()
    assert not gpu.check.isChecked()          # 2.5 GB，默认不勾选
    assert "CPU 版 torch" in gpu.detail.text()   # 有显卡但还没装 CUDA 版
    gpu.check.setChecked(True)
    assert "gpu" in dlg._selected()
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