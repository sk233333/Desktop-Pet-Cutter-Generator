#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文本引导框选主体（AUTH-02）：默认关闭、零新依赖、零网络、零下载。

两条真实可用路径：

* ``command``：用户自备一个可执行脚本，argv 里用 ``{image}`` / ``{prompt}``
  占位，stdout 输出 JSON 框；
* ``grounding_dino``：用户环境已有 torch / transformers / Pillow 时，才在
  函数内部惰性 import 并加载本地权重；缺依赖时只给清晰错误。

本模块只用标准库，不 import numpy / cv2 / PyQt6 / torch / transformers
（后三者只在函数体内惰性 import）；不发起网络请求、不下载权重、不写盘、
不创建目录。所有子进程调用都是 argv 列表 + ``shell=False``，绝不拼
shell 字符串。配置默认全关：``enabled`` 必须是布尔 ``True`` 才生效。
"""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass

DEFAULT_TIMEOUT_MS = 15000
DEFAULT_SCORE_THRESHOLD = 0.3
DEFAULT_BACKEND = "command"
BACKENDS = ("command", "grounding_dino")

# 读不到图片尺寸时的上界：只夹下界，不误删合法框。
_NO_CLAMP_SIDE = 1 << 30


class TextGuideError(Exception):
    """文本引导框选失败：配置缺失 / 子进程失败 / 缺依赖 / 推理失败。"""


@dataclass(frozen=True)
class TextGuideConfig:
    """文本引导框选的只读配置；从 cfg dict 读取，不写盘。"""

    enabled: bool = False
    backend: str = DEFAULT_BACKEND
    runner: tuple[str, ...] = ()
    prompt: str = ""
    weight_key: str = "grounding_dino"
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    score_threshold: float = DEFAULT_SCORE_THRESHOLD
    device: str = "cpu"

    @classmethod
    def from_dict(cls, raw) -> "TextGuideConfig":
        if isinstance(raw, cls):
            return raw
        data = raw if isinstance(raw, dict) else {}

        def _text(key: str, default: str = "") -> str:
            val = data.get(key)
            return val.strip() if isinstance(val, str) and val.strip() else default

        backend = _text("backend")
        if backend not in BACKENDS:
            backend = DEFAULT_BACKEND

        timeout_ms = data.get("timeout_ms")
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) \
                or timeout_ms <= 0:
            timeout_ms = DEFAULT_TIMEOUT_MS

        try:
            threshold = float(data.get("score_threshold"))
        except (TypeError, ValueError):
            threshold = DEFAULT_SCORE_THRESHOLD
        if not math.isfinite(threshold):
            threshold = DEFAULT_SCORE_THRESHOLD
        threshold = max(0.0, min(1.0, threshold))

        return cls(
            enabled=data.get("enabled") is True,
            backend=backend,
            runner=_runner(data.get("runner")),
            prompt=_text("prompt"),
            weight_key=_text("weight_key", "grounding_dino"),
            timeout_ms=timeout_ms,
            score_threshold=threshold,
            device=_text("device", "cpu"),
        )


def _runner(value) -> tuple[str, ...]:
    """只接受「非空字符串列表」；裸字符串（哪怕带空格）一律拒绝。"""
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        return ()
    items: list[str] = []
    for part in value:
        if not isinstance(part, str) or not part.strip():
            return ()
        items.append(part.strip())
    return tuple(items)


def text_guide_config(cfg) -> TextGuideConfig:
    """从 ``cfg["cutout"]["text_guide"]`` 取配置；任何形状都容错。"""
    if isinstance(cfg, TextGuideConfig):
        return cfg
    if not isinstance(cfg, dict):
        return TextGuideConfig()
    cutout = cfg.get("cutout")
    if isinstance(cutout, dict) and "text_guide" in cutout:
        return TextGuideConfig.from_dict(cutout.get("text_guide"))
    if "text_guide" in cfg:
        return TextGuideConfig.from_dict(cfg.get("text_guide"))
    if any(key in cfg for key in ("runner", "backend", "score_threshold",
                                  "weight_key")):
        return TextGuideConfig.from_dict(cfg)
    return TextGuideConfig()


def _expand(part: str, image: str, prompt: str) -> str:
    """单次扫描替换占位符，避免替换结果里再被二次展开。"""
    out: list[str] = []
    i = 0
    while i < len(part):
        if part.startswith("{image}", i):
            out.append(image)
            i += len("{image}")
        elif part.startswith("{prompt}", i):
            out.append(prompt)
            i += len("{prompt}")
        else:
            out.append(part[i])
            i += 1
    return "".join(out)


def build_argv(cfg, image_path, prompt) -> list[str]:
    """把 runner 展开成 argv 列表；没有占位时在末尾追加图片与文本。"""
    conf = text_guide_config(cfg)
    image = image_path.strip() if isinstance(image_path, str) else ""
    text = prompt.strip() if isinstance(prompt, str) else ""
    if not image:
        raise TextGuideError("图片路径不能为空")
    if not text:
        raise TextGuideError("文本提示不能为空")
    if not conf.runner:
        raise TextGuideError("未配置识别命令（runner）")

    has_placeholder = any("{image}" in part or "{prompt}" in part
                          for part in conf.runner)
    argv = [_expand(part, image, text) for part in conf.runner]
    if not has_placeholder:
        argv.extend([image, text])
    return [str(part) for part in argv]


def _num(value) -> float | None:
    """有限数值才算数；bool、NaN、无穷与非数值一律返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        val = float(value)
    else:
        try:
            val = float(value)
        except (TypeError, ValueError):
            return None
    return val if math.isfinite(val) else None


def _box_fields(item) -> tuple[float, float, float, float, float] | None:
    if isinstance(item, dict):
        vals = [_num(item.get(key)) for key in ("x1", "y1", "x2", "y2")]
        score = _num(item.get("score", 1.0))
    elif isinstance(item, (list, tuple)):
        if len(item) < 4:
            return None
        vals = [_num(item[0]), _num(item[1]), _num(item[2]), _num(item[3])]
        score = _num(item[4]) if len(item) > 4 else 1.0
    else:
        return None
    if score is None or any(val is None for val in vals):
        return None
    return (vals[0], vals[1], vals[2], vals[3], score)


def parse_boxes(raw, width, height, *, score_threshold=0.0) -> list[dict]:
    """把多种后端输出统一成 ``{"x1","y1","x2","y2","score"}`` 列表。

    接受 ``[{"x1":..}]`` / ``[[x1,y1,x2,y2,score]]`` / ``{"boxes": [...]}``；
    坐标夹到 ``[0,width]×[0,height]``，丢弃 NaN / 非数值 / 零面积 /
    低于阈值的项，并保持原顺序。
    """
    w = _num(width)
    h = _num(height)
    if w is None or h is None or w <= 0 or h <= 0:
        return []

    threshold = _num(score_threshold)
    threshold = 0.0 if threshold is None else max(0.0, min(1.0, threshold))

    items = raw.get("boxes") if isinstance(raw, dict) else raw
    if not isinstance(items, (list, tuple)):
        return []

    boxes: list[dict] = []
    for item in items:
        fields = _box_fields(item)
        if fields is None:
            continue
        x1, y1, x2, y2, score = fields
        if score < threshold:
            continue
        x1 = min(max(x1, 0.0), w)
        y1 = min(max(y1, 0.0), h)
        x2 = min(max(x2, 0.0), w)
        y2 = min(max(y2, 0.0), h)
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            continue
        boxes.append({"x1": int(round(x1)), "y1": int(round(y1)),
                      "x2": int(round(x2)), "y2": int(round(y2)),
                      "score": max(0.0, min(1.0, float(score)))})
    return boxes


def pick_box(boxes) -> dict | None:
    """返回 score 最高的一条；空列表或没有合法项时返回 None。"""
    if not isinstance(boxes, (list, tuple)) or not boxes:
        return None
    best: dict | None = None
    best_score = -math.inf
    for item in boxes:
        if not isinstance(item, dict):
            continue
        score = _num(item.get("score"))
        if score is None:
            continue
        if score > best_score:
            best_score = score
            best = item
    return best


def _image_size(image_path) -> tuple[int, int]:
    """只读文件头猜宽高（PNG / GIF / BMP / JPEG）；失败返回 ``(0, 0)``。"""
    try:
        with open(image_path, "rb") as fh:
            head = fh.read(26)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24:
                return (int.from_bytes(head[16:20], "big"),
                        int.from_bytes(head[20:24], "big"))
            if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
                return (int.from_bytes(head[6:8], "little"),
                        int.from_bytes(head[8:10], "little"))
            if head.startswith(b"BM") and len(head) >= 26:
                w = int.from_bytes(head[18:22], "little", signed=True)
                h = int.from_bytes(head[22:26], "little", signed=True)
                return (abs(w), abs(h))

            fh.seek(0)
            if fh.read(2) != b"\xff\xd8":
                return (0, 0)
            while True:
                marker = fh.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return (0, 0)
                code = marker[1]
                if code == 0xD9:
                    return (0, 0)
                if code == 0xD8 or 0xD0 <= code <= 0xD7:
                    continue
                seg = fh.read(2)
                if len(seg) < 2:
                    return (0, 0)
                size = int.from_bytes(seg, "big")
                if size < 2:
                    return (0, 0)
                if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                    data = fh.read(5)
                    if len(data) < 5:
                        return (0, 0)
                    return (int.from_bytes(data[3:5], "big"),
                            int.from_bytes(data[1:3], "big"))
                fh.seek(size - 2, 1)
    except OSError:
        return (0, 0)


def _resolve_size(size, image_path) -> tuple[int, int]:
    if isinstance(size, (list, tuple)) and len(size) >= 2:
        w = _num(size[0])
        h = _num(size[1])
        if w is not None and h is not None and w > 0 and h > 0:
            return int(w), int(h)
    return _image_size(image_path)


class CommandBackend:
    """本地命令后端：只运行用户自备的 argv 列表，shell 永远关闭。"""

    def detect(self, image_path, prompt, cfg, *, size=None) -> list[dict]:
        conf = text_guide_config(cfg)
        argv = build_argv(conf, image_path, prompt)
        timeout = max(0.001, float(conf.timeout_ms) / 1000.0)
        try:
            proc = subprocess.run(argv, capture_output=True, text=True,
                                  timeout=timeout, shell=False)
        except subprocess.TimeoutExpired as exc:
            raise TextGuideError("识别命令超时") from exc
        except OSError as exc:
            raise TextGuideError("识别命令无法启动（请检查 runner）") from exc

        if proc.returncode != 0:
            # 只回传退出码：不回显 argv / 路径，避免泄漏用户目录。
            raise TextGuideError(
                f"识别命令执行失败（退出码 {proc.returncode}）")
        try:
            raw = json.loads(proc.stdout or "")
        except (TypeError, ValueError) as exc:
            raise TextGuideError("识别命令输出不是合法 JSON") from exc

        width, height = _resolve_size(size, image_path)
        if width <= 0 or height <= 0:
            width = height = _NO_CLAMP_SIDE
        return parse_boxes(raw, width, height,
                           score_threshold=conf.score_threshold)


def _resolve_weight(cfg, key):
    """延迟导入 weights，避免包 / 脚本两种运行方式下的导入差异。"""
    try:
        from weights import resolve_weight
    except ImportError:  # pragma: no cover - 作为包导入时
        from .weights import resolve_weight
    if isinstance(cfg, dict):
        return resolve_weight(cfg, key)
    return resolve_weight({}, key)


def _weight_path(cfg, key) -> str:
    """解析出的本地权重路径；缺失返回空字符串。"""
    path = _resolve_weight(cfg, key)
    return str(path) if path is not None else ""


class GroundingDinoBackend:
    """可选的惰性 GroundingDINO 后端；缺依赖只报错，不自动安装/下载。"""

    def detect(self, image_path, prompt, cfg, *, size=None) -> list[dict]:
        conf = text_guide_config(cfg)
        # 先惰性试探依赖：缺任何一个都统一给清晰错误，不触发 pip / 下载。
        try:
            import torch
            from PIL import Image
            from transformers import (AutoModelForZeroShotObjectDetection,
                                      AutoProcessor)
        except ImportError as exc:
            raise TextGuideError(
                "未安装 GroundingDINO 运行环境（需要 torch / transformers / "
                "Pillow）；本功能不会自动安装或下载模型") from exc

        weight = _weight_path(cfg, conf.weight_key)
        if not weight:
            raise TextGuideError(
                "未找到本地 GroundingDINO 权重，请用 weights 配置或环境变量指定")

        text = (prompt or conf.prompt or "").strip()
        if not text:
            raise TextGuideError("未提供文本提示")

        device = conf.device or "cpu"
        try:
            # local_files_only=True：只吃本地权重，绝不联网。
            processor = AutoProcessor.from_pretrained(
                weight, local_files_only=True)
            model = AutoModelForZeroShotObjectDetection.from_pretrained(
                weight, local_files_only=True)
            model.to(device)
            model.eval()

            image = Image.open(image_path).convert("RGB")
            inputs = processor(images=image, text=text, return_tensors="pt")
            inputs = {key: (val.to(device) if hasattr(val, "to") else val)
                      for key, val in inputs.items()}
            with torch.no_grad():
                outputs = model(**inputs)
            # GroundingDINO 的框是像素 xyxy；把结果整理成 parse_boxes 的输入。
            result = processor.post_process_grounded_object_detection(
                outputs, inputs["input_ids"],
                threshold=float(conf.score_threshold),
                target_sizes=[(image.height, image.width)])[0]
        except TextGuideError:
            raise
        except Exception as exc:
            raise TextGuideError(
                f"GroundingDINO 推理失败（{type(exc).__name__}）") from exc

        raw_boxes: list[list[float]] = []
        for box, score in zip(result.get("boxes", []),
                              result.get("scores", [])):
            try:
                x1, y1, x2, y2 = [float(val) for val in box.tolist()[:4]]
                raw_boxes.append([x1, y1, x2, y2, float(score)])
            except (AttributeError, TypeError, ValueError):
                continue
        return parse_boxes(raw_boxes, image.width, image.height,
                           score_threshold=conf.score_threshold)


def _new_backend(name: str):
    if name == "grounding_dino":
        return GroundingDinoBackend()
    return CommandBackend()


def _is_ready(name: str, cfg, conf: TextGuideConfig) -> bool:
    if name == "grounding_dino":
        return bool(_weight_path(cfg, conf.weight_key))
    return bool(conf.runner)


def _call_detect(runner, image_path, text, backend_cfg, size):
    # 只有内置后端认 size；注入的后端按公开签名三参数调用。
    if size is not None and isinstance(
            runner, (CommandBackend, GroundingDinoBackend)):
        return runner.detect(image_path, text, backend_cfg, size=size)
    return runner.detect(image_path, text, backend_cfg)


def detect_boxes(cfg, image_path, prompt=None, *, backend=None,
                 size=None) -> dict:
    """统一入口：默认关闭；未就绪返回 not_ready；后端错误不外抛。"""
    conf = text_guide_config(cfg)
    if conf.enabled is not True:
        return {"detected": False, "reason": "disabled", "boxes": []}

    injected = False
    if isinstance(backend, str):
        name = backend.strip()
        if name not in BACKENDS:
            name = DEFAULT_BACKEND
        runner = _new_backend(name)
    elif backend is not None:
        name, runner, injected = None, backend, True
    else:
        name, runner = conf.backend, _new_backend(conf.backend)

    if not injected and not _is_ready(name, cfg, conf):
        return {"detected": False, "reason": "not_ready", "boxes": []}

    text = conf.prompt if prompt is None else prompt
    text = text if isinstance(text, str) else ""
    backend_cfg = cfg if isinstance(cfg, dict) else conf

    try:
        boxes = _call_detect(runner, image_path, text, backend_cfg, size)
    except Exception:
        return {"detected": False, "reason": "backend_failed", "boxes": []}

    boxes = boxes if isinstance(boxes, list) else []
    return {"detected": True, "reason": "ok", "boxes": boxes,
            "best": pick_box(boxes)}
