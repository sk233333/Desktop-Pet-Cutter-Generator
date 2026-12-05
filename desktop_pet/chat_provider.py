#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 网络适配层：标准库 urllib + SSE，零第三方依赖。

厂商差异全部收在 `agent.json` 的 profiles 里：
`surface` / `json_mode` / `stream`(delta|cumulative|none) / `auth`。
本模块不 import Qt，也不做重试；重试与降级由 chat_worker 统一处理。
"""

from __future__ import annotations

import copy
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

try:  # 包内 / 脚本两种导入方式
    from .model_router import resolve_route
    from .secrets_store import resolve_key
except ImportError:  # pragma: no cover - 直接以脚本方式运行
    from model_router import resolve_route
    from secrets_store import resolve_key


def _endpoint(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _thinking_disabled(profile: dict, base_url: str) -> bool:
    """``chat.thinking=false`` 时是否发送 ``thinking:{type:disabled}``。

    只对声明支持的 profile 或已知需要该字段的服务（LongCat、腾讯 TokenHub、
    阿里云百炼工作空间端点）发送，避免向通用 OpenAI 兼容服务强塞私有字段。
    """
    if str(profile.get("thinking") or "").strip().lower() == "disabled":
        return True
    host = (urllib.parse.urlparse(base_url).hostname or "").lower()
    return (host == "api.longcat.chat" or host.endswith(".longcat.chat")
            or host == "tokenhub.tencentmaas.com"
            or host.endswith(".tencentmaas.com")
            or host == "maas.aliyuncs.com"
            or host.endswith(".maas.aliyuncs.com"))


# 已知接受联网搜索的接口主机；不在表内的一律不发字段（LongCat 的
# Chat API 没有搜索参数，阿里云百炼的 deepseek 也不接受）。
SEARCH_HOSTS = ("tencentmaas.com",)


def search_host_supported(base_url: str) -> bool:
    """该 base_url 是否属于已知支持联网搜索的服务。"""
    host = urllib.parse.urlsplit(str(base_url or "")).hostname or ""
    host = host.lower()
    return any(host == item or host.endswith("." + item)
               for item in SEARCH_HOSTS)


def _search_spec(chat: dict, override: dict, profile: dict):
    """返回要并入请求体的联网搜索字段 ``(name, value)``；未开启返回 None。

    ``chat.search``（或单只桌宠的 ``chat.search`` 覆盖）默认 false。
    可为 bool，也可为 ``{"field": "...", "value": ...}``；profile 里声明
    ``search`` 时优先用 profile 的字段名/取值，兼容各厂商不同命名。
    腾讯 TokenHub 用 ``web_search_options.enable``；其余未知主机不发字段。
    """
    raw = override.get("search", chat.get("search"))
    if raw is None or raw is False:
        return None
    if isinstance(raw, dict):
        field = str(raw.get("field") or "").strip()
        return (field, raw.get("value", True)) if field else None
    if raw is True:
        spec = profile.get("search") if isinstance(profile, dict) else None
        if isinstance(spec, dict):
            field = str(spec.get("field") or "").strip()
            if field:
                return field, spec.get("value", True)
        base = str(override.get("base_url") or chat.get("base_url") or "")
        if search_host_supported(base):
            return "web_search_options", {"enable": True}
        # 其他服务保持旧的通用字段；是否真的支持由用户 / profile 决定。
        return "enable_search", True
    return None


def search_enabled(cfg: dict, *, sku: str = "", stem: str = "",
                   task: str = "chat") -> bool:
    """这只桌宠 / 这次任务实际会不会带联网搜索字段。"""
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    try:
        from .chat_contract import pet_chat_override
    except ImportError:
        from chat_contract import pet_chat_override
    override = pet_chat_override(cfg, sku, stem)
    profiles = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    route = resolve_route(cfg, task)
    provider = str(override.get("provider") or route.get("provider")
                   or cfg.get("provider") or "")
    profile = profiles.get(provider) or {}
    return _search_spec(chat, override, profile) is not None


def _reasoning_of(obj: dict) -> str:
    """推理模型的 ``reasoning_content``；只用于识别「正文被推理占满」。"""
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    ch = choices[0] if isinstance(choices[0], dict) else {}
    for holder in (ch.get("delta"), ch.get("message")):
        if isinstance(holder, dict):
            piece = holder.get("reasoning_content")
            if isinstance(piece, str) and piece:
                return piece
    return ""


def _content_of(obj: dict) -> str:
    """兼容 OpenAI 的 delta 与部分网关的 message / text 字段。"""
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    ch = choices[0] if isinstance(choices[0], dict) else {}
    for holder in (ch.get("delta"), ch.get("message")):
        if isinstance(holder, dict):
            piece = holder.get("content")
            if isinstance(piece, str):
                return piece
            if isinstance(piece, list):        # 少数网关把 content 拆成段
                return "".join(
                    str(p.get("text", "")) for p in piece if isinstance(p, dict))
    piece = ch.get("text")
    return piece if isinstance(piece, str) else ""


class CancelToken:
    """停止令牌：设置后关闭正在读取的响应，让阻塞中的 read 立刻退出。

    worker 在后台线程里跑，`cancel()` 由 UI 线程调用；关闭 resp 后
    `_iter_sse` 的迭代会立刻抛错，避免继续读后续 token。
    """

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._resp = None

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self):
        self._event.set()
        with self._lock:
            resp, self._resp = self._resp, None
        if resp is not None:
            try:
                resp.close()
            except Exception:        # noqa: BLE001 —— 关不掉也要保留停止标记
                pass

    def bind(self, resp):
        """登记当前响应；若已取消，立即关闭。"""
        with self._lock:
            if self._event.is_set():
                stale = resp
            else:
                self._resp, stale = resp, None
        if stale is not None:
            try:
                stale.close()
            except Exception:        # noqa: BLE001
                pass

    def unbind(self):
        with self._lock:
            self._resp = None


def _iter_sse(resp, cancel: "CancelToken | None" = None):
    try:
        for raw in resp:
            if cancel is not None and cancel.cancelled:
                raise RuntimeError("已取消")
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            try:
                obj = json.loads(payload)
            except ValueError:
                continue                       # 单行乱码跳过，不让整段失败
            if isinstance(obj, dict):
                yield obj
    except RuntimeError:
        raise
    except Exception:
        # cancel() 会从别的线程 close() 响应，底层 HTTPResponse 的 fp 变成
        # None，再迭代会抛 AttributeError('NoneType' ... 'peek')；这属于
        # 主动停止，统一改成「已取消」，不要当成模型失败展示。
        if cancel is not None and cancel.cancelled:
            raise RuntimeError("已取消")
        raise


def stream_chat(cfg: dict, sys_msg: str, messages: list[dict], *,
                sku: str = "", task: str = "chat", stem: str = "",
                cancel: "CancelToken | None" = None):
    """yield 增量文本 token；异常向上抛给 worker 统一降级。

    - `chat.enabled != true` 时直接抛错，保证关闭状态零网络；
    - `routing.enabled=true` 时按 `task` 选 profile / model，空值回退旧链路；
    - `json_mode == "object"`：同时给 `response_format` 与 prompt 里的 json 字样；
    - 超时取 `chat.timeout_ms`；不重试（重试在 chat_worker，默认关）。
    - profile.surface == "agent_stdio" 时不走 HTTP，交给独立 Agent 子进程；
      Agent 输出仍是一行 JSON，worker 照常 parse / clamp。
    """
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    if not chat.get("enabled"):
        raise RuntimeError("chat.enabled=false，不发起网络请求")
    # 单只桌宠绑定优先：只覆盖接口字段，不改变全局开关 / 人设 / 其它桌宠
    try:
        from .chat_contract import pet_chat_override
    except ImportError:
        from chat_contract import pet_chat_override
    override = pet_chat_override(cfg, sku, stem)
    base_url = str(override.get("base_url") or chat.get("base_url") or "").strip()
    route = resolve_route(cfg, task)
    model = str(override.get("model") or route.get("model") or "").strip()
    if not base_url or not model:
        raise RuntimeError("agent.json 缺少 base_url 或 model")

    profiles = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    provider_name = str(override.get("provider") or route.get("provider")
                        or cfg.get("provider") or "")
    profile = profiles.get(provider_name) or {}
    profile = profile if isinstance(profile, dict) else {}
    surface = str(profile.get("surface") or "openai_chat")
    if surface == "agent_stdio":
        if cancel is not None and cancel.cancelled:
            raise RuntimeError("已取消")
        try:
            from . import agent_bridge
        except ImportError:
            import agent_bridge
        reply = agent_bridge.respond(cfg, {
            "sku": sku or "", "system": sys_msg, "messages": list(messages),
        })
        yield json.dumps(reply, ensure_ascii=False)
        return
    if surface != "openai_chat":
        raise ValueError(f"暂不支持的 provider surface：{surface}")

    key_env = str(override.get("key_env") or chat.get("key_env")
                  or ("" if chat.get("profile_key_only") else "DESKTOP_PET_API_KEY"))
    key_chat = dict(chat, key_env=key_env)
    for field in ("key_file", "keyring"):
        if override.get(field):
            key_chat[field] = override[field]
    # 单只桌宠自带的 key_file 是这份绑定的专属凭据：钥匙串按 key_env
    # 存的是全局共用那把，若让它优先，会把全局 key 发到别的服务（绑定
    # 后一直 401）。按「配置专属密钥」处理，不回退全局槽位。
    if override.get("key_file"):
        key_chat["profile_key_only"] = True
    key_cfg = cfg
    if key_chat != chat:
        key_cfg = dict(cfg)
        key_cfg["chat"] = key_chat
    key = resolve_key(key_cfg)
    auth = str(profile.get("auth") or "bearer")
    if auth == "bearer" and not key:
        raise RuntimeError(f"环境变量 {key_env} 未设置")

    stream_mode = str(profile.get("stream") or "delta")
    json_mode = str(profile.get("json_mode") or chat.get("json_mode") or "none")
    body = {
        "model": model,
        "messages": [{"role": "system", "content": sys_msg}] + list(messages),
        "stream": stream_mode != "none",
    }
    # 单只桌宠单独设过的上限优先，其次全局 chat.max_tokens
    max_tokens = override.get("max_tokens")
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        max_tokens = chat.get("max_tokens")
    if isinstance(max_tokens, int) and max_tokens > 0:
        body["max_tokens"] = max_tokens
    search = _search_spec(chat, override, profile)
    if search is not None:
        # 默认关闭；只有配置显式打开才加字段，避免向不支持的服务强塞。
        body[search[0]] = search[1]
    if json_mode == "object" and search is None:
        # 有些服务端只认 response_format、有些必须 prompt 同时出现 json；
        # prompt 侧由 build_system_prompt 保证，这里补协议侧。
        # 联网搜索开启时不发：部分中转会忽略或直接拒绝这种组合，正文改由
        # chat_worker 的宽松解析 / 纯文本兜底处理。
        body["response_format"] = {"type": "json_object"}
    if chat.get("thinking") is False and _thinking_disabled(profile, base_url):
        # LongCat 等推理模型默认先吐 reasoning_content，占满 max_tokens 后
        # 正文为空；显式关闭后直接返回 content。其他服务不发送该字段。
        body["thinking"] = {"type": "disabled"}
    # thinking:false 是配置期开关（Q2），表示不请求推理内容；不向通用
    # openai_chat 面强塞厂商私有字段，换模型只改配置/扩展 profile。

    headers = {"Content-Type": "application/json"}
    if stream_mode != "none":
        headers["Accept"] = "text/event-stream"
    else:
        headers["Accept"] = "application/json"
    if auth == "bearer":
        headers["Authorization"] = f"Bearer {key}"

    req = urllib.request.Request(
        _endpoint(base_url),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    timeout = max(0.1, float(chat.get("timeout_ms") or 8000) / 1000.0)

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if cancel is not None:
            cancel.bind(resp)
        try:
            if stream_mode == "none":
                data = json.loads(resp.read().decode("utf-8", "replace"))
                piece = _content_of(data) if isinstance(data, dict) else ""
                if piece:
                    yield piece
                return

            acc = ""
            got = False
            saw_reasoning = False
            for obj in _iter_sse(resp, cancel):
                piece = _content_of(obj)
                if not piece:
                    if _reasoning_of(obj):
                        saw_reasoning = True
                    continue
                got = True
                if stream_mode == "cumulative":
                    full = piece
                    if full == acc:
                        continue
                    piece = full[len(acc):] if full.startswith(acc) else full
                    acc = full
                yield piece
            if not got and saw_reasoning:
                raise RuntimeError(
                    "模型只输出了推理内容，正文被 token 上限截断；"
                    "请调大这只桌宠的 token 上限，或为该服务关闭推理")
        finally:
            if cancel is not None:
                cancel.unbind()


SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": ("搜索实时网页。只在需要天气、新闻、股价、价格等会变化的信息，"
                        "或对事实没有把握时调用；最多调用一次。"),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词"},
            },
            "required": ["query"],
        },
    },
}


def _tool_calls_of(obj: dict) -> list[dict]:
    """把 OpenAI 风格的 ``tool_calls`` 收成 ``{id, name, arguments}``。"""
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        return []
    ch = choices[0] if isinstance(choices[0], dict) else {}
    msg = ch.get("message") if isinstance(ch.get("message"), dict) else {}
    out = []
    for call in msg.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        fn = call.get("function") if isinstance(call.get("function"), dict) else {}
        name = str(fn.get("name") or "").strip()
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        out.append({
            "id": str(call.get("id") or ""),
            "name": name,
            "arguments": args if isinstance(args, dict) else {},
        })
    return out


def complete_once(cfg: dict, sys_msg: str, messages: list[dict], *,
                  sku: str = "", stem: str = "", task: str = "chat",
                  tools: list | None = None) -> dict:
    """非流式发一次请求，用于「模型自主决定是否搜索」的判断轮。

    返回 ``{"content": str, "tool_calls": [...], "usage": {...}}``。
    与 ``stream_chat`` 共用同一套接口 / key / profile 解析，但**不**发
    ``response_format`` 和搜索字段：这一轮只判断要不要调工具。
    """
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    if not chat.get("enabled"):
        raise RuntimeError("chat.enabled=false，不发起网络请求")
    try:
        from .chat_contract import pet_chat_override
    except ImportError:
        from chat_contract import pet_chat_override
    override = pet_chat_override(cfg, sku, stem)
    base_url = str(override.get("base_url") or chat.get("base_url") or "").strip()
    route = resolve_route(cfg, task)
    model = str(override.get("model") or route.get("model") or "").strip()
    if not base_url or not model:
        raise RuntimeError("agent.json 缺少 base_url 或 model")

    profiles = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    provider_name = str(override.get("provider") or route.get("provider")
                        or cfg.get("provider") or "")
    profile = profiles.get(provider_name) or {}
    profile = profile if isinstance(profile, dict) else {}

    key_env = str(override.get("key_env") or chat.get("key_env")
                  or ("" if chat.get("profile_key_only") else "DESKTOP_PET_API_KEY"))
    key_chat = dict(chat, key_env=key_env)
    for field in ("key_file", "keyring"):
        if override.get(field):
            key_chat[field] = override[field]
    # 同 stream_chat：桌宠专属 key_file 不被全局钥匙串槽位覆盖。
    if override.get("key_file"):
        key_chat["profile_key_only"] = True
    key_cfg = cfg
    if key_chat != chat:
        key_cfg = dict(cfg)
        key_cfg["chat"] = key_chat
    key = resolve_key(key_cfg)
    auth = str(profile.get("auth") or "bearer")
    if auth == "bearer" and not key:
        raise RuntimeError(f"环境变量 {key_env} 未设置")

    body = {
        "model": model,
        "messages": [{"role": "system", "content": sys_msg}] + list(messages),
        "stream": False,
    }
    max_tokens = override.get("max_tokens")
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        max_tokens = chat.get("max_tokens")
    if isinstance(max_tokens, int) and max_tokens > 0:
        body["max_tokens"] = max_tokens
    if chat.get("thinking") is False and _thinking_disabled(profile, base_url):
        body["thinking"] = {"type": "disabled"}
    if tools:
        body["tools"] = list(tools)
        body["tool_choice"] = "auto"

    headers = {"Content-Type": "application/json",
               "Accept": "application/json"}
    if auth == "bearer":
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(
        _endpoint(base_url),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    timeout = max(0.1, float(chat.get("timeout_ms") or 8000) / 1000.0)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise RuntimeError("接口返回格式异常")
    return {
        "content": _content_of(data),
        "tool_calls": _tool_calls_of(data),
        "usage": data.get("usage") if isinstance(data.get("usage"), dict) else {},
    }


def _probe_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            detail = exc.read().decode("utf-8", "replace").strip()[:160]
        except Exception:                        # noqa: BLE001
            detail = ""
        return f"接口返回 HTTP {exc.code}" + (f"：{detail}" if detail else "")
    return f"连接失败：{exc}"


def probe_search(cfg: dict, sku: str = "", stem: str = "") -> tuple[bool, str]:
    """用一次最小请求验证服务端是否接受联网搜索字段；拿到首包即断开。

    max_tokens=1、只发一条极短 user 消息；验证通过后立刻 ``close()``
    生成器（底层 with urlopen 随之关闭），不等待完整回复。只探测，
    不写盘、不改配置。返回 ``(True, 说明)`` 或 ``(False, 原因)``。
    """
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    if not isinstance(chat, dict) or not chat.get("enabled"):
        return False, "AI 对话未启用，先在「AI 对话」里打开"
    tmp = copy.deepcopy(cfg)
    tmp["chat"]["search"] = True
    tmp["chat"]["max_tokens"] = 1
    tmp["chat"]["timeout_ms"] = min(
        int(tmp["chat"].get("timeout_ms") or 8000), 5000)
    # 探测只关心搜索字段：临时关掉 json_mode，避免服务端因为
    # response_format=json_object 要求 messages 里出现 "json" 而误报 400。
    tmp["chat"]["json_mode"] = "none"
    for prof in (tmp.get("profiles") or {}).values():
        if isinstance(prof, dict):
            prof["json_mode"] = "none"
    # 这只桌宠自己的 search / max_tokens 会盖住测试值，先摘掉再测
    entry = (tmp.get("skus") or {}).get(str(sku or ""))
    holders = [entry]
    if isinstance(entry, dict):
        holders.append((entry.get("pets") or {}).get(str(stem or "")))
    for holder in holders:
        if isinstance(holder, dict) and isinstance(holder.get("chat"), dict):
            holder["chat"].pop("search", None)
            holder["chat"].pop("max_tokens", None)
    cancel = CancelToken()
    gen = stream_chat(tmp, "", [{"role": "user", "content": "1"}],
                      sku=sku, stem=stem, cancel=cancel)
    try:
        try:
            next(gen)
        except StopIteration:
            return True, "接口接受搜索参数（没有返回文本）"
        return True, "接口接受搜索参数"
    except Exception as exc:                    # noqa: BLE001
        return False, _probe_error(exc)
    finally:
        gen.close()
