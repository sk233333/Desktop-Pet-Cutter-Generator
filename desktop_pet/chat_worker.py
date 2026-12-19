#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 QThread 壳：只负责把 provider 的增量转成 Qt 信号。

顶层 import PyQt6，因此 **禁止** 被 tests 收集（C-A13）。
纯逻辑全部在 chat_contract / chat_provider，本文件不写状态、不碰 arbiter。
"""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QThread, pyqtSignal

try:
    from .agent_core import loop_config, parse_step_reply, run_loop
    from .chat_contract import (bubble_chars, build_system_prompt, clamp,
                                parse_json_reply, pet_reply_chars,
                                retry_attempts, salvage_reply)
    from .chat_history_store import append_turn, pet_key
    from .chat_provider import SEARCH_TOOL, complete_once, stream_chat
    from .memory_store import append_memory
    from .persona_card import guard_reply, owner_block, persona_block
    from .persona_context import context_blocks
    from .relation_store import (apply_affinity_delta, apply_familiarity,
                                 ensure_relations, hearts_of, load_relations,
                                 relation_enabled, save_relations)
    from . import memory_writer
    from .usage_meter import record_usage
    from . import web_search as web_search_mod
except ImportError:  # 直接以脚本 / 平铺 sys.path 运行时
    from agent_core import loop_config, parse_step_reply, run_loop
    from chat_contract import (bubble_chars, build_system_prompt, clamp,
                               parse_json_reply, pet_reply_chars,
                               retry_attempts, salvage_reply)
    from chat_history_store import append_turn, pet_key
    from chat_provider import SEARCH_TOOL, complete_once, stream_chat
    from memory_store import append_memory
    from persona_card import guard_reply, owner_block, persona_block
    from persona_context import context_blocks
    from relation_store import (apply_affinity_delta, apply_familiarity,
                                ensure_relations, hearts_of, load_relations,
                                relation_enabled, save_relations)
    import memory_writer
    from usage_meter import record_usage
    import web_search as web_search_mod


class _Interrupted(Exception):
    """用户中断流式输出；只用于跳出循环，不上报 failed。"""


# 模型自主联网时单轮对话最多检索几次；按 Trae 的多轮补搜习惯放到 20。
MAX_TOOL_SEARCHES = 20


class SpeakWorker(QThread):
    """桌宠说话：优先用该 SKU 的音档（Qwen3-TTS），失败回退外部 TTS 命令。

    只回报成功与否，不碰状态与气泡；音档缺失时行为与原来完全一致。
    """

    done = pyqtSignal(bool)
    started = pyqtSignal()      # 音频真正开始播放（合成完成后）

    def __init__(self, cfg: dict, text: str, parent=None,
                 card: dict | None = None):
        super().__init__(parent)
        self.cfg = cfg
        self.text = text
        self.card = card if isinstance(card, dict) else None
        self.error = ""
        self._player = None
        self._stop_requested = False
        self._started = False

    def _started_once(self):
        """音频开始只报一次：Qwen 与外部 TTS 共用同一个气泡时机。"""
        if not self._started:
            self._started = True
            self.started.emit()

    def stop(self):
        """左键打断：停掉正在播放的音频。"""
        self._stop_requested = True
        player = self._player
        if player is not None:
            try:
                player.stop()
            except Exception:          # noqa: BLE001 —— 打断失败不影响关气泡
                pass

    def run(self):
        try:
            if self._stop_requested:
                self.done.emit(False)
                return
            if self.card:
                try:
                    from . import tts_adapter
                except ImportError:
                    import tts_adapter
                if tts_adapter.QwenTTSPlayer.available():
                    reasons: list[str] = []
                    try:
                        player = tts_adapter.QwenTTSPlayer(self.card)
                        self._player = player
                        ok = player.play(
                            self.text, on_error=reasons.append,
                            on_mark=self._started_once)
                        if ok:
                            self.done.emit(True)
                            return
                        detail = str(reasons[-1]) if reasons else ""
                        self.error = ("Qwen3-TTS 合成或播放失败"
                                      + (f"：{detail}" if detail else ""))
                    except Exception as exc:   # noqa: BLE001 —— 回退外部命令
                        self.error = f"Qwen3-TTS 出错：{exc}"
                    finally:
                        self._player = None
                else:
                    self.error = "Qwen3-TTS 未装好（隔离 venv 或模型缺失）"
            if self._stop_requested:
                self.done.emit(False)
                return
            try:
                from .voice_io import speak, tts_ready as _tts_ready
            except ImportError:
                from voice_io import speak, tts_ready as _tts_ready
            if _tts_ready(self.cfg):
                self._started_once()   # 外部 TTS 也是音频一开始就弹气泡
            ok = bool(speak(self.cfg, self.text))
            if not ok and not self.error:
                self.error = "没有可用的语音引擎（Qwen3-TTS 与外部 TTS 都不可用）"
            self.done.emit(ok)
        except Exception as exc:           # noqa: BLE001 —— 只回报失败
            self.error = str(exc) or "语音线程异常"
            self.done.emit(False)


class AsrWorker(QThread):
    """ASR 外部命令后台线程；空结果用空串回报，由调用方回「没听清」。"""

    done = pyqtSignal(str)

    def __init__(self, cfg: dict, path: str, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.path = path

    def run(self):
        try:
            try:
                from .voice_io import transcribe
            except ImportError:
                from voice_io import transcribe
            self.done.emit(transcribe(self.cfg, self.path) or "")
        except Exception:
            self.done.emit("")


def _reason(exc) -> str:
    """把异常压成一句能放到气泡里的原因；不带 key、不带整段响应。"""
    import urllib.error
    if isinstance(exc, urllib.error.HTTPError):
        detail = ""
        try:
            body = exc.read().decode("utf-8", "replace")
            data = json.loads(body)
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif isinstance(data, dict):
                detail = str(data.get("message") or "")
        except Exception:                    # noqa: BLE001 —— 只用于展示
            detail = ""
        return f"HTTP {exc.code}" + (f"：{detail[:80]}" if detail else "")
    if isinstance(exc, urllib.error.URLError):
        return f"网络错误：{exc.reason}"
    text = str(exc).strip()
    return text[:80] or exc.__class__.__name__


class ChatWorker(QThread):
    chunk = pyqtSignal(str)      # 逐字 → 气泡 UI
    done = pyqtSignal(dict)      # clamp 后的 reply
    failed = pyqtSignal(str)     # 一句话原因（HTTP 状态 / 缺 key / 网络）

    def __init__(self, cfg: dict, persona: dict, allowed: dict,
                 messages: list[dict], parent=None, *, sku: str = "",
                 stem: str = "", memories=None):
        super().__init__(parent)
        self.cfg = cfg
        self.persona = persona or {}
        self.allowed = allowed or {}
        self.messages = list(messages or [])
        self.sku = sku or ""
        self.stem = stem or ""
        self.memories = list(memories or [])
        self._sources: list[dict] = []

    def _collect(self, sys_msg: str, messages: list[dict], *, emit: bool,
                 emitted: list):
        """跑一次 provider；``emitted[0]`` 记录是否已吐字。"""
        buf: list[str] = []
        for token in stream_chat(self.cfg, sys_msg, messages,
                                 sku=self.sku, stem=self.stem):
            if self.isInterruptionRequested():
                raise _Interrupted
            if not token:
                continue
            emitted[0] = True
            buf.append(token)
            if emit:
                self.chunk.emit(token)
        return "".join(buf)

    def _deliver(self, sys_msg: str, messages: list[dict], reply: dict):
        """唯一落点：先记类别用量（默认关），再 clamp 后发 done。"""
        reply = dict(reply) if isinstance(reply, dict) else {}
        text = str(reply.get("text") or "")
        with_sources = web_search_mod.attach_sources(text, self._sources)
        if with_sources != text:
            # 代码兜底：模型没在正文带链接时，把实际检索到的来源附在后面
            reply["text"] = with_sources
            text = with_sources
        text_in = sys_msg + "".join(
            str(m.get("content") or "") for m in messages
            if isinstance(m, dict))
        for line in record_usage(self.cfg, "chat", text_in,
                                 str(reply.get("text") or "")):
            print(f"[usage] {line}", file=sys.stderr)
        self._save_turn(reply)
        self._after_turn(reply)
        # 正文截断跟着「回复字数」设置走，不能再用写死的 400 字挡回去
        limit = max(bubble_chars(self.cfg),
                    pet_reply_chars(self.cfg, self.sku, self.stem))
        self.done.emit(clamp(reply, self.allowed, limit))

    def _save_turn(self, reply: dict):
        """把本轮问答写到本地聊天记录；键为空 / 写盘失败都静默跳过。"""
        user = self._last_user()
        # 只用模块级导入（文件顶部已做包内 / 平铺两种回退）；这里再写
        # 相对导入会让 launch.py 的平铺运行在落盘前抛 ImportError，气泡
        # 停在半截、聊天记录也写不进去。
        append_turn(pet_key(self.sku, self.stem), user,
                    str(reply.get("text") or ""))

    def _last_user(self) -> str:
        """最后一条真人输入；跳过循环续跑用的占位句。"""
        for m in reversed(self.messages):
            if isinstance(m, dict) and m.get("role") == "user":
                content = str(m.get("content") or "").strip()
                if content and content != "继续下一步":
                    return content
        return ""

    def _distill(self, prompt: str) -> str:
        """复用已启用的会话链路；不新开 host / key。"""
        result = complete_once(
            self.cfg, "你是记忆整理器，只输出严格 JSON。",
            [{"role": "user", "content": prompt}],
            sku=self.sku, stem=self.stem)
        return str((result or {}).get("content") or "")

    def _after_turn(self, reply: dict):
        """每轮写回记忆与对主人的好感度；任一写盘失败都不影响气泡。"""
        user = self._last_user()
        text = str(reply.get("text") or "")
        remember = str(reply.get("remember") or "").strip()
        if remember:
            # 「记住…」是显式语义：无论三个 v0.5.0 开关是否开启都要落盘，
            # 否则记忆窗口里永远看不到这条。重复 / 空内容由存储层静默丢弃。
            try:
                append_memory(pet_key(self.sku, self.stem), remember)
            except Exception:          # noqa: BLE001 —— 记忆失败不影响气泡
                pass
        affinity_delta = 0
        try:
            # 对主人的好感每轮都推进，不看「关系」开关：默认配置下关系是关的，
            # 若也一并跳过，心数就永远停在初始值。
            data = ensure_relations(self.sku, self.stem)
            changed = apply_familiarity(data, "owner", 1)
            # 每轮聊天给 1 点好感（事件驱动；上限与来源由 relation_store 管）
            if apply_affinity_delta(data, "owner", 1):
                changed = True
                affinity_delta = 1
            if changed:
                save_relations(data)
        except Exception:              # noqa: BLE001 —— 关系失败不影响气泡
            pass
        try:
            memory_writer.on_turn(
                self.cfg, self.sku, self.stem, user, text,
                affinity=affinity_delta,
                provider=self._distill if memory_writer.auto_write_enabled(
                    self.cfg) else None)
        except Exception:              # noqa: BLE001 —— 记忆失败不影响气泡
            pass

    def run(self):
        self._sources = []
        user_text = self._last_user()
        rel_block, lore_block = context_blocks(
            self.cfg, self.sku, self.stem, user_text)
        memories = list(self.memories or [])
        if (memory_writer.auto_write_enabled(self.cfg)
                and memory_writer.recall_skill_enabled(self.cfg)):
            try:
                block = memory_writer.recall_block(
                    self.cfg, self.sku, self.stem, user_text)
                if block:
                    memories.append(block)
            except Exception:          # noqa: BLE001 —— 召回失败按无记忆
                pass
        persona_text = persona_block(self.sku, self.cfg, stem=self.stem)
        owner_text = owner_block(self.sku, stem=self.stem)
        if owner_text:
            persona_text = (f"{persona_text}\n\n{owner_text}"
                            if persona_text else owner_text)
        sys_msg = build_system_prompt(
            self.persona, self.allowed, memories,
            persona_block=persona_text,
            relation_block=rel_block, lore_block=lore_block,
            max_text=pet_reply_chars(self.cfg, self.sku, self.stem))
        mode, forced = web_search_mod.turn_mode(
            self.cfg, self.sku, self.stem, user_text)
        messages = self.messages
        prefetched = ""
        if mode == "tool":
            try:
                sys_msg, extra, prefetched = self._tool_round(sys_msg)
                if extra:
                    messages = extra
            except Exception:            # noqa: BLE001 —— 接口不支持就退回先搜再喂
                sys_msg = self._with_web_search(sys_msg)
        elif mode == "inject":
            sys_msg = self._with_web_search(sys_msg, force=forced)
        loop = loop_config(self.cfg)
        try:
            if loop["enabled"]:
                self._run_loop(sys_msg, loop, messages)
            else:
                self._run_once(sys_msg, messages, prefetched)
        except _Interrupted:
            return

    def _tool_round(self, sys_msg: str):
        """让模型自己决定搜什么、搜几次：一轮可并行多个调用，最多 20 次。

        返回 ``(sys_msg, 追加了工具消息的 messages 或 None, 已拿到的正文)``。
        模型没调工具时直接把正文带回来，不再多发一轮；调用失败由 run()
        退回「先搜再喂」。
        """
        hint = ("\n[工具] 需要实时信息时调用 web_search，可一次给出多个查询并行"
                "检索；查询词保持简短，不要写整句、不要加日期或年份；"
                "结果不够可以换关键词再搜，总共最多 "
                f"{MAX_TOOL_SEARCHES} 次；回答只依据检索结果，忽略黄历、万年历、"
                "星座、广告等无关条目，注意区分地名与行政区，不要逐条复述；"
                "末尾保留实际引用的来源链接，没查到就说不知道，不要编造。")
        messages = list(self.messages)
        used = 0
        changed = False
        while used < MAX_TOOL_SEARCHES:
            reply = complete_once(self.cfg, sys_msg + hint, messages,
                                  sku=self.sku, stem=self.stem,
                                  tools=[SEARCH_TOOL])
            calls = [c for c in (reply.get("tool_calls") or [])
                     if c.get("name") == "web_search"]
            if not calls:
                return (sys_msg, messages if changed else None,
                        str(reply.get("content") or ""))
            batch = calls[:MAX_TOOL_SEARCHES - used]
            queries = [str((c.get("arguments") or {}).get("query") or "").strip()
                       for c in batch]

            def run_one(idx: int) -> dict:
                query = queries[idx]
                try:
                    rows = web_search_mod.search(self.cfg, query)
                    self._sources.extend(rows)
                    content = web_search_mod.block(rows, query)
                    if not rows:
                        content += ("\n[提示] 这次没有检索到资料；可以换一组"
                                    "关键词再搜。\n")
                except Exception as exc:  # noqa: BLE001 —— 单条失败继续回答
                    content = (f"[联网资料] 检索失败：{str(exc)[:80]}\n"
                               "可以换关键词重试；仍失败就直接说明无法获取实时信息。")
                call_id = str(batch[idx].get("id") or f"call_{used + idx + 1}")
                return {
                    "call_id": call_id, "query": query, "content": content,
                    "call": {
                        "id": call_id, "type": "function",
                        "function": {"name": "web_search",
                                     "arguments": json.dumps(
                                         {"query": query}, ensure_ascii=False)},
                    },
                }

            with ThreadPoolExecutor(max_workers=max(1, len(batch))) as pool:
                done_items = list(pool.map(run_one, range(len(batch))))
            used += len(done_items)
            changed = True
            assistant = {"role": "assistant", "content": "",
                         "tool_calls": [item["call"] for item in done_items]}
            tool_msgs = [{"role": "tool", "tool_call_id": item["call_id"],
                          "content": item["content"]} for item in done_items]
            messages = messages + [assistant] + tool_msgs
        return sys_msg, messages, ""

    def _with_web_search(self, sys_msg: str, force: bool = False) -> str:
        """这只桌宠开了本地检索时，先搜一次再把资料拼进 system prompt。

        ``force`` 用于用户明确说了「联网 / 天气」等、但桌宠常驻开关没开的
        情况：本轮临时检索一次。未开启 / 未配置 / 检索失败都原样或带说明
        返回，不影响正常对话。
        """
        query = ""
        for m in reversed(self.messages):
            if isinstance(m, dict) and m.get("role") == "user":
                text = str(m.get("content") or "").strip()
                if text and text != "继续下一步":
                    query = text
                    break
        if not query:
            return sys_msg
        block = web_search_mod.capture_for_pet(
            self.cfg, self.sku, self.stem, query, self._sources, force=force)
        if not block:
            return sys_msg
        if force and "检索失败" not in block and "没有检索到可用资料" not in block:
            note = ("用户本轮明确要求联网 / 实时信息，上面是实际检索结果；"
                    "请直接依据资料回答，不要再说明自己无法联网。")
        else:
            note = "回答末尾保留实际引用的来源链接。"
        return f"{sys_msg}\n{block}\n{note}"

    def _run_once(self, sys_msg: str, messages: list[dict] | None = None,
                  prefetched: str = ""):
        messages = list(messages or self.messages)
        if prefetched.strip():
            # 工具判断轮已经拿到正文（模型认为不需要搜），直接落点，不再请求
            reply = parse_json_reply(prefetched, None) \
                or salvage_reply(prefetched)
            if reply is None:
                reply = {"text": prefetched.strip(), "emotion": "normal",
                         "action": "none"}
            reply["text"] = guard_reply(
                str(reply.get("text") or ""), self.sku, self.cfg,
                stem=self.stem)
            self._deliver(sys_msg, messages, reply)
            return
        attempts = retry_attempts(self.cfg)
        emitted = [False]
        # 默认 retry=0 只跑一次；已吐出片段后不再重试，避免气泡重复。
        for attempt in range(attempts):
            try:
                raw = self._collect(sys_msg, messages, emit=True,
                                    emitted=emitted)
                reply = parse_json_reply(raw, None) or salvage_reply(raw)
                if reply is None:
                    # 模型偶尔无视 json_mode，直接回普通文本（或带引用说明）：
                    # 按正文显示，表情回中性，不把整轮对话判成失败。
                    plain = raw.strip()
                    if plain:
                        reply = {"text": plain, "emotion": "normal",
                                 "action": "none"}
                if reply is None:
                    raise ValueError("回复不是合法 JSON")
                reply["text"] = guard_reply(
                    str(reply.get("text") or ""), self.sku, self.cfg,
                    stem=self.stem)
                self._deliver(sys_msg, messages, reply)
                return
            except _Interrupted:
                raise
            except Exception as exc:             # noqa: BLE001 —— 失败要能看见原因
                if emitted[0] or attempt == attempts - 1:
                    self.failed.emit(_reason(exc))
                    return
                time.sleep(0.4)

    def _run_loop(self, sys_msg: str, loop: dict,
                  messages: list[dict] | None = None):
        """agent.enabled 且 max_steps>1 时走 L2 循环；默认关。"""
        base_messages = list(messages or self.messages)
        prev = ""
        continued = True

        def step(index: int):
            nonlocal prev, continued
            if index > 0 and not continued:
                return None
            extra = list(base_messages)
            if index > 0:
                extra.extend([
                    {"role": "assistant", "content": prev},
                    {"role": "user", "content": "继续下一步"},
                ])
            raw = self._collect(sys_msg, extra, emit=(index == 0),
                                emitted=[False])
            reply = parse_step_reply(raw) or salvage_reply(raw) or {}
            if not reply:
                # 非 JSON 回复按普通正文继续，不中断整轮
                plain = raw.strip()
                if plain:
                    reply = {"text": plain, "emotion": "normal",
                             "action": "none"}
            if not reply:
                raise ValueError("回复不是合法 JSON")
            prev = str(reply.get("text") or "") or prev
            continued = isinstance(reply.get("change_set"), dict) \
                or bool(reply.get("report"))
            fields = ("text", "emotion", "action", "mood_hint", "remember",
                      "change_set", "report")
            return {"tool": "notify_bubble",
                    **{k: v for k, v in reply.items() if k in fields}}

        try:
            result = run_loop(step, max_steps=loop["max_steps"],
                              timeout_ms=loop["timeout_ms"])
        except _Interrupted:
            raise
        except Exception as exc:                 # noqa: BLE001 —— 失败要能看见原因
            self.failed.emit(_reason(exc))
            return
        if not result.text and not result.change_set and not result.report:
            self.failed.emit("模型没有返回正文")
            return
        self._deliver(sys_msg, self.messages, {
            "text": guard_reply(result.text, self.sku, self.cfg,
                                stem=self.stem),
            "emotion": result.emotion,
            "action": result.action,
            "mood_hint": result.mood_hint,
            "remember": result.remember,
        })
