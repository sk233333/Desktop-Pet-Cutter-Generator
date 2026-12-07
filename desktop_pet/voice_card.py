#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 SKU 的音档：用户自备 JSON → 白名单校验 → 闭集 clamp。

落点 ``~/.config/desktop_pet/voice/<sku>.json``。默认只读；唯一的写入入口是
``save_voice_card()``，只在用户于桌宠空间点「保存」时调用，不联网、不改
manifest / schema / 词表 / arbiter。

音色引擎是 Qwen3-TTS：
  * ``custom``：用 CustomVoice 的 9 个内置音色（Vivian / Serena / …）；
  * ``clone``：用 Base + 参考音频（可带参考文本）做零样本克隆，参考音频由
    ``save_voice_card()`` 复制进配置目录并记录真实 sha256。

缺 ``license`` / ``source`` / ``sha256`` 任一字段拒绝加载；未知字段直接丢弃，
越界的 ``rate / pitch / volume / stability`` 夹到闭集范围。本模块零 Qt、零第三方依赖。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import wave
from pathlib import Path

SPEC = "desktop_pet_voice"
SPEC_VERSION = "1.0"
SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SPEAKER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

GENDERS = ("male", "female", "neutral")
DEFAULT_GENDER = "neutral"
ENGINES = ("qwen3tts", "cloud", "espeak")
DEFAULT_ENGINE = "qwen3tts"
MODES = ("custom", "clone")
DEFAULT_MODE = "custom"

# 闭集范围：越界一律 clamp，不拒绝整张卡（三件套缺失才拒载）
RATE_RANGE = (0.85, 1.10)
PITCH_RANGE = (-12.0, 12.0)
VOLUME_RANGE = (0.5, 1.5)
STABILITY_RANGE = (0.0, 1.0)

# 池容量与单场席位数是两套上限，互不合并
POOL_LIMIT = 12
SEAT_MIN = 1
SEAT_MAX = 12
# 5 个内置场景：单 / 双 / 三 / 六 / 十二 人
SCENES = (
    ("single", "单人", 1),
    ("duo", "双人", 2),
    ("trio", "三人", 3),
    ("six", "六人", 6),
    ("twelve", "十二人", 12),
)

# Qwen3-TTS CustomVoice 的 9 个内置音色；原生语言用于选默认语言
BUILTIN_VOICES = (
    ("Vivian", "Vivian · 明亮女声（中文）"),
    ("Serena", "Serena · 温柔女声（中文）"),
    ("Uncle_Fu", "Uncle_Fu · 醇厚男声（中文）"),
    ("Dylan", "Dylan · 京腔男声（中文）"),
    ("Eric", "Eric · 成都男声（川话）"),
    ("Ryan", "Ryan · 节奏男声（英语）"),
    ("Aiden", "Aiden · 阳光男声（英语）"),
    ("Ono_Anna", "Ono_Anna · 活泼女声（日语）"),
    ("Sohee", "Sohee · 温暖女声（韩语）"),
)
DEFAULT_SPEAKER = BUILTIN_VOICES[0][0]

_SPEAKER_INFO = {
    "Vivian": ("female", "Chinese"),
    "Serena": ("female", "Chinese"),
    "Uncle_Fu": ("male", "Chinese"),
    "Dylan": ("male", "Chinese"),
    "Eric": ("male", "Chinese"),
    "Ryan": ("male", "English"),
    "Aiden": ("male", "English"),
    "Ono_Anna": ("female", "Japanese"),
    "Sohee": ("female", "Korean"),
}
SPEAKER_SET = set(_SPEAKER_INFO)

# Qwen3-TTS 支持的 10 种语言（名称即模型参数）
QWEN_LANGS = (
    ("Chinese", "中文"),
    ("English", "英语"),
    ("Japanese", "日语"),
    ("Korean", "韩语"),
    ("German", "德语"),
    ("French", "法语"),
    ("Russian", "俄语"),
    ("Portuguese", "葡萄牙语"),
    ("Spanish", "西班牙语"),
    ("Italian", "意大利语"),
)
LANG_SET = {name for name, _label in QWEN_LANGS}
DEFAULT_LANG = "Chinese"
# 兼容旧引用：以前这里叫 LANG_CODES，现在值就是模型语言名
LANG_CODES = QWEN_LANGS

PROMPT_MIN = 40
PROMPT_MAX = 80
MAX_PROMPT = 120
MAX_SOURCE = 300
MAX_HASH = 128
MAX_REF_TEXT = 500

# 音档按「SKU + 形象 stem」隔离：文件名 ``<sku>__<safe_stem>.json``。
# 旧版只有 ``<sku>.json``，仍然可读；同一 SKU 下多只形象不再互相覆盖。
KEY_SEP = "__"
MAX_STEM = 32
STEM_CLEAN_RE = re.compile(r"[^A-Za-z0-9_.-]")

# 克隆参考音频：过短克隆不稳，过长拖慢合成；预处理后按区间校验。
REF_MIN_SECONDS = 2.0
REF_MAX_SECONDS = 30.0

REQUIRED_FIELDS = ("license", "source", "sha256")
FIELD_KEYS = {
    "spec", "spec_version", "sku", "stem", "gender", "engine", "mode",
    "speaker_id", "ref_audio", "ref_text", "lang", "prosody", "voice_prompt",
    "license", "source", "sha256", "reference_consent",
}
PROSODY_KEYS = {"rate", "pitch", "volume", "stability"}

# 六槽位描述不点名真人 / 明星；这是封闭样例表，不做人脸识别
PUBLIC_FIGURES = (
    "郭德纲", "于谦", "赵本山", "周杰伦", "刘德华", "王菲", "邓紫棋",
    "杨幂", "吴彦祖", "林志玲", "周迅", "汤唯", "成龙", "李连杰",
    "Taylor Swift", "Scarlett Johansson", "Morgan Freeman",
)

WARN_DEDUP: set[str] = set()


def default_root() -> Path:
    return Path.home() / ".config" / "desktop_pet" / "voice"


def scene_seats(scene_id) -> int:
    """按场景 ID 取席位数；未知场景回落到双人。"""
    key = str(scene_id or "")
    for sid, _name, seats in SCENES:
        if sid == key:
            return seats
    return 2


def scene_label(scene_id) -> str:
    key = str(scene_id or "")
    for sid, name, seats in SCENES:
        if sid == key:
            return f"{name} · {seats} 席"
    return "双人 · 2 席"


def valid_sku(sku) -> bool:
    return isinstance(sku, str) and bool(SKU_RE.fullmatch(sku))


def safe_stem(stem) -> str:
    """形象 stem 只留安全字符；空串表示「这张卡属于整个 SKU」。"""
    text = _as_text(stem)
    if not text:
        return ""
    return STEM_CLEAN_RE.sub("_", text)[:MAX_STEM] or ""


def card_key(card) -> str:
    """音档对应到「某只形象」：``sku::stem``；SKU 级音档返回 ``sku``。"""
    if not isinstance(card, dict):
        return ""
    sku = _as_text(card.get("sku"))
    stem = safe_stem(card.get("stem"))
    return f"{sku}::{stem}" if sku and stem else sku


def voice_path(sku, path=None, stem="") -> Path | None:
    """sku 非法时返回 None；文件名只由校验过的 sku 与安全化 stem 决定。"""
    if not valid_sku(sku):
        return None
    if path:
        return Path(path)
    safe = safe_stem(stem)
    name = f"{sku}{KEY_SEP}{safe}.json" if safe else f"{sku}.json"
    return default_root() / name


def available_langs() -> list[tuple[str, str]]:
    """Qwen3-TTS 十种语言都在同一套权重里，无需额外依赖。"""
    return list(QWEN_LANGS)


def lang_available(name: str) -> bool:
    return name in LANG_SET


def infer_lang(speaker: str) -> str:
    """按内置音色的原生语言推断；未知音色按中文。"""
    _gender, lang = _SPEAKER_INFO.get(str(speaker or ""), (None, DEFAULT_LANG))
    return lang if lang in LANG_SET else DEFAULT_LANG


def _warn(key: str, msg: str) -> None:
    if key in WARN_DEDUP:
        return
    WARN_DEDUP.add(key)
    print(f"[voice] {msg}", file=sys.stderr)


def _as_text(value, limit: int = 0) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text[:limit] if limit else text


def _number(value, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def clamp_prosody(raw) -> dict:
    """把任意输入夹到闭集：rate / pitch / volume / stability；未知键丢弃。"""
    data = raw if isinstance(raw, dict) else {}
    rate = _number(data.get("rate"), 1.0)
    pitch = _number(data.get("pitch"), 0.0)
    volume = _number(data.get("volume"), 1.0)
    stability = _number(data.get("stability"), 0.5)
    rate = max(RATE_RANGE[0], min(RATE_RANGE[1], rate))
    pitch = max(PITCH_RANGE[0], min(PITCH_RANGE[1], pitch))
    volume = max(VOLUME_RANGE[0], min(VOLUME_RANGE[1], volume))
    stability = max(STABILITY_RANGE[0], min(STABILITY_RANGE[1], stability))
    return {
        "rate": round(rate, 3),
        "pitch": round(pitch, 2),
        "volume": round(volume, 3),
        "stability": round(stability, 3),
    }


def _prompt_ok(text: str) -> bool:
    """六槽位描述：长度 40–80 字，且不出现真人 / 明星名。"""
    if not PROMPT_MIN <= len(text) <= PROMPT_MAX:
        return False
    lowered = text.lower()
    return not any(name.lower() in lowered for name in PUBLIC_FIGURES)


def _gender_for(speaker: str) -> str:
    gender, _lang = _SPEAKER_INFO.get(str(speaker or ""),
                                     (DEFAULT_GENDER, DEFAULT_LANG))
    return gender if gender in GENDERS else DEFAULT_GENDER


def normalize_voice(raw, sku, stem="") -> dict | None:
    """校验一张音档；三件套缺失 / 结构不对返回 None，其余按闭集 clamp。

    ``stem`` 为空时按 SKU 级音档处理；同一 SKU 的多只形象用各自的 stem 隔离。
    """
    if not isinstance(raw, dict):
        return None
    if raw.get("spec") != SPEC:
        return None
    version = raw.get("spec_version")
    if not isinstance(version, str) or version.split(".")[0] != "1":
        return None
    if not valid_sku(sku) or str(raw.get("sku") or "") != str(sku):
        return None
    if any(not _as_text(raw.get(key)) for key in REQUIRED_FIELDS):
        return None                    # 许可三件套缺一拒载

    speaker_id = _as_text(raw.get("speaker_id"))
    ref_audio = _as_text(raw.get("ref_audio"))
    ref_text = _as_text(raw.get("ref_text"), MAX_REF_TEXT)
    mode = raw.get("mode")
    if mode not in MODES:
        mode = "clone" if ref_audio else DEFAULT_MODE
    if mode == "clone" and (not ref_audio or not Path(ref_audio).is_absolute()):
        mode = DEFAULT_MODE            # 参考音频路径不合法就退回内置音色
        ref_audio, ref_text = "", ""
    if mode == "clone":
        if not speaker_id:
            speaker_id = re.sub(r"[^A-Za-z0-9_.-]",
                                "_", Path(ref_audio).stem)[:64] or "clone"
    else:
        ref_audio, ref_text = "", ""
        if speaker_id not in SPEAKER_SET:
            speaker_id = DEFAULT_SPEAKER   # 旧音色或拼错的名字退回默认
    if not SPEAKER_RE.fullmatch(speaker_id or ""):
        return None

    prompt = _as_text(raw.get("voice_prompt"), MAX_PROMPT)
    if prompt and not _prompt_ok(prompt):
        return None
    gender = raw.get("gender")
    engine = raw.get("engine")
    lang = _as_text(raw.get("lang"))
    if lang not in LANG_SET:
        lang = infer_lang(speaker_id) if mode == "custom" else DEFAULT_LANG
    stem_value = safe_stem(raw.get("stem")) or safe_stem(stem)
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "sku": str(sku),
        "stem": stem_value,
        "gender": gender if gender in GENDERS else _gender_for(speaker_id),
        "engine": engine if engine in ENGINES else DEFAULT_ENGINE,
        "mode": mode,
        "speaker_id": speaker_id,
        "ref_audio": ref_audio,
        "ref_text": ref_text,
        "lang": lang,
        "prosody": clamp_prosody(raw.get("prosody")),
        "voice_prompt": prompt,
        "license": _as_text(raw.get("license"), 80),
        "source": _as_text(raw.get("source"), MAX_SOURCE),
        "sha256": _as_text(raw.get("sha256"), MAX_HASH),
        "reference_consent": _as_text(raw.get("reference_consent"), 120),
    }


def load_voice_card(sku, path=None, stem="") -> dict | None:
    """读一张音档；缺失 / 坏 JSON / 三件套不全一律返回 None。

    给了 ``stem`` 时先读这只形象自己的卡；没有就回落到同 SKU 的旧音档，
    这样旧配置不用迁移也能继续发声。
    """
    p = voice_path(sku, path, stem)
    if p is None:
        return None
    used_stem = ""
    if path is None and safe_stem(stem):
        if p.is_file():
            used_stem = safe_stem(stem)
        else:
            p = voice_path(sku)
            if p is None:
                return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    card = normalize_voice(raw, sku, used_stem)
    if card is None:
        _warn(f"{sku}:{used_stem}", f"音档不合规，已跳过：{p.name}")
    return card


def load_pool(root=None, limit: int = POOL_LIMIT) -> list[dict]:
    """扫描音档目录，返回最多 ``POOL_LIMIT`` 张有效音档（按文件名排序）。

    SKU 级与形象级音档可以同时存在；每张卡带真实 ``sku`` / ``stem``，
    调用方用 ``card_key()`` 匹配到具体那只形象。
    """
    base = Path(root) if root else default_root()
    try:
        files = sorted(base.glob("*.json"))
    except OSError:
        return []
    out: list[dict] = []
    for p in files:
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        sku = _as_text(raw.get("sku")) or p.stem.split(KEY_SEP)[0]
        card = normalize_voice(raw, sku, raw.get("stem") or "")
        if card is not None:
            out.append(card)
        if len(out) >= max(0, limit):
            break
    return out


_REF_SUFFIXES = (".wav", ".flac", ".mp3", ".m4a", ".ogg")


def _read_wav(path: Path):
    """读 PCM WAV，返回 ``(samples, sr, channels, sampwidth)``；失败抛异常。"""
    import array
    with wave.open(str(path), "rb") as fh:
        channels = fh.getnchannels()
        width = fh.getsampwidth()
        rate = fh.getframerate()
        frames = fh.readframes(fh.getnframes())
    if width != 2:
        raise wave.Error("只处理 16-bit PCM")
    samples = array.array("h")
    samples.frombytes(frames)
    return samples, rate, channels, width


def _to_mono(samples, channels: int):
    """多声道取平均，转单声道。"""
    import array
    if channels <= 1:
        return samples
    mono = array.array("h")
    total = len(samples) // channels
    for i in range(total):
        base = i * channels
        mono.append(int(sum(samples[base:base + channels]) / channels))
    return mono


def _trim_silence(samples, rate: int, floor: int = 120):
    """按 50ms 窗口 RMS 裁掉首尾静音；全静音时原样返回。"""
    if not samples:
        return samples
    window = max(1, int(rate * 0.05))
    peak = max(abs(min(samples)), abs(max(samples)))
    threshold = max(floor, int(peak * 0.03))
    start = end = None
    for begin in range(0, len(samples), window):
        block = samples[begin:begin + window]
        if not block:
            break
        rms = (sum(value * value for value in block) / len(block)) ** 0.5
        if rms >= threshold:
            if start is None:
                start = begin
            end = begin + len(block)
    if start is None or end is None:
        return samples
    return samples[start:end]


def _normalize_peak(samples, target: float = 0.9):
    """峰值归一，避免参考音频过轻或削波；全零原样返回。"""
    if not samples:
        return samples
    peak = max(abs(min(samples)), abs(max(samples)))
    if peak <= 0:
        return samples
    gain = (32767 * target) / peak
    import array
    return array.array("h", (int(max(-32768, min(32767, v * gain)))
                             for v in samples))


def _resample(samples, rate: int, target: int = 24000):
    """把采样率线性重采样到目标值；失败时原样返回。"""
    if rate == target or not samples:
        return samples, rate
    try:                               # audioop 在 3.10 可用，缺失就走线性插值
        import audioop
        converted, _ = audioop.ratecv(samples.tobytes(), 2, 1, rate, target, None)
        import array
        out = array.array("h")
        out.frombytes(converted)
        return out, target
    except Exception:                  # noqa: BLE001 —— 可选增强，不影响主流程
        pass
    import array
    ratio = target / float(rate)
    count = max(1, int(len(samples) * ratio))
    out = array.array("h")
    for i in range(count):
        pos = i / ratio
        left = int(pos)
        right = min(left + 1, len(samples) - 1)
        frac = pos - left
        out.append(int(samples[left] * (1 - frac) + samples[right] * frac))
    return out, target


def _ffmpeg_to_wav(src: Path) -> Path | None:
    """非 WAV 参考音频用 ffmpeg 转 24k 单声道 wav；没有 ffmpeg 返回 None。"""
    import subprocess
    import tempfile
    try:
        from . import ffmpeg_install
    except ImportError:
        import ffmpeg_install
    exe = ffmpeg_install.ffmpeg_bin()
    if exe is None:
        return None
    fd, out = tempfile.mkstemp(prefix="pet_ref_", suffix=".wav")
    os.close(fd)
    try:
        result = subprocess.run(
            [str(exe), "-y", "-loglevel", "error", "-i", str(src),
             "-ac", "1", "-ar", "24000", "-f", "wav", out],
            capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        Path(out).unlink(missing_ok=True)
        return None
    if result.returncode != 0 or not Path(out).is_file():
        Path(out).unlink(missing_ok=True)
        return None
    return Path(out)


def prepare_reference(src) -> dict:
    """克隆参考音频的本地预处理：转单声道、裁静音、去直流、归一、限时长。

    纯标准库；WAV 之外的格式在装了 ffmpeg 时先转 24k 单声道 WAV，否则原样
    返回并给出提示。返回值始终包含可用 ``path``，失败时就是原文件。
    """
    path = Path(str(src)).expanduser()
    info = {"path": str(path), "duration": 0.0, "processed": False,
            "warning": "", "sample_rate": 0, "channels": 0}
    if not path.is_file():
        info["warning"] = "参考音频不存在"
        return info
    working = path
    if path.suffix.lower() != ".wav":
        converted = _ffmpeg_to_wav(path)
        if converted is None:
            info["warning"] = ("非 WAV 参考音频：未安装 ffmpeg，"
                               "将按原文件使用（不做裁剪与转单声道）")
            return info
        working = converted
    try:
        samples, rate, channels, _width = _read_wav(working)
    except (OSError, EOFError, wave.Error, ValueError):
        info["warning"] = "无法解析 WAV，按原文件使用"
        if working != path:
            working.unlink(missing_ok=True)
        return info
    info["sample_rate"] = rate
    info["channels"] = channels
    samples = _to_mono(samples, channels)
    samples = _trim_silence(samples, rate)
    # 去直流：减去均值，避免克隆时带入低沉的嗡声
    if samples:
        mean = sum(samples) / len(samples)
        if abs(mean) >= 1:
            import array
            samples = array.array("h", (int(max(-32768, min(32767, v - mean)))
                                        for v in samples))
    samples, rate = _resample(samples, rate, 24000)
    limit = int(rate * REF_MAX_SECONDS)
    if len(samples) > limit:
        samples = samples[:limit]
        info["warning"] = f"参考音频超过 {REF_MAX_SECONDS:.0f} 秒，已截到前 {REF_MAX_SECONDS:.0f} 秒"
    samples = _normalize_peak(samples)
    info["duration"] = round(len(samples) / float(rate), 2) if rate else 0.0
    import tempfile
    fd, out = tempfile.mkstemp(prefix="pet_ref_", suffix=".wav")
    os.close(fd)
    try:
        with wave.open(out, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(rate)
            fh.writeframes(samples.tobytes())
    except OSError:
        Path(out).unlink(missing_ok=True)
        info["warning"] = "参考音频预处理失败，按原文件使用"
        return info
    if working != path:
        working.unlink(missing_ok=True)
    info.update(path=out, processed=True)
    return info


def build_card(sku, mode: str = "custom", speaker_id: str = "",
               rate: float = 1.0, pitch: float = 0.0, volume: float = 1.0,
               lang: str = "", ref_audio: str = "", ref_text: str = "",
               stem: str = "", consent: str = "") -> dict:
    """在内存里生成一张合法音档（嘉宾席位用），不写盘。

    只接受内置音色；克隆请走 ``save_voice_card``（需要复制参考音频并记录哈希）。
    """
    if not valid_sku(sku):
        raise ValueError("SKU 不合法")
    if mode != "custom":
        raise ValueError("嘉宾席位只支持内置音色")
    speaker = _as_text(speaker_id) or DEFAULT_SPEAKER
    if speaker not in SPEAKER_SET:
        raise ValueError("内置音色必须是 Qwen3-TTS 提供的 9 个音色之一")
    prosody = clamp_prosody({"rate": rate, "pitch": pitch, "volume": volume})
    data = {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "sku": str(sku),
        "stem": safe_stem(stem),
        "gender": _gender_for(speaker),
        "engine": DEFAULT_ENGINE,
        "mode": "custom",
        "speaker_id": speaker,
        "ref_audio": "",
        "ref_text": "",
        "lang": lang if lang in LANG_SET else infer_lang(speaker),
        "prosody": prosody,
        "license": "builtin",
        "source": "Qwen3-TTS CustomVoice 内置音色（不涉及真人克隆）",
        "sha256": "builtin",
        "reference_consent": _as_text(consent, 120),
    }
    card = normalize_voice(data, sku, stem)
    if card is None:
        raise ValueError("音档校验失败")
    return card


def save_voice_card(sku, mode: str = "custom", speaker_id: str = "",
                    rate: float = 1.0, path=None, ref_audio=None,
                    ref_text: str = "", lang: str = "",
                    pitch: float = 0.0, volume: float = 1.0,
                    stem: str = "", consent: str = "") -> dict:
    """把桌宠空间选的音色 / 参考音频 / 语速 / 音高 / 音量写回音档。

    只在用户显式保存时调用。``stem`` 非空时写这只形象自己的音档，
    同 SKU 的其它形象不受影响；旧 SKU 级音档会在缺省字段时被沿用。

    * ``mode="custom"``：``speaker_id`` 必须是 9 个内置音色之一；
    * ``mode="clone"``：``ref_audio`` 非空时先做本地预处理（转单声道 /
      裁静音 / 去直流 / 归一 / 限时长），再复制进配置目录并记录真实
      sha256；只调语速时沿用旧参考音频。

    SKU / 音色 / 参考音频不合法时抛 ``ValueError``。
    """
    if not valid_sku(sku):
        raise ValueError("SKU 不合法")
    p = voice_path(sku, path, stem)
    if p is None:
        raise ValueError("SKU 不合法")
    raw: dict = {}
    try:
        loaded = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded
    except (OSError, ValueError):
        raw = {}
    if not raw and path is None and safe_stem(stem):
        # 这只形象还没有自己的卡：以同 SKU 的旧音档为底，避免「只改语速」
        # 时找不到参考音频。
        base = voice_path(sku)
        try:
            loaded = json.loads(base.read_text(encoding="utf-8")) if base else {}
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, ValueError):
            raw = {}

    old_mode = raw.get("mode") if raw.get("mode") in MODES else DEFAULT_MODE
    old_speaker = _as_text(raw.get("speaker_id"))
    old_ref = _as_text(raw.get("ref_audio"))

    chosen = mode if mode in MODES else DEFAULT_MODE
    ref = old_ref if (old_mode == "clone" and old_ref) else ""
    ref_copy_text = _as_text(raw.get("ref_text"), MAX_REF_TEXT) \
        if old_mode == "clone" else ""

    if chosen == "clone":
        if ref_audio:                  # 新参考音频：本地预处理后复制进来
            src = Path(str(ref_audio)).expanduser()
            if not src.is_file() or src.suffix.lower() not in _REF_SUFFIXES:
                raise ValueError("参考音频必须是存在的 wav / flac / mp3 文件")
            prepared = prepare_reference(src)
            duration = float(prepared.get("duration") or 0)
            if prepared.get("processed") and duration < REF_MIN_SECONDS:
                Path(prepared["path"]).unlink(missing_ok=True)
                raise ValueError(
                    f"参考音频太短（{duration:.1f} 秒），请提供至少 "
                    f"{REF_MIN_SECONDS:.0f} 秒的清晰人声")
            ref_src = Path(prepared["path"])
            name_stem = re.sub(r"[^A-Za-z0-9_.-]", "_", src.stem)[:32] or "ref"
            prefix = safe_stem(stem) or ""
            prefix = re.sub(r"[^A-Za-z0-9_.-]", "_",
                            f"{sku}_{prefix}" if prefix else sku)[:48]
            speaker = re.sub(r"[^A-Za-z0-9_.-]", "_",
                             f"{prefix}_{name_stem}")[:64]
            dest_dir = p.parent / "refs"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{speaker}{ref_src.suffix.lower() or '.wav'}"
            shutil.copyfile(ref_src, dest)
            if ref_src != src:         # 预处理产生的临时文件用完即删
                ref_src.unlink(missing_ok=True)
            try:
                os.chmod(dest, 0o600)
            except OSError:
                pass
            ref = str(dest.resolve())
            ref_copy_text = _as_text(ref_text, MAX_REF_TEXT)
            source = f"用户自备参考音频：{src.name}"
            if prepared.get("processed"):
                source += (f"（{duration:.1f}s，已转单声道 / 裁静音 / 去直流"
                           f" / 峰值归一）")
            if prepared.get("warning"):
                source += f"；{prepared['warning']}"
            keep = {
                "license": "custom",
                "source": source[:MAX_SOURCE],
                "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
            }
        else:
            if not (ref and Path(ref).is_absolute()):
                raise ValueError("克隆模式需要先选择参考音频")
            speaker = old_speaker or re.sub(
                r"[^A-Za-z0-9_.-]", "_", Path(ref).stem)[:64] or "clone"
            keep = {key: _as_text(raw.get(key)) for key in REQUIRED_FIELDS}
            if not all(keep.values()):
                keep = {
                    "license": "custom",
                    "source": "用户自备参考音频（沿用上次）",
                    "sha256": "custom",
                }
            if ref_text:
                ref_copy_text = _as_text(ref_text, MAX_REF_TEXT)
    else:
        speaker = _as_text(speaker_id) or DEFAULT_SPEAKER
        if speaker not in SPEAKER_SET:
            raise ValueError("内置音色必须是 Qwen3-TTS 提供的 9 个音色之一")
        ref, ref_copy_text = "", ""
        keep = {
            "license": "builtin",
            "source": "Qwen3-TTS CustomVoice 内置音色（不涉及真人克隆）",
            "sha256": "builtin",
        }

    if not SPEAKER_RE.fullmatch(speaker or ""):
        raise ValueError("音色 ID 只能包含字母、数字、下划线、点和短横线")

    prosody = clamp_prosody(raw.get("prosody"))
    prosody["rate"] = clamp_prosody({"rate": rate})["rate"]
    prosody["pitch"] = clamp_prosody({"pitch": pitch})["pitch"]
    prosody["volume"] = clamp_prosody({"volume": volume})["volume"]
    if chosen == "custom":
        gender = _gender_for(speaker)
    else:
        gender = raw.get("gender") if raw.get("gender") in GENDERS \
            else DEFAULT_GENDER
    language = lang if lang in LANG_SET else (
        infer_lang(speaker) if chosen == "custom"
        else (_as_text(raw.get("lang")) or DEFAULT_LANG))

    stem_value = safe_stem(stem) or safe_stem(raw.get("stem"))
    data = {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "sku": str(sku),
        "stem": stem_value,
        "gender": gender,
        "engine": DEFAULT_ENGINE,
        "mode": chosen,
        "speaker_id": speaker,
        "ref_audio": ref,
        "ref_text": ref_copy_text,
        "lang": language,
        "prosody": prosody,
        **keep,
    }
    # 旧卡里的可选字段先自检再沿用，避免一张坏卡把「改音色」卡死
    prompt = _as_text(raw.get("voice_prompt"), MAX_PROMPT)
    if prompt and _prompt_ok(prompt):
        data["voice_prompt"] = prompt
    consent_text = (_as_text(consent, 120)
                    or _as_text(raw.get("reference_consent"), 120))
    if consent_text:
        data["reference_consent"] = consent_text
    card = normalize_voice(data, sku, stem_value)
    if card is None:                  # 理论上不会发生；避免写坏文件
        raise ValueError("音档校验失败")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, p)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return card


def duplicate_speakers(cards) -> list[str]:
    """返回重复占用的 speaker_id；空列表表示每席音色独占。"""
    seen: set[str] = set()
    dup: list[str] = []
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        sid = _as_text(card.get("speaker_id"))
        if not sid:
            continue
        if sid in seen and sid not in dup:
            dup.append(sid)
        seen.add(sid)
    return dup


def seat_errors(cards) -> list[str]:
    """单场席位校验：2–6 席、speaker_id 两两不同、池上限 12。"""
    cards = [c for c in cards or [] if isinstance(c, dict)]
    errors: list[str] = []
    if len(cards) > POOL_LIMIT:
        errors.append(f"候选池最多 {POOL_LIMIT} 只")
    if len(cards) < SEAT_MIN:
        errors.append(f"单场至少 {SEAT_MIN} 席")
    if len(cards) > SEAT_MAX:
        errors.append(f"单场最多 {SEAT_MAX} 席")
    dup = duplicate_speakers(cards)
    if dup:
        errors.append("speaker_id 必须两两不同：" + "、".join(dup))
    return errors


def estimate_session(seats: int, rounds: int, avg_audio_seconds: float = 6.0) -> dict:
    """会前估算：轮次 × 人数 × 平均音频时长；只给「估算」，不是计费值。"""
    try:
        seat_n = int(seats)
    except (TypeError, ValueError):
        seat_n = 0
    try:
        round_n = int(rounds)
    except (TypeError, ValueError):
        round_n = 0
    try:
        audio = float(avg_audio_seconds)
    except (TypeError, ValueError):
        audio = 6.0
    seat_n = max(0, min(POOL_LIMIT, seat_n))
    round_n = max(0, min(50, round_n))   # 与讨论到底的硬上限一致
    audio = max(0.0, min(120.0, audio))
    calls = seat_n * round_n
    seconds = calls * audio
    return {
        "seats": seat_n,
        "rounds": round_n,
        "llm_calls": calls,
        "tts_segments": calls,
        "est_audio_seconds": round(seconds, 1),
        "est_minutes": round(seconds / 60.0, 1),
        "estimated": True,
    }
