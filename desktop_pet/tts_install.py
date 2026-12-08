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
import re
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
MODEL_NAMES = {
    "base": "Qwen3-TTS-12Hz-0.6B-Base",
    "custom": "Qwen3-TTS-12Hz-0.6B-CustomVoice",
}
MODELS = (
    ("Qwen/Qwen3-TTS-12Hz-0.6B-Base", MODEL_NAMES["base"]),
    ("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", MODEL_NAMES["custom"]),
)
# 可单独勾选的安装部件：运行时 / 两个模型；全选即传统的一键安装
PARTS = ("runtime", "base", "custom")
SIZE_HINT = ("首次安装需下载约 3–5 GB（独立运行时、PyTorch 和两个语音模型），"
             "请预留约 10 GB 磁盘空间。")
_DEPS = ("qwen-tts", "soundfile", "modelscope")
# pypi.org 在国内经常超时，按顺序尝试镜像，最后一个兜底官方源
PIP_INDEXES = (
    ("清华镜像", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里云镜像", "https://mirrors.aliyun.com/pypi/simple"),
    ("PyPI 官方源", "https://pypi.org/simple"),
)
_DEPS_ENV = {"UV_HTTP_TIMEOUT": "120", "PIP_DEFAULT_TIMEOUT": "120"}
# GPU 加速：按驱动支持的 CUDA 版本从高到低挑 PyTorch 官方源
CUDA_INDEXES = (
    ("cu128", (12, 8), "https://download.pytorch.org/whl/cu128"),
    ("cu126", (12, 6), "https://download.pytorch.org/whl/cu126"),
    ("cu124", (12, 4), "https://download.pytorch.org/whl/cu124"),
)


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


def deps_marker() -> Path:
    """依赖装完后的标记；没有它时用 probe_qwen 兼容旧版安装。"""
    return venv_dir() / ".deps-ok"


def model_dir(kind: str) -> Path:
    return tts_adapter.models_root() / MODEL_NAMES[kind]


def model_ready(kind: str) -> bool:
    return (model_dir(kind) / "config.json").is_file()


def runtime_ready() -> bool:
    """venv 与依赖是否可用：新装看标记，旧装靠 probe_qwen 兼容。"""
    if not tts_adapter.venv_python().is_file():
        return False
    return deps_marker().is_file() or tts_adapter.probe_qwen()


def probe_parts() -> dict[str, bool]:
    """一键检测：只查本地文件，不联网、不加载模型。"""
    return {"runtime": runtime_ready(),
            "base": model_ready("base"),
            "custom": model_ready("custom")}


def _site_packages() -> Path | None:
    """venv 里装了 torch 的 site-packages 目录。"""
    root = venv_dir()
    for pattern in ("Lib/site-packages", "lib/python*/site-packages"):
        for candidate in sorted(root.glob(pattern)):
            if (candidate / "torch").is_dir():
                return candidate
    return None


def cuda_marker() -> Path:
    """CUDA 版 torch 装好并验证通过后的标记；不依赖 torch 内部文件格式。"""
    return venv_dir() / ".cuda-ok"


def gpu_ready() -> bool:
    """是否已装 CUDA 版 torch；只看文件，不导入 torch（导入要几十秒）。

    新版 torch 的 version.py 不再写 ``cuda = ...``，所以先看安装时写的
    标记，再退回 torch/lib 里的 CUDA 运行库，最后才解析 version.py。
    """
    try:
        if cuda_marker().is_file():
            return True
    except OSError:
        pass
    site = _site_packages()
    if site is None:
        return False
    lib = site / "torch" / "lib"
    if any(lib.glob("torch_cuda*.dll")):
        return True
    try:
        text = (site / "torch" / "version.py").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return False
    match = re.search(r"^cuda\s*=\s*(.+)$", text, re.MULTILINE)
    if not match:
        return False
    value = match.group(1).strip().strip("'\"")
    return value not in ("", "None")


def _nvidia_cuda_version() -> tuple[int, int] | None:
    """从 nvidia-smi 读驱动支持的最高 CUDA 版本；没驱动返回 None。"""
    try:
        out = subprocess.run(
            ["nvidia-smi"], capture_output=True, text=True, timeout=20,
            creationflags=_no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)",
                      (out.stdout or "") + (out.stderr or ""))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def gpu_available() -> bool:
    """是否检测到 NVIDIA 显卡与驱动；没有就不允许下载 GPU 加速。"""
    return _nvidia_cuda_version() is not None


def cuda_available() -> bool:
    """装完后实际验证一次：导入 torch 看显卡是否可用（较慢）。"""
    python = tts_adapter.venv_python()
    if not python.is_file():
        return False
    code = ("import torch; "
            "print('CUDA_AVAILABLE' if torch.cuda.is_available() else 'CPU_ONLY')")
    try:
        out = subprocess.run(
            [str(python), "-c", code], capture_output=True, text=True,
            timeout=300, env=tts_adapter.subprocess_env(),
            creationflags=_no_window())
    except (OSError, subprocess.SubprocessError):
        return False
    return "CUDA_AVAILABLE" in (out.stdout or "")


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


def _run(cmd: list[str], log, cancel, env: dict | None = None,
         cwd: str | None = None) -> None:
    """跑一条外部命令并把输出逐行转给日志；可被 cancel 终止。"""
    log("$ " + " ".join(cmd))
    merged = tts_adapter.subprocess_env()
    merged.setdefault("PYTHONIOENCODING", "utf-8")
    merged.setdefault("PYTHONUTF8", "1")
    if env:
        merged.update(env)
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", bufsize=1, env=merged, cwd=cwd,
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
        base = [str(uv), "pip", "install", "--python", python[0], "-U"]
    else:
        base = python + ["-m", "pip", "install", "-U", "pip", "wheel"]
    last: Exception | None = None
    for name, index in PIP_INDEXES:
        log(f"使用{name}：{index}")
        try:
            _run(base + ["--index-url", index, *_DEPS], log, cancel,
                 env=_DEPS_ENV)
        except InstallCancelled:
            raise
        except RuntimeError as exc:
            last = exc
            log(f"{name}不可用（{exc}），换下一个源重试。")
            continue
        return
    raise RuntimeError(f"语音依赖安装失败：{last}")


def _install_cuda_torch(python: list[str], uv: Path | None, log, cancel) -> None:
    """按驱动支持的 CUDA 版本装 GPU 版 torch/torchaudio（约 2.5 GB）。"""
    version = _nvidia_cuda_version()
    if version is None:
        raise RuntimeError(
            "没有检测到 NVIDIA 驱动（nvidia-smi 不可用）。"
            "请先安装或更新显卡驱动；只想用 CPU 的话取消勾选「GPU 加速」。")
    log(f"检测到 NVIDIA 驱动，最高支持 CUDA {version[0]}.{version[1]}。")
    candidates = [item for item in CUDA_INDEXES if item[1] <= version]
    if not candidates:
        raise RuntimeError(
            f"驱动过旧（CUDA {version[0]}.{version[1]}），"
            "GPU 加速至少需要 CUDA 12.4，请更新 NVIDIA 驱动。")
    if uv is not None:
        base = [str(uv), "pip", "install", "--python", python[0],
                "--force-reinstall"]
    else:
        base = python + ["-m", "pip", "install", "--force-reinstall"]
    last: Exception | None = None
    for name, _needed, index in candidates:
        log(f"安装 CUDA {name} 版 PyTorch（约 2.5 GB，请保持网络与电源连接）…")
        log(f"使用 PyTorch 官方源：{index}")
        log("强制替换已装的 CPU 版 torch（PyPI 上 CPU 版版本号可能更高）。")
        try:
            _run(base + ["--index-url", index, "torch", "torchaudio"],
                 log, cancel, env=_DEPS_ENV)
        except InstallCancelled:
            raise
        except RuntimeError as exc:
            last = exc
            log(f"{name} 源不可用（{exc}），尝试更低的 CUDA 版本。")
            continue
        break
    else:
        raise RuntimeError(f"CUDA 版 PyTorch 安装失败：{last}")
    log("正在验证 GPU 是否可用（首次导入 torch 可能需要几十秒）…")
    marker = cuda_marker()
    if cuda_available():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("ok", encoding="utf-8")
        log("GPU 加速已就绪：召唤桌宠时会自动使用显卡。")
    else:
        try:
            marker.unlink()
        except OSError:
            pass
        log("CUDA 版 PyTorch 已安装，但当前驱动/显卡不可用，"
            "会回退 CPU 推理；请更新 NVIDIA 驱动后重启应用。")


def _download_models(python: list[str], log, cancel,
                     kinds: set[str] | None = None) -> None:
    wanted = set(kinds) if kinds is not None else {"base", "custom"}
    root = tts_adapter.models_root()
    root.mkdir(parents=True, exist_ok=True)
    env = {"MODELSCOPE_CACHE": str(root / ".cache")}
    for repo, name in MODELS:
        kind = "base" if name == MODEL_NAMES["base"] else "custom"
        if kind not in wanted:
            continue
        target = root / name
        if (target / "config.json").is_file():
            log(f"模型已存在：{name}")
            continue
        log(f"正在下载模型 {name}（约 1–2 GB）…")
        code = ("from modelscope import snapshot_download; "
                f"snapshot_download({repo!r}, local_dir={str(target)!r})")
        _run(python + ["-c", code], log, cancel, env=env, cwd=str(root))
        if not (target / "config.json").is_file():
            raise RuntimeError(f"模型下载不完整：{target}")


def install_selected(parts, log=None, cancel=None) -> None:
    """只安装勾选的部件；模型依赖运行时，缺了会自动补上。"""
    log = log or (lambda _line: None)
    cancel = cancel or (lambda: False)
    wanted = {p for p in parts if p in PARTS or p == "gpu"}
    if not wanted:
        raise ValueError("没有选择要安装的部件")
    if "gpu" in wanted and not gpu_ready() and not gpu_available():
        raise RuntimeError(
            "未检测到 NVIDIA 显卡或驱动，无法安装 GPU 加速。"
            "请先安装/更新 NVIDIA 驱动，或取消勾选该选项。")
    models = {p for p in wanted if p in ("base", "custom")}
    pending = {p for p in models if not model_ready(p)}
    if (pending or "gpu" in wanted) and not runtime_ready():
        wanted.add("runtime")
        log("所选部件需要语音运行时，已自动一并安装。")
    log(SIZE_HINT if wanted == set(PARTS)
        else "开始安装所选工具，下载量取决于勾选的部件。")
    python = [str(tts_adapter.venv_python())]
    uv = None
    gpu_done = False
    if "runtime" in wanted:
        if runtime_ready():
            log("语音运行时已就绪，跳过。")
        else:
            python, uv = _create_venv(log, cancel)
            if "gpu" in wanted:
                # 先装 CUDA 版 torch，后面装依赖时就不会再拉 CPU 版
                _install_cuda_torch(python, uv, log, cancel)
                gpu_done = True
            _install_deps(python, uv, log, cancel)
            if gpu_done and not gpu_ready():
                # 依赖里的 -U 可能把 cu128 版 torch 升成镜像上的 CPU 版
                log("依赖安装覆盖了 CUDA 版 torch，正在重新安装 CUDA 版…")
                _install_cuda_torch(python, uv, log, cancel)
            marker = deps_marker()
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok", encoding="utf-8")
            log("语音运行时与依赖已就绪。")
    for kind in sorted(models - pending):
        log(f"模型已存在：{MODEL_NAMES[kind]}")
    if pending:
        _download_models(python, log, cancel, kinds=pending)
    if "gpu" in wanted and not gpu_done:
        if gpu_ready():
            log("GPU 加速已就绪，跳过。")
        else:
            _install_cuda_torch(python, uv, log, cancel)
    if "runtime" in wanted and not runtime_ready():
        raise RuntimeError("运行时自检未通过，请查看上面的日志后重试。")
    for kind in pending:
        if not model_ready(kind):
            raise RuntimeError(f"模型 {MODEL_NAMES[kind]} 下载不完整。")
    log("所选工具已安装完成。")


def install(log=None, cancel=None) -> None:
    """完整安装流程；成功返回 None，失败抛异常，取消抛 InstallCancelled。"""
    install_selected(PARTS, log, cancel)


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