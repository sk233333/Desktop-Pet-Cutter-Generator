#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ffmpeg 一键下载：把静态构建解压到桌宠数据目录，供参考音频转码使用。

只用标准库；优先用系统 PATH 里的 ffmpeg，没有时再下载一份到
``<数据目录>/tools/ffmpeg/bin``。下载过程逐行写日志、可取消。
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:
    from . import tts_install
except ImportError:                    # 平铺 sys.path
    import tts_install

SIZE_HINT = "ffmpeg 静态包约 40–90 MB，装好后可把非 WAV 参考音频转成 24k 单声道。"


def _win() -> bool:
    return sys.platform == "win32"


def ffmpeg_name() -> str:
    return "ffmpeg.exe" if _win() else "ffmpeg"


def tools_dir() -> Path:
    return tts_install.tools_dir() / "ffmpeg"


def install_dir() -> Path:
    return tools_dir() / "bin"


def ffmpeg_bin() -> Path | None:
    """返回可用的 ffmpeg：系统 PATH 优先，其次应用内下载的副本。"""
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)
    local = install_dir() / ffmpeg_name()
    return local if local.is_file() else None


def ffmpeg_ready() -> bool:
    return ffmpeg_bin() is not None


def _asset() -> tuple[str, str]:
    """返回 (下载地址, 本地压缩包后缀)。"""
    machine = (platform.machine() or "").lower()
    arm = machine in ("arm64", "aarch64")
    if _win():
        name = ("ffmpeg-master-latest-winarm64-gpl.zip" if arm
                else "ffmpeg-master-latest-win64-gpl.zip")
        return (f"https://github.com/BtbN/FFmpeg-Builds/releases/download/"
                f"latest/{name}"), ".zip"
    if sys.platform == "darwin":
        return "https://evermeet.cx/ffmpeg/getrelease/zip", ".zip"
    name = ("ffmpeg-release-arm64-static.tar.xz" if arm
            else "ffmpeg-release-amd64-static.tar.xz")
    return (f"https://johnvansickle.com/ffmpeg/releases/{name}"), ".tar.xz"


def _download(url: str, dest: Path, log, cancel) -> None:
    """流式下载，边下边报百分比；取消时抛 InstallCancelled。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="ffmpeg_dl_", suffix=dest.suffix, dir=str(dest.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "DesktopPet-Tools-Installer"})
        with urllib.request.urlopen(request, timeout=60) as resp, \
                open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            step = -5
            while True:
                if cancel():
                    raise tts_install.InstallCancelled("已取消下载")
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    pct = int(done * 100 / total)
                    if pct >= step + 5:
                        step = pct
                        log(f"下载 ffmpeg… {pct}%")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def _extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
        return
    with tarfile.open(archive, "r:xz") as tf:
        try:
            tf.extractall(dest, filter="data")
        except TypeError:              # Python 3.10/3.11 还没有 filter 参数
            tf.extractall(dest)


def install(log=None, cancel=None) -> None:
    """下载并解压 ffmpeg；已可用时直接返回。"""
    log = log or (lambda _line: None)
    cancel = cancel or (lambda: False)
    if ffmpeg_ready():
        log(f"ffmpeg 已可用：{ffmpeg_bin()}")
        return
    url, suffix = _asset()
    log(SIZE_HINT)
    archive = tools_dir() / f"ffmpeg-download{suffix}"
    log(f"正在下载 ffmpeg：{url}")
    _download(url, archive, log, cancel)
    tmp = Path(tempfile.mkdtemp(prefix="ffmpeg_pkg_"))
    try:
        log("正在解压 ffmpeg…")
        _extract(archive, tmp)
        found = next((p for p in tmp.rglob(ffmpeg_name()) if p.is_file()),
                     None)
        if found is None:
            raise RuntimeError("下载的压缩包里没有 ffmpeg 可执行文件")
        target = install_dir() / ffmpeg_name()
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(found, target)
        try:
            os.chmod(target, 0o755)
        except OSError:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        archive.unlink(missing_ok=True)
    if not (install_dir() / ffmpeg_name()).is_file():
        raise RuntimeError("ffmpeg 安装失败")
    log(f"ffmpeg 已就绪：{install_dir() / ffmpeg_name()}")
