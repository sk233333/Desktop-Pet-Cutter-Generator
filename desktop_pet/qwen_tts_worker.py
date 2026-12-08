#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Qwen3-TTS 常驻合成子进程（必须用隔离 venv 的 python 启动）。

之所以拆成子进程：``qwen-tts`` 锁 ``transformers==4.57.3``，而主程序所在的
用户环境是更新的 transformers；直接装进去会互相降级。这里用独立 venv 跑模型，
主程序只通过 stdin/stdout 的 JSON 行协议调用，互不污染。

协议（每行一个 JSON）：
    请求 {"cmd": "ping"}
    请求 {"cmd": "info"}
    请求 {"cmd": "warm", "mode": "custom"|"clone"}
    请求 {"cmd": "speak", "text": "...", "mode": "custom"|"clone",
          "speaker": "Vivian", "language": "Chinese", "rate": 1.0,
          "pitch": 0.0, "volume": 1.0,
          "ref_audio": "/abs/a.wav", "ref_text": "参考文本"}
    请求 {"cmd": "quit"}
    响应 {"ok": true, ...} / {"ok": false, "error": "..."}

模型只在第一次用到时加载；Base（克隆）与 CustomVoice（内置音色）分别懒加载。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

# stdout 只留给协议；库里的 print / tqdm 全部改走 stderr，避免污染 JSON
_PROTO = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
os.dup2(2, 1)
sys.stdout = sys.stderr

MODELS = Path(os.environ.get(
    "DESKTOP_PET_QWEN_TTS_MODELS",
    Path.home() / ".local" / "share" / "desktop_pet" / "models")).expanduser()
BASE_DIR = MODELS / "Qwen3-TTS-12Hz-0.6B-Base"
CUSTOM_DIR = MODELS / "Qwen3-TTS-12Hz-0.6B-CustomVoice"

_MODELS: dict[str, object] = {}


def _device() -> str:
    explicit = os.environ.get("DESKTOP_PET_QWEN_DEVICE", "").strip()
    if explicit:
        return explicit
    try:
        import torch
    except Exception:                  # noqa: BLE001 —— 没 torch 只能 CPU
        return "cpu"
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def _load(kind: str):
    """kind: base / custom；首次调用加载并常驻。"""
    model = _MODELS.get(kind)
    if model is not None:
        return model
    import torch
    from qwen_tts import Qwen3TTSModel

    path = BASE_DIR if kind == "base" else CUSTOM_DIR
    if not (path / "config.json").is_file():
        raise RuntimeError(f"模型未下载：{path}")
    device = _device()
    dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
    model = Qwen3TTSModel.from_pretrained(
        str(path), device_map=device, dtype=dtype)
    _MODELS[kind] = model
    return model


def _apply_rate(audio, rate: float):
    """按语速做线性重采样；0.85–1.10 的窄范围内够用且零额外依赖。"""
    import numpy as np
    if not rate or abs(rate - 1.0) < 0.01:
        return audio
    n = max(1, int(round(len(audio) / rate)))
    x_old = np.linspace(0.0, 1.0, len(audio), endpoint=False)
    x_new = np.linspace(0.0, 1.0, n, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


def _apply_pitch(audio, sr: int, semitones: float):
    """按半音移调，时长不变；缺 librosa 时原样返回（不让音高拖垮整句）。"""
    if not semitones or abs(semitones) < 0.05:
        return audio
    try:
        import librosa
        import numpy as np
        return librosa.effects.pitch_shift(
            audio, sr=int(sr), n_steps=float(semitones)).astype(np.float32)
    except Exception:                  # noqa: BLE001 —— 尽力而为的可选增强
        return audio


def _apply_volume(audio, volume: float):
    """线性增益；越界由写盘前 clip 兜底。"""
    import numpy as np
    if not volume or abs(volume - 1.0) < 0.01:
        return audio
    return (np.asarray(audio, dtype=np.float32) * float(volume)).astype(np.float32)


def _concat(wavs):
    import numpy as np
    parts = [np.asarray(wav, dtype=np.float32).reshape(-1) for wav in wavs]
    if not parts:
        raise RuntimeError("模型没有返回音频")
    return parts[0] if len(parts) == 1 else np.concatenate(parts)


def _speak(req: dict) -> dict:
    import numpy as np
    import soundfile as sf

    text = str(req.get("text") or "").strip()
    if not text:
        raise ValueError("待合成文本为空")
    mode = str(req.get("mode") or "custom").strip().lower()
    language = str(req.get("language") or "Chinese").strip() or "Chinese"
    rate = max(0.85, min(1.10, float(req.get("rate") or 1.0)))
    pitch = max(-12.0, min(12.0, float(req.get("pitch") or 0.0)))
    volume = max(0.5, min(1.5, float(req.get("volume") or 1.0)))

    if mode == "clone":
        model = _load("base")
        ref_audio = str(req.get("ref_audio") or "").strip()
        if not ref_audio or not Path(ref_audio).is_file():
            raise RuntimeError("参考音频不存在，请重新选择 .wav")
        ref_text = str(req.get("ref_text") or "").strip()
        if ref_text:
            wavs, sr = model.generate_voice_clone(
                text=text, language=language,
                ref_audio=ref_audio, ref_text=ref_text)
        else:                          # 只给音色嵌入，不需要参考文本
            wavs, sr = model.generate_voice_clone(
                text=text, language=language,
                ref_audio=ref_audio, x_vector_only_mode=True)
    else:
        model = _load("custom")
        speaker = str(req.get("speaker") or "").strip()
        if not speaker:
            raise RuntimeError("没有选择内置音色")
        wavs, sr = model.generate_custom_voice(
            text=text, speaker=speaker, language=language)

    audio = _apply_rate(_concat(wavs), rate)
    audio = _apply_pitch(audio, sr, pitch)
    audio = _apply_volume(audio, volume)
    fd, path = tempfile.mkstemp(prefix="pet_qwen_", suffix=".wav")
    os.close(fd)
    sf.write(path, np.clip(audio, -1.0, 1.0), int(sr), subtype="PCM_16")
    return {"ok": True, "wav": path, "sr": int(sr),
            "seconds": round(len(audio) / float(sr), 2)}


def _info() -> dict:
    out: dict = {}
    for kind in ("base", "custom"):
        try:
            model = _load(kind)
            out[kind] = {
                "speakers": model.get_supported_speakers(),
                "languages": model.get_supported_languages(),
            }
        except Exception as exc:       # noqa: BLE001 —— 报告而不是崩掉
            out[kind] = {"error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "models": out, "device": _device()}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError as exc:
            resp = {"ok": False, "error": f"请求不是合法 JSON：{exc}"}
        else:
            cmd = str(req.get("cmd") or "")
            try:
                if cmd == "ping":
                    resp = {"ok": True, "loaded": sorted(_MODELS),
                            "device": _device()}
                elif cmd == "info":
                    resp = _info()
                elif cmd == "warm":
                    # 只加载模型、不出声：召唤桌宠时提前备好，第一条回话不等加载
                    kind = ("base" if str(req.get("mode") or "custom")
                            .strip().lower() == "clone" else "custom")
                    _load(kind)
                    resp = {"ok": True, "loaded": sorted(_MODELS),
                            "device": _device()}
                elif cmd == "speak":
                    resp = _speak(req)
                elif cmd == "quit":
                    _PROTO.write(json.dumps({"ok": True}) + "\n")
                    return 0
                else:
                    resp = {"ok": False, "error": f"未知命令：{cmd}"}
            except Exception as exc:   # noqa: BLE001 —— 单条失败不影响后续
                traceback.print_exc()
                resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        _PROTO.write(json.dumps(resp, ensure_ascii=False) + "\n")
        _PROTO.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
