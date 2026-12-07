#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Qwen3-TTS 一键安装：独立运行时 + 语音依赖 + 两个模型，可取消。

打包后的 exe 里 ``sys.executable`` 不是 Python，所以 Windows 上优先用 uv
下载一份独立 CPython 3.12 建 venv；Linux/macOS 优先用系统 python3。所有
产物都落在桌宠数据目录，删掉 ``qwen3tts-venv``、``models``、``tools`` 即可
卸载。本模块只用标准库，不依赖 Qt；进度通过回调交给界面线程。
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:
    from . import tts_adapter
except ImportError:                    # 平铺 sys.path
    import tts_adapter

TARGET_PYTHON = "3.12"
MIN_PYTHON = (3, 10)
MAX_PYTHON = (3, 13)                   # 3.13 尚未被 qwen-tts 依赖链验证
UV_BASE = "https://github.com/astral-sh/uv/releases/latest/download"
MODELS = (
    ("Qwen/Qwen3-TTS-12Hz-0.6B-Base", "Qwen3-TTS-12Hz-0.6B-Base"),
    ("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "Qwen3-TTS-12Hz-0.6B-CustomVoice"),
)
SIZE_HINT = ("首次安装需下载约 3–5 GB（独立运行时、PyTorch 和两个语音模型），"
             "请预留约 10 GB 磁盘空间。")
_DEPS = ("qwen-tts", "soundfile", "modelscope")


class InstallCancelled(RuntimeError):
    """用户主动取消；界面据此显示「已取消」而不是错误。"""


def _win() -> bool:
    return sys.platform == "win32"


def _no_window() -> int:
    """Windows 下不弹控制台窗口；其他平台传 0。"""
    if not _win():
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def data_dir() -> Path:
    return tts_adapter._data_home().expanduser()


def tools_dir() -> Path:
    return Path(os.environ.get(
        "DESKTOP_PET_TTS_TOOLS", data_dir() / "tools")).expanduser()


def uv_path() -> Path:
    return tools_dir() / ("uv.exe" if _win() else "uv")


def venv_dir() -> Path:
    return tts_adapter.venv_python().parent.parent


def _uv_asset() -> str:
    machine = (platform.machine() or "").lower()
    arm = machine in ("arm64", "aarch64")
    if _win():
        return ("uv-aarch64-pc-windows-msvc.zip" if arm
                else "uv-x86_64-pc-windows-msvc.zip")
    if sys.platform == "darwin":
        return ("uv-aarch64-apple-darwin.tar.gz" if arm
                else "uv-x86_64-apple-darwin.tar.gz")
    return ("uv-aarch64-unknown-linux-gnu.tar.gz" if arm
            else "uv-x86_64-unknown-linux-gnu.tar.gz")


def _download(url: str, dest: Path, log, cancel) -> None:
    """流式下载，边下边报百分比；取消时抛 InstallCancelled。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="uv_dl_", suffix=dest.suffix, dir=str(dest.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "DesktopPet-TTS-Installer"})
        with urllib.request.urlopen(request, timeout=60) as resp, \
                open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            step = -5
            while True:
                if cancel():
                    raise InstallCancelled("已取消下载")
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    pct = int(done * 100 / total)
                    if pct >= step + 5:
                        step = pct
                        log(f"下载 {dest.name}… {pct}%")
        tmp.replace(dest)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _unpack_uv(archive: Path, dest: Path) -> None:
    """从官方 zip / tar.gz 里取出 uv 可执行文件。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    wanted = dest.name.lower()
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as zf:
            member = next((name for name in zf.namelist()
                           if Path(name).name.lower() == wanted), None)
            if member is None:
                raise RuntimeError("下载的 uv 压缩包不完整")
            with zf.open(member) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    else:
        with tarfile.open(archive, "r:gz") as tf:
            member = next((item for item in tf.getmembers()
                           if item.isfile()
                           and Path(item.name).name.lower() == wanted), None)
            if member is None:
                raise RuntimeError("下载的 uv 压缩包不完整")
            src = tf.extractfile(member)
            if src is None:
                raise RuntimeError("下载的 uv 压缩包不完整")
            with src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
    try:
        os.chmod(dest, 0o755)
    except OSError:
        pass


def ensure_uv(log, cancel) -> Path:
    target = uv_path()
    if target.is_file():
        return target
    asset = _uv_asset()
    log("正在下载 uv（用于准备独立 Python 运行时）…")
    archive = tools_dir() / asset
    _download(f"{UV_BASE}/{asset}", archive, log, cancel)
    try:
        _unpack_uv(archive, target)
    finally:
        try:
            archive.unlink()
        except OSError:
            pass
    log(f"uv 已就绪：{target}")
    return target


def _run(cmd: list[str], log, cancel, env: dict | None = None) -> None:
    """跑一条外部命令并把输出逐行转给日志；可被 cancel 终止。"""
    log("$ " + " ".join(cmd))
    merged = dict(os.environ)
    merged.setdefault("PYTHONIOENCODING", "utf-8")
    merged.setdefault("PYTHONUTF8", "1")
    if env:
        merged.update(env)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", bufsize=1, env=merged,
            creationflags=_no_window())
    except FileNotFoundError as exc:
        raise RuntimeError(f"找不到命令：{cmd[0]}") from exc
    cancelled = False
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            for line in raw.replace("\r", "\n").splitlines():
                line = line.strip()
                if line:
                    log(line)
            if cancel():
                cancelled = True
                proc.terminate()
                break
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
    code = proc.wait()
    if cancelled or cancel():
        raise InstallCancelled("已取消安装")
    if code != 0:
        raise RuntimeError(f"命令执行失败（退出码 {code}）：{cmd[0]}")


def _version(cmd: list[str]) -> tuple[int, int] | None:
    try:
        out = subprocess.run(
            cmd + ["--version"], capture_output=True, text=True, timeout=15,
            creationflags=_no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    text = (out.stdout or "") + (out.stderr or "")
    for token in text.split():
        parts = token.split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            return int(parts[0]), int(parts[1])
    return None


def find_system_python() -> list[str] | None:
    """找一个 3.10–3.12 的系统 Python；找不到返回 None。"""
    if _win():
        candidates = [["py", "-3.12"], ["py", "-3.11"], ["py", "-3.10"],
                      ["python"]]
    else:
        candidates = [["python3.12"], ["python3.11"], ["python3.10"],
                      ["python3"], ["python"]]
    for cmd in candidates:
        version = _version(cmd)
        if version and MIN_PYTHON <= version < MAX_PYTHON:
            return cmd
    return None


def _create_venv(log, cancel) -> tuple[list[str], Path | None]:
    """返回 (venv 内 python 命令, 用到的 uv 路径或 None)。"""
    target = venv_dir()
    target.parent.mkdir(parents=True, exist_ok=True)
    system = find_system_python()
    if system is not None:
        log(f"使用系统 Python：{' '.join(system)}")
        try:
            _run(system + ["-m", "venv", "--clear", str(target)], log, cancel)
        except InstallCancelled:
            raise
        except RuntimeError as exc:
            log(f"系统 Python 建 venv 失败：{exc}，改用独立运行时。")
        else:
            python = tts_adapter.venv_python()
            if python.is_file():
                return [str(python)], None
            log("系统 Python 创建的 venv 不完整，改用独立运行时。")
    uv = ensure_uv(log, cancel)
    log("正在准备独立 Python 3.12（首次会下载运行时）…")
    _run([str(uv), "venv", "--clear", "--python", TARGET_PYTHON,
          "--seed", str(target)], log, cancel)
    python = tts_adapter.venv_python()
    if not python.is_file():
        raise RuntimeError(f"venv 创建失败，没有找到 {python}")
    return [str(python)], uv


def _install_deps(python: list[str], uv: Path | None, log, cancel) -> None:
    log("正在安装语音依赖（含 PyTorch，体积较大，请耐心等待）…")
    if uv is not None:
        cmd = [str(uv), "pip", "install", "--python", python[0], "-U",
               *_DEPS]
    else:
        cmd = python + ["-m", "pip", "install", "-U", "pip", "wheel",
                        *_DEPS]
    _run(cmd, log, cancel)


def _download_models(python: list[str], log, cancel) -> None:
    root = tts_adapter.models_root()
    root.mkdir(parents=True, exist_ok=True)
    env = {"MODELSCOPE_CACHE": str(root / ".cache")}
    for repo, name in MODELS:
        target = root / name
        if (target / "config.json").is_file():
            log(f"模型已存在：{name}")
            continue
        log(f"正在下载模型 {name}（约 1–2 GB）…")
        code = ("from modelscope import snapshot_download; "
                f"snapshot_download({repo!r}, local_dir={str(target)!r})")
        _run(python + ["-c", code], log, cancel, env=env)
        if not (target / "config.json").is_file():
            raise RuntimeError(f"模型下载不完整：{target}")


def install(log=None, cancel=None) -> None:
    """完整安装流程；成功返回 None，失败抛异常，取消抛 InstallCancelled。"""
    log = log or (lambda _line: None)
    cancel = cancel or (lambda: False)
    log(SIZE_HINT)
    python, uv = _create_venv(log, cancel)
    _install_deps(python, uv, log, cancel)
    _download_models(python, log, cancel)
    if not tts_adapter.probe_qwen():
        raise RuntimeError("安装结束但自检未通过，请查看上面的日志后重试。")
    log("安装完成，Qwen3-TTS 已就绪。")


def manual_steps() -> list[str]:
    """手动安装命令（无界面时的兜底说明），与应用内流程保持一致。"""
    python = str(tts_adapter.venv_python())
    venv = str(venv_dir())
    models = tts_adapter.models_root()
    if _win():
        uv = str(uv_path())
        steps = [
            f"{uv} venv --python {TARGET_PYTHON} --seed {venv}",
            f"{uv} pip install --python {python} -U "
            + " ".join(_DEPS),
        ]
    else:
        steps = [
            f"python3 -m venv {venv}",
            f"{venv}/bin/pip install -U pip wheel " + " ".join(_DEPS),
        ]
    for repo, name in MODELS:
        target = models / name
        code = ("from modelscope import snapshot_download; "
                f"snapshot_download({repo!r}, local_dir=r{str(target)!r})")
        steps.append(f'{python} -c "{code}"')
    steps.append("# 装好后重启桌宠应用；设置页可点「试听」自检")
    return steps