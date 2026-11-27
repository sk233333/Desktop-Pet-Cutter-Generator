#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""表情中间帧（表达式中段过渡）的纯逻辑：插值 → PNG bytes → manifest 补丁。

只做数据：``files`` + ``items/<i>/expr_frames`` 补丁，统一交给
``upgrade_core.commit_changes()`` 落盘。Qt / 对话框不在这里。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

try:
    from .completers.base import ChangeSet, encode_png, guard_paths
    from .frame_redraw import (MAX_FRAMES, MAX_HOLD_MS, MIN_HOLD_MS,
                               frame_budget_ok, interleave)
except ImportError:                 # 直接以脚本 / 平铺 sys.path 运行时
    from completers.base import ChangeSet, encode_png, guard_paths
    from frame_redraw import (MAX_FRAMES, MAX_HOLD_MS, MIN_HOLD_MS,
                              frame_budget_ok, interleave)

COMPLETER_ID = "expr_frames"


def _rgba(value) -> np.ndarray:
    arr = np.asarray(value)
    if arr.ndim != 3 or arr.shape[2] != 4:
        raise ValueError("中间帧必须是 RGBA 图像")
    return arr.astype(np.uint8, copy=False)


def build_expr_changeset(*, sku: str, stem: str, state: str, item_index: int,
                         item: dict, start, end, count: int,
                         hold_ms: int) -> tuple[ChangeSet, dict]:
    """生成 ``<stem>_<state>_fN.png`` 并返回 (ChangeSet, 新 slot)。

    ``count`` 夹在 2~8；``hold_ms`` 夹在 16~2000。只改该 state 的帧，
    其它 state / 字段原样保留。
    """
    count = max(2, min(MAX_FRAMES, int(count)))
    hold_ms = max(MIN_HOLD_MS, min(MAX_HOLD_MS, int(hold_ms)))
    frames = interleave(_rgba(start), _rgba(end), count)
    if not frame_budget_ok(frames):
        raise ValueError("中间帧总大小超出预算，请减少帧数或缩小图片")
    files: dict[str, bytes] = {}
    rows: list[dict] = []
    for i, frame in enumerate(frames):
        name = f"{stem}_{state}_f{i}.png"
        # cv2.imencode 按 BGRA 解释通道，落盘前显式换序
        files[name] = encode_png(cv2.cvtColor(frame, cv2.COLOR_RGBA2BGRA))
        rows.append({"file": name, "hold_ms": hold_ms})
    slot = dict(item.get("expr_frames") or {})
    slot[state] = rows
    guard_paths(Path("."), files)
    changeset = ChangeSet(
        sku=sku, completer=COMPLETER_ID, candidate_id=COMPLETER_ID,
        files=files,
        manifest_patch={f"items/{int(item_index)}/expr_frames": slot},
        notes=f"表情中间帧：{state} × {count} 帧，每帧 {hold_ms}ms",
        meta={"stem": stem, "state": state, "item_index": int(item_index)},
    )
    return changeset, slot
