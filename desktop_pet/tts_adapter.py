#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抽象韵律符 → 纯文本 / 风格指令 / SSML，以及 Qwen3-TTS 播放器。

闭集只有四种控制符：``[oral_0..2]``、``[pause_0..3]``、``[laugh]``、
``[mark]``。未知控制符一律静默丢弃，不抛异常、不联网、不写盘。
本模块零 Qt；Qwen3-TTS 在隔离 venv 里以常驻子进程运行，主进程只发 JSON。
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from xml.sax.saxutils import escape

ORAL_LEVELS = {0: "中性", 1: "稍口语", 2: "很口语"}
PAUSE_MS = {0: 0, 1: 120, 2: 250, 3: 400}
FORMATS = ("ssml", "style", "plain")

# 密度上限：每 100 字最多 3 个 oral、1 个 laugh；超出静默丢弃
MAX_ORAL_PER_100 = 3
MAX_LAUGH_PER_100 = 1

TAG_RE = re.compile(r"\[(oral_[0-2]|pause_[0-3]|laugh|mark)\]")
ANY_TAG_RE = re.compile(r"\[[A-Za-z][A-Za-z0-9_]{0,20}\]")
SENTENCE_RE = re.compile(r"[^。！？!?；;\n]*[。！？!?；;\n]?")


def strip_tags(text: str) -> str:
    """去掉所有方括号控制符，保留正文。"""
    return ANY_TAG_RE.sub("", text or "").strip()


def parse_tags(text: str) -> tuple[str, list[dict]]:
    """把文本拆成「纯正文 + 事件列表」；未知控制符直接丢弃。"""
    plain_parts: list[str] = []
    events: list[dict] = []
    position = 0
    for match in TAG_RE.finditer(text or ""):
        plain_parts.append(text[position:match.start()])
        position = match.end()
        tag = match.group(1)
        if tag.startswith("oral_"):
            events.append({"kind": "oral", "value": int(tag[-1])})
        elif tag.startswith("pause_"):
            events.append({"kind": "pause", "value": int(tag[-1])})
        elif tag == "laugh":
            events.append({"kind": "laugh", "value": 1})
        else:
            events.append({"kind": "mark", "value": 0})
    tail = ANY_TAG_RE.sub("", (text or "")[position:])
    plain_parts.append(tail)
    return "".join(plain_parts).strip(), events


def _density_ok(text: str, events: list[dict]) -> list[dict]:
    """按每 100 字上限裁剪事件，保持原顺序。"""
    units = max(1, len(text or "")) / 100.0
    oral_cap = max(1, int(MAX_ORAL_PER_100 * units))
    laugh_cap = max(1, int(MAX_LAUGH_PER_100 * units))
    kept: list[dict] = []
    oral = laugh = 0
    for event in events:
        if event["kind"] == "oral":
            oral += 1
            if oral > oral_cap:
                continue
        elif event["kind"] == "laugh":
            laugh += 1
            if laugh > laugh_cap:
                continue
        kept.append(event)
    return kept


def _rate_text(card: dict) -> tuple[float, float]:
    prosody = card.get("prosody") if isinstance(card, dict) else None
    prosody = prosody if isinstance(prosody, dict) else {}
    rate = prosody.get("rate")
    pitch = prosody.get("pitch")
    rate = float(rate) if isinstance(rate, (int, float)) else 1.0
    pitch = float(pitch) if isinstance(pitch, (int, float)) else 0.0
    return rate, pitch


def _pitch_st(pitch: float) -> str:
    value = round(pitch)
    return f"{value:+d}st" if value else "0st"


def to_ssml(text: str, card: dict | None = None) -> str:
    """映射到 W3C SSML：voice + prosody + break + mark。"""
    card = card if isinstance(card, dict) else {}
    plain, events = parse_tags(text)
    events = _density_ok(plain, events)
    rate, pitch = _rate_text(card)
    body: list[str] = []
    cursor = 0
    mark_no = 0
    for match in TAG_RE.finditer(text or ""):
        chunk = (text or "")[cursor:match.start()]
        body.append(escape(ANY_TAG_RE.sub("", chunk)))
        cursor = match.end()
        tag = match.group(1)
        if tag.startswith("pause_"):
            ms = PAUSE_MS[int(tag[-1])]
            if ms:
                body.append(f'<break time="{ms}ms"/>')
        elif tag == "mark":
            mark_no += 1
            body.append(f'<mark name="m{mark_no}"/>')
    body.append(escape(ANY_TAG_RE.sub("", (text or "")[cursor:])))
    speaker = escape(str(card.get("speaker_id") or "default"))
    gender = escape(str(card.get("gender") or "neutral"))
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        'xml:lang="zh-CN">'
        f'<voice name="{speaker}" gender="{gender}">'
        f'<prosody rate="{rate:g}" pitch="{_pitch_st(pitch)}" volume="+0dB">'
        + "".join(body) +
        "</prosody></voice></speak>"
    )


def to_style(text: str, card: dict | None = None) -> str:
    """给只接受自然语言风格指令的 provider；不含 SSML。"""
    card = card if isinstance(card, dict) else {}
    plain, events = parse_tags(text)
    events = _density_ok(plain, events)
    lines = [strip_tags(text)]
    prompt = str(card.get("voice_prompt") or "").strip()
    if prompt:
        lines.append(f"音色：{prompt}")
    oral = max((e["value"] for e in events if e["kind"] == "oral"), default=0)
    if oral:
        lines.append(f"口语化：{ORAL_LEVELS.get(oral, '中性')}")
    pauses = [PAUSE_MS[e["value"]] for e in events if e["kind"] == "pause"]
    pauses = [ms for ms in pauses if ms]
    if pauses:
        lines.append("句内停顿：" + "、".join(f"{ms}ms" for ms in pauses))
    if any(e["kind"] == "laugh" for e in events):
        lines.append("允许一次很轻的笑声，不要夸张")
    return "\n".join(lines)


def to_plain(text: str) -> str:
    """纯文本回退：去掉全部控制符与标记。"""
    return strip_tags(text)


def render(text: str, card: dict | None = None, fmt: str = "plain") -> dict:
    """按 provider 能力渲染；不支持/未知格式静默回退 plain。"""
    choice = fmt if fmt in FORMATS else "plain"
    if choice == "ssml":
        return {"format": "ssml", "text": to_ssml(text, card)}
    if choice == "style":
        return {"format": "style", "text": to_style(text, card)}
    return {"format": "plain", "text": to_plain(text)}


def format_for_engine(engine: str) -> str:
    """按引擎能力选格式；Qwen3-TTS 吃纯文本，云 TTS 吃风格指令。"""
    value = str(engine or "").strip().lower()
    if value in ("qwen3tts", "qwen", "espeak"):
        return "plain"
    if value == "cloud":
        return "style"
    return "plain"


def render_for_card(text: str, card: dict | None = None) -> dict:
    """按音档 ``engine`` 自动选 SSML / 风格指令 / 纯文本。"""
    card = card if isinstance(card, dict) else {}
    return render(text, card, format_for_engine(engine_name(card)))


def engine_name(card: dict | None) -> str:
    card = card if isinstance(card, dict) else {}
    return str(card.get("engine") or "qwen3tts")


# ------------------------------------------------------------------
# Qwen3-TTS：隔离 venv + 常驻子进程
# ------------------------------------------------------------------
def _data_home() -> Path:
    return Path(os.environ.get("DESKTOP_PET_DATA",
                               Path.home() / ".local" / "share" / "desktop_pet"))


def venv_python() -> Path:
    root = Path(os.environ.get(
        "DESKTOP_PET_QWEN_TTS_VENV",
        _data_home() / "qwen3tts-venv")).expanduser()
    if sys.platform == "win32":
        return root / "Scripts" / "python.exe"
    return root / "bin" / "python"


def worker_script() -> Path:
    """冻结包里 worker 由 PyInstaller ``--add-data`` 放在包根目录。

    包根目录里有打包用的 Python 3.11 扩展模块（python311.dll、numpy 等），
    用 3.12 的隔离 venv 直接跑那里的脚本会把这些模块加进 ``sys.path``，
    报「Module use of python311.dll conflicts」。所以先拷到数据目录再跑。
    """
    frozen_root = getattr(sys, "_MEIPASS", "")
    if frozen_root:
        source = Path(frozen_root) / "qwen_tts_worker.py"
        if source.is_file():
            tools = Path(os.environ.get(
                "DESKTOP_PET_TTS_TOOLS", _data_home() / "tools")).expanduser()
            target = tools / "qwen_tts_worker.py"
            try:
                data = source.read_bytes()
                if not target.is_file() or target.read_bytes() != data:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                return target
            except OSError:
                pass
        return source
    return Path(__file__).resolve().parent / "qwen_tts_worker.py"


# 冻结包的启动器会把这些变量指向 _MEIPASS，传给独立 venv 的解释器会让它
# 加载包内的 python311.dll，必须剥掉。
_ENV_DROP = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE")


def subprocess_env(extra: dict | None = None) -> dict[str, str]:
    """外部 Python / uv 子进程的环境变量：去掉冻结包注入的 Python 路径。"""
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in _ENV_DROP}
    if extra:
        env.update(extra)
    return env


def models_root() -> Path:
    return Path(os.environ.get(
        "DESKTOP_PET_QWEN_TTS_MODELS",
        _data_home() / "models")).expanduser()


def _model_dir(kind: str) -> Path:
    name = ("Qwen3-TTS-12Hz-0.6B-Base" if kind == "base"
            else "Qwen3-TTS-12Hz-0.6B-CustomVoice")
    return models_root() / name


def probe_qwen() -> bool:
    """只探测本地是否装好，不加载模型、不联网。"""
    try:
        return (venv_python().is_file() and worker_script().is_file()
                and (_model_dir("base").is_dir()
                     or _model_dir("custom").is_dir()))
    except OSError:
        return False


class _WorkerClient:
    """单例常驻子进程；同一时间只跑一个请求（合成不并发）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._lines: queue.Queue = queue.Queue()

    def _ensure(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        python = venv_python()
        script = worker_script()
        if not python.is_file():
            raise RuntimeError(f"Qwen3-TTS venv 不存在：{python}")
        if not script.is_file():
            raise RuntimeError(f"缺少合成子进程：{script}")
        env = subprocess_env()
        env.setdefault("DESKTOP_PET_QWEN_TTS_MODELS", str(models_root()))
        env.setdefault("PYTHONIOENCODING", "utf-8")
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                 if sys.platform == "win32" else 0)
        self._lines = queue.Queue()
        self._proc = subprocess.Popen(
            [str(python), "-u", str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, cwd=str(script.parent), env=env,
            creationflags=flags)
        # 用读线程而不是 select：Windows 的 select 只支持 socket，不能读管道
        threading.Thread(target=self._pump, args=(self._proc,),
                         daemon=True).start()
        return self._proc

    def _pump(self, proc: subprocess.Popen) -> None:
        try:
            for raw in proc.stdout:
                self._lines.put(
                    raw.decode("utf-8", "replace").rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            self._lines.put(None)

    def _read_line(self, timeout: float) -> dict:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(
                f"Qwen3-TTS 合成超时（{timeout:.0f}s）") from None
        if line is None:
            raise RuntimeError("Qwen3-TTS 子进程已退出")
        return json.loads(line)

    def request(self, payload: dict, timeout: float = 180.0) -> dict:
        with self._lock:
            proc = self._ensure()
            data = json.dumps(payload, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(data.encode("utf-8"))
                proc.stdin.flush()
                return self._read_line(timeout)
            except (BrokenPipeError, OSError, ValueError):
                self.close()
                raise

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except OSError:
            pass


_WORKER = _WorkerClient()

_SAMPLE_RATE = 24000
# 没有 PortAudio 时的外部播放器，按顺序挑第一个能用的
_PLAYERS = (
    ("paplay",),
    ("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"),
    ("aplay", "-q"),
    ("afplay",),
)


def _find_players() -> list[list[str]]:
    """返回所有可用的外部播放器；macOS 优先 afplay，Linux 优先 paplay。"""
    order = _PLAYERS
    if sys.platform == "darwin":
        order = tuple(reversed(_PLAYERS))
    return [list(command) for command in order if shutil.which(command[0])]


def _play_wav(path: str, should_stop) -> bool:
    """播放一个 wav 文件；逐个尝试外部播放器，最后退回 sounddevice。"""
    if sys.platform == "win32":
        try:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME)
            return not should_stop()
        except Exception:              # noqa: BLE001 —— 继续走下面
            pass
    players = _find_players()
    for command in players:
        proc = subprocess.Popen(
            command + [path], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        _play_wav.proc = proc
        try:
            while proc.poll() is None:
                if should_stop():
                    proc.terminate()
                    return False
                time.sleep(0.05)
        finally:
            _play_wav.proc = None
        if proc.returncode == 0:
            return True
    try:                               # 没有外部播放器就试 PortAudio
        import numpy as np
        import sounddevice as sd
        with wave.open(path, "rb") as fh:
            frames = fh.readframes(fh.getnframes())
            rate = fh.getframerate()
            channels = fh.getnchannels()
        audio = np.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0
        if channels > 1:
            audio = audio.reshape(-1, channels)
        sd.play(audio, rate)
        sd.wait()
        return not should_stop()
    except Exception:                  # noqa: BLE001 —— 统一报播放失败
        return False


_play_wav.proc = None


def wav_duration(path: str) -> float:
    """读取 wav 时长（秒），失败返回 0，供界面按进度显示文字。"""
    try:
        with wave.open(path, "rb") as fh:
            rate = fh.getframerate() or 24000
            frames = fh.getnframes()
        return frames / float(rate) if frames > 0 else 0.0
    except Exception:                  # noqa: BLE001 —— 读不到就退回估算
        return 0.0


def _timeout() -> float:
    try:
        return max(30.0, float(os.environ.get("DESKTOP_PET_QWEN_TIMEOUT", "180")))
    except ValueError:
        return 180.0


def split_sentences(text: str, limit: int = 120) -> list[str]:
    """把一段回复切成句子级片段，便于边合成边播放。

    优先在 。！？； 换行处切；单句超长时按 ``limit`` 硬切，避免一句等太久。
    """
    plain = to_plain(text)
    if not plain:
        return []
    limit = max(24, int(limit))
    pieces: list[str] = []
    for raw in SENTENCE_RE.findall(plain):
        piece = raw.strip()
        if not piece:
            continue
        while len(piece) > limit:
            pieces.append(piece[:limit])
            piece = piece[limit:]
        if piece:
            pieces.append(piece)
    return pieces or [plain]


def cache_dir() -> Path:
    """合成缓存目录；可用 ``DESKTOP_PET_TTS_CACHE`` 覆盖。"""
    return Path(os.environ.get("DESKTOP_PET_TTS_CACHE",
                               _data_home() / "tts_cache")).expanduser()


def _cache_key(payload: dict) -> str:
    """缓存键：音色参数 + 文本 + 参考音频的路径/大小/修改时间。"""
    import hashlib
    material = dict(payload)
    ref = str(material.get("ref_audio") or "")
    if ref:
        try:
            stat = Path(ref).stat()
            material["_ref"] = [ref, stat.st_size, int(stat.st_mtime)]
        except OSError:
            material["_ref"] = [ref, 0, 0]
    blob = json.dumps(material, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _prune_cache(directory: Path, keep: int = 400) -> None:
    """只保留最近的 ``keep`` 个缓存 wav，避免无限膨胀。"""
    try:
        files = sorted(directory.glob("*.wav"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for old in files[:-keep] if len(files) > keep else []:
        try:
            old.unlink()
        except OSError:
            pass


# 同一段文本可能被「下一条预热」和真正播放同时请求：只让一个线程合成，
# 其余等它完成后直接命中缓存，避免重复调用模型。
_SYNTH_LOCK = threading.Lock()
_SYNTH_EVENTS: dict[str, threading.Event] = {}


def _claim_synthesis(key: str) -> tuple[bool, threading.Event]:
    with _SYNTH_LOCK:
        event = _SYNTH_EVENTS.get(key)
        if event is not None:
            return False, event
        event = threading.Event()
        _SYNTH_EVENTS[key] = event
        return True, event


def _finish_synthesis(key: str, event: threading.Event) -> None:
    with _SYNTH_LOCK:
        if _SYNTH_EVENTS.get(key) is event:
            _SYNTH_EVENTS.pop(key, None)
    event.set()


def install_steps() -> list[str]:
    """手动安装命令；应用内优先用音色对话框里的「一键安装」。"""
    try:
        from . import tts_install
    except ImportError:                # 平铺 sys.path
        import tts_install
    return tts_install.manual_steps()


def _card_voice(card: dict) -> tuple[str, str, str, str, str, float, float, float]:
    """从音档取出 (mode, speaker, ref_audio, ref_text, language, rate, pitch, volume)。"""
    mode = str(card.get("mode") or "").strip().lower()
    speaker = str(card.get("speaker_id") or "").strip()
    ref = str(card.get("ref_audio") or "").strip()
    ref_text = str(card.get("ref_text") or "").strip()
    if mode not in ("custom", "clone"):
        mode = "clone" if ref and Path(ref).is_file() else "custom"
    if mode == "clone" and not (ref and Path(ref).is_file()):
        mode = "custom"                 # 参考音频丢了就退回内置音色
    language = str(card.get("lang") or "Chinese").strip() or "Chinese"
    prosody = card.get("prosody") if isinstance(card.get("prosody"), dict) else {}

    def _num(key: str, default: float) -> float:
        value = prosody.get(key)
        return float(value) if isinstance(value, (int, float)) else default

    return (mode, speaker, ref, ref_text, language,
            _num("rate", 1.0), _num("pitch", 0.0), _num("volume", 1.0))


class QwenTTSPlayer:
    """Qwen3-TTS 播放器；模型跑在隔离 venv 的子进程里。

    - ``custom`` 模式用 CustomVoice 的内置音色；
    - ``clone`` 模式用 Base + 参考音频（可选参考文本）做零样本克隆；
    - 合成结果落临时 wav，再交给 paplay / ffplay / aplay / afplay 播放。
    """

    def __init__(self, card: dict | None = None):
        self.card = card if isinstance(card, dict) else {}
        self._stop = False

    @staticmethod
    def available() -> bool:
        return probe_qwen()

    def play(self, text: str, sku: str = "", *, token=None,
             on_mark=None, on_chunk=None, on_done=None,
             on_error=None) -> bool:
        """按句合成、边合成边播；命中本地缓存就不再请求模型。

        第一句合成完就出声，后面的句子在播放期间由后台线程继续合成，
        所以首字音只等一句的时间。``on_chunk(index, chunk, total, duration)``
        在每段音频开始播放前回调一次：``index`` 从 0 开始，``chunk`` 为该句
        正文，``total`` 为句子总数，``duration`` 为这段音频秒数；界面据此
        按播放时长逐字显示文字。成功返回 True，任何环境缺失 / 播放失败都
        返回 False。
        """
        del sku, token                 # token 由门禁持有，播放器只回报事件
        self._stop = False
        pieces = split_sentences(text, limit=60)
        if not pieces:
            if callable(on_error):
                on_error(ValueError("待合成文本为空"))
            return False
        total = len(pieces)
        ready: dict[int, tuple[str, str, list[str], bool]] = {}
        failed: dict[int, Exception] = {}
        cond = threading.Condition()

        def _drop(temps: list[str]) -> None:
            for temp in temps:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

        def fetch() -> None:
            """后台按顺序合成；播放到哪算到哪，被打断就收手。"""
            for index, piece in enumerate(pieces):
                if self._stop:
                    return
                try:
                    result = self._ensure_audio(piece)
                except Exception as exc:      # noqa: BLE001 —— 交给播放线程
                    with cond:
                        failed[index] = exc
                        cond.notify_all()
                    return
                if self._stop:
                    _drop(result[2])
                    return
                with cond:
                    ready[index] = result
                    cond.notify_all()

        threading.Thread(target=fetch, name="pet-tts-prefetch",
                         daemon=True).start()
        try:
            for index in range(total):
                with cond:
                    while (index not in ready and index not in failed
                           and not self._stop):
                        cond.wait(0.2)
                    if self._stop:     # 合成 / 播放期间被打断：不再出声
                        return False
                    if index in failed:
                        raise failed[index]
                    path, plain, temps, _cached = ready.pop(index)
                try:
                    if callable(on_chunk):
                        on_chunk(index, plain, total, wav_duration(path))
                    if index == 0 and callable(on_mark):
                        on_mark()
                    if not _play_wav(path, lambda: self._stop):
                        raise RuntimeError(
                            "播放失败：没有可用音频设备或播放器"
                            "（paplay / ffplay / aplay / afplay）")
                finally:
                    _drop(temps)
        except Exception as exc:       # noqa: BLE001 —— 播放失败只回错误
            if callable(on_error):
                on_error(exc)
            return False
        finally:
            self._stop = True          # 让后台线程停下，并清掉没播的临时文件
            with cond:
                leftovers = list(ready.values())
                ready.clear()
            for _path, _plain, temps, _cached in leftovers:
                _drop(temps)
        if callable(on_done):
            on_done()
        return True

    def prewarm(self, text: str) -> bool:
        """只合成到缓存、不出声；供下一条发言提前准备音频。

        按与 ``play`` 相同的切句粒度预热，播放时才能逐句命中缓存。
        缓存不可写时预热没有意义（临时文件马上要删），返回 False，
        播放时会照常现合成。
        """
        pieces = split_sentences(text, limit=60)
        if not pieces:
            return False
        cached = True
        for piece in pieces:
            try:
                _path, _plain, temp_files, hit = self._ensure_audio(piece)
            except Exception:          # noqa: BLE001 —— 预热失败留给播放时重试
                return False
            for temp in temp_files:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
            cached = cached and hit
        return cached

    def warm(self) -> bool:
        """提前拉起常驻子进程并加载所需模型（不出声、不生成音频）。

        召唤桌宠时在后台调一次，第一条回话就不必再等模型加载。
        """
        try:
            mode, *_rest = _card_voice(self.card)
            resp = _WORKER.request({"cmd": "warm", "mode": mode},
                                   timeout=_timeout())
            return bool(resp.get("ok"))
        except Exception:              # noqa: BLE001 —— 预热失败不影响正式播放
            return False

    def _ensure_audio(self, text: str) -> tuple[str, str, list[str], bool]:
        """确保文本有可播放 wav，返回 (路径, 纯文本, 临时文件, 是否缓存)。

        同一段文本被预热和播放同时请求时只合成一次：先到者持有合成权，
        后到者等它完成后直接命中缓存。
        """
        plain = to_plain(text).strip()
        if not plain:
            raise ValueError("待合成文本为空")
        mode, speaker, ref, ref_text, language, rate, pitch, volume = \
            _card_voice(self.card)
        payload = {
            "cmd": "speak", "mode": mode,
            "speaker": speaker, "language": language, "rate": rate,
            "pitch": pitch, "volume": volume,
            "ref_audio": ref, "ref_text": ref_text, "text": plain,
        }
        cache = cache_dir()
        try:
            cache.mkdir(parents=True, exist_ok=True)
            use_cache = os.access(cache, os.W_OK)
        except OSError:
            use_cache = False
        key = _cache_key(payload)
        for attempt in (0, 1):
            cached = self._cached_wav(cache, key) if use_cache else ""
            if cached:
                return cached, plain, [], True
            owner, event = _claim_synthesis(key)
            if owner:
                try:
                    path, temps = self._synthesize(
                        payload, key, cache, use_cache)
                    return path, plain, temps, use_cache
                finally:
                    _finish_synthesis(key, event)
            event.wait(_timeout() + 30.0)
            if attempt:
                break
        # 等过一次仍没有（对方失败）：自己直接再合成，不再登记
        path, temps = self._synthesize(payload, key, cache, use_cache)
        return path, plain, temps, use_cache

    @staticmethod
    def _cached_wav(cache: Path, key: str) -> str:
        candidate = cache / f"{key}.wav"
        try:
            if candidate.is_file() and candidate.stat().st_size > 44:
                return str(candidate)
        except OSError:
            pass
        return ""

    @staticmethod
    def _synthesize(payload: dict, key: str, cache: Path,
                    use_cache: bool) -> tuple[str, list[str]]:
        """调用子进程合成一段；缓存可写时顺手写回。"""
        resp = _WORKER.request(payload, timeout=_timeout())
        if not resp.get("ok"):
            raise RuntimeError(resp.get("error") or "Qwen3-TTS 合成失败")
        fresh = str(resp.get("wav") or "")
        if not fresh or not Path(fresh).is_file():
            raise RuntimeError("Qwen3-TTS 没有返回音频文件")
        temps = [fresh]
        if use_cache:
            cached = cache / f"{key}.wav"
            try:
                shutil.copyfile(fresh, cached)
                os.chmod(cached, 0o600)
                _prune_cache(cache)
                return str(cached), temps
            except OSError:
                pass
        return fresh, temps

    def stop(self) -> None:
        self._stop = True
        proc = _play_wav.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
