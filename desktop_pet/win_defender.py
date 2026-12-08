#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Windows Defender 排除项：把模型、语音运行时和程序目录加入白名单。

首次加载语音时 Defender 会实时扫描上千个 dll / pyd 和数 GB 权重，
在 Windows 上常常要等几十秒。把相关目录排除后可以明显缩短加载时间。
本模块零 Qt，只在 Windows 上有实际动作。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

try:
    from .tts_adapter import _data_home
except ImportError:            # 平铺 sys.path
    from tts_adapter import _data_home

WINDOWS = "win32"


def exclusion_paths() -> list[Path]:
    """要排除的目录：数据目录（venv + 模型 + 工具）与冻结包安装目录。"""
    paths = [_data_home().expanduser()]
    if getattr(sys, "frozen", False):
        paths.append(Path(sys.executable).resolve().parent)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        text = str(path)
        if text not in seen:
            seen.add(text)
            unique.append(path)
    return unique


def script(paths: list[Path] | None = None) -> str:
    """拼出给 PowerShell 执行的一条命令（多个目录用分号连接）。"""
    targets = exclusion_paths() if paths is None else list(paths)
    return "; ".join(
        f"Add-MpPreference -ExclusionPath '{path}'" for path in targets)


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:          # noqa: BLE001 —— 取不到就按普通权限处理
        return False


def apply(paths: list[Path] | None = None) -> tuple[bool, str]:
    """添加排除项；未提权时弹 UAC。返回 (是否已提交, 给用户看的说明)。"""
    if sys.platform != WINDOWS:
        return False, "只有 Windows 需要设置 Defender 排除项。"
    command = script(paths)
    if _is_admin():
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive",
                 "-Command", command],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            return False, f"调用 PowerShell 失败：{exc}"
        if proc.returncode == 0:
            return True, "已把数据目录加入 Defender 排除项。"
        detail = (proc.stderr or proc.stdout or "").strip()
        return False, detail or f"PowerShell 退出码 {proc.returncode}"
    try:
        import ctypes
        code = ctypes.windll.shell32.ShellExecuteW(  # type: ignore[attr-defined]
            None, "runas", "powershell.exe",
            f'-NoProfile -NonInteractive -Command "{command}"', None, 0)
    except Exception as exc:   # noqa: BLE001
        return False, f"无法弹出管理员授权窗口：{exc}"
    if code > 32:
        return True, "已在 UAC 窗口提交，点「是」后生效。"
    if code == 5:              # SE_ERR_ACCESSDENIED：用户取消了 UAC
        return False, "已取消管理员授权，排除项未添加。"
    return False, f"管理员授权失败（代码 {code}）。"