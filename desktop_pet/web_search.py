#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""应用侧联网检索：本地搜索后把结果拼进 prompt，供任意接口共用。

与 ``chat_provider`` 的「服务端搜索字段」是两条独立通道：
- 本模块只在本地发搜索请求（主持人可拆多词并行），拿到标题 / 摘要 / URL；
- 结果按问题缓存，会议里 N 只桌宠共用同一份，不重复计费；
- 默认开启，但零副作用：``agent.json`` 里必须有 ``web_search`` 配置且能
  解析到 key 才会真的发请求；配好后这只桌宠默认就搜，除非在桌宠空间
  「AI → 联网检索（本地）」里显式关掉。单只对话里用户明确说
  「联网 / 天气 / 新闻」等（``turn_mode``）时，即使显式关掉也会临时搜一次。

只依赖标准库 urllib；不 import Qt，不写盘。检索失败不抛给 UI，而是返回
一段「没获取到资料」的说明，让模型直接说不知道，避免编造。
"""

from __future__ import annotations

import json
import os
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULTS = {
    "provider": "bocha",
    "endpoint": "https://api.bochaai.com/v1/web-search",
    "key_env": "BOCHA_API_KEY",
    "key_file": "",
    "max_results": 5,
    "timeout_ms": 10000,
    "freshness": "noLimit",     # noLimit / oneDay / oneWeek / oneMonth / oneYear
}

MAX_RESULTS = 10
SNIPPET_CHARS = 280
QUERY_CHARS = 300
BLOCK_CHARS = 3200
CACHE_TTL_S = 300
CACHE_SIZE = 32

_CACHE: dict[tuple, tuple[float, list[dict]]] = {}
_LOCK = threading.Lock()


def config(cfg: dict) -> dict:
    """把 ``cfg["web_search"]`` 收成稳定结构；缺失 / 类型不对全部回默认。"""
    raw = cfg.get("web_search") if isinstance(cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    for key in ("provider", "endpoint", "key_env", "key_file", "freshness"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()
    for key, lo, hi in (("max_results", 1, MAX_RESULTS),
                        ("timeout_ms", 1000, 60000)):
        try:
            value = int(raw.get(key) or DEFAULTS[key])
        except (TypeError, ValueError):
            value = DEFAULTS[key]
        out[key] = max(lo, min(hi, value))
    return out


def _key(conf: dict) -> str:
    """key 只认环境变量与 0600 文件；不复用对话接口的 key。"""
    name = conf.get("key_env") or "BOCHA_API_KEY"
    env = os.environ.get(name, "")
    if env:
        return env.strip()
    raw = str(conf.get("key_file") or "").strip()
    if not raw:
        return ""
    path = Path(os.path.expanduser(raw))
    try:
        if not path.is_file():
            return ""
        if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
            return ""
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def ready(cfg: dict) -> bool:
    """配置是否足以发起检索：provider 已实现 + 有接口 + 有 key。"""
    conf = config(cfg)
    if conf["provider"] != "bocha":
        return False
    if not urllib.parse.urlsplit(conf["endpoint"]).hostname:
        return False
    return bool(_key(conf))


def enabled_for_pet(cfg: dict, sku: str = "", stem: str = "") -> bool:
    """这只桌宠是否启用本地检索（默认开，只有显式 false 才关）。

    桌宠 / SKU 的 ``chat.web_search`` 是唯一开关；旧版本把全局默认值
    ``false`` 持久化进 ``agent.json``，这里视作「没设置」，避免升级后
    还要逐只手动打开。配置本身不可用（没 key / 接口不对）时一律返回
    ``False``，不会发任何网络请求。
    """
    if not ready(cfg):
        return False
    try:
        from .chat_contract import pet_chat_override
    except ImportError:
        from chat_contract import pet_chat_override
    override = pet_chat_override(cfg, sku, stem)
    return override.get("web_search") is not False


def mode_for_pet(cfg: dict, sku: str = "", stem: str = "") -> str:
    """返回 ``tool`` / ``inject``；没开检索返回空串。

    ``tool`` 需要接口支持 function calling；调用失败由 worker 自动退回
    ``inject``，不会让整轮对话失败。
    """
    if not enabled_for_pet(cfg, sku, stem):
        return ""
    try:
        from .chat_contract import pet_chat_override
    except ImportError:
        from chat_contract import pet_chat_override
    override = pet_chat_override(cfg, sku, stem)
    chat = cfg.get("chat") if isinstance(cfg, dict) else None
    chat = chat if isinstance(chat, dict) else {}
    mode = str(override.get("search_mode") or chat.get("search_mode")
               or "tool").strip().lower()
    return "inject" if mode == "inject" else "tool"


# 用户话里明确要联网 / 实时信息时，即使这只桌宠没开常驻检索，也临时搜一次。
# 只收「明确请求」与「必须实时数据」两类词，避免日常闲聊每句都计费。
WEB_REQUEST_WORDS = (
    "联网", "上网", "搜索", "搜一下", "搜搜", "帮我搜", "查一下", "查查",
    "帮我查", "百度", "谷歌", "天气", "气温", "下雨", "下雪", "空气质量",
    "台风", "新闻", "热搜", "实时", "最新消息", "最新新闻", "汇率", "股价",
    "比分", "现在几点",
)


def explicit_request(text: str) -> bool:
    """用户这句话是否明确要求联网 / 实时信息。"""
    raw = str(text or "")
    return bool(raw.strip()) and any(word in raw for word in WEB_REQUEST_WORDS)


def turn_mode(cfg: dict, sku: str = "", stem: str = "",
              question: str = "") -> tuple[str, bool]:
    """本轮检索模式 ``(mode, forced)``。

    用户这轮明确说了「联网 / 天气 / 新闻」等，固定走 ``inject``（先搜再喂）
    保证一定搜到，``forced`` 为真；其余情况按桌宠自己的开关与模式走，默认
    开启、模型自主决定。``forced`` 为真时调用方应跳过桌宠开关直接检索。
    """
    if not ready(cfg):
        return "", False
    enabled = enabled_for_pet(cfg, sku, stem)
    if question and explicit_request(question):
        return "inject", True
    if enabled:
        return mode_for_pet(cfg, sku, stem), False
    return "", False


def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        req.add_header(name, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except ValueError as exc:
        raise RuntimeError("搜索服务返回的不是 JSON") from exc
    if not isinstance(obj, dict):
        raise RuntimeError("搜索服务返回格式异常")
    code = obj.get("code")
    if isinstance(code, int) and code != 200:
        msg = str(obj.get("msg") or obj.get("message") or "")[:80]
        raise RuntimeError(f"搜索服务错误 {code}" + (f"：{msg}" if msg else ""))
    return obj


def parse_results(obj: dict) -> list[dict]:
    """兼容博查 ``data.webPages.value`` 与常见 ``results`` 结构。"""
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    pages = data.get("webPages") if isinstance(data.get("webPages"), dict) else {}
    items = pages.get("value")
    if not isinstance(items, list):
        items = data.get("results") if isinstance(data.get("results"), list) else []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("name") or item.get("title") or "").strip()
        url = str(item.get("url") or item.get("link") or "").strip()
        body = str(item.get("summary") or item.get("snippet")
                   or item.get("content") or "").strip()
        date = str(item.get("datePublished") or item.get("date")
                   or item.get("published") or "").strip()
        if not (title or body):
            continue
        out.append({
            "title": title or url,
            "url": url,
            "snippet": _one_line(body)[:SNIPPET_CHARS],
            "date": date[:10],
        })
    return out


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _query(text: str) -> str:
    return _one_line(text)[:QUERY_CHARS]


def _cache_get(key: tuple) -> list[dict] | None:
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is None:
            return None
        stamp, results = hit
        if now - stamp > CACHE_TTL_S:
            _CACHE.pop(key, None)
            return None
        return [dict(item) for item in results]


def _cache_put(key: tuple, results: list[dict]) -> None:
    now = time.monotonic()
    with _LOCK:
        if len(_CACHE) >= CACHE_SIZE:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)
        _CACHE[key] = (now, [dict(item) for item in results])


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def key_path() -> Path:
    """本地搜索密钥文件；与对话接口的 keys/ 分开。"""
    root = Path(os.path.expanduser("~/.config/desktop_pet/keys"))
    return root / "web_search.key"


def save_key(text: str) -> str:
    """把 key 写到本地 0600 文件，返回路径；返回空串表示没有内容。"""
    value = str(text or "").strip()
    if not value:
        return ""
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(value + "\n")
    finally:
        os.replace(tmp, path)
    return str(path)


def save_settings(endpoint: str, key_env: str = "", max_results: int = 5,
                  key_text: str = "", path=None) -> dict:
    """把界面字段写回 ``agent.json`` 的 ``web_search``；返回新配置。

    只写搜索接口，不改任何桌宠的开关；``key_text`` 非空时写入 0600
    密钥文件并记 ``key_file``，环境变量仍优先。
    """
    try:
        from .chat_contract import load_agent_config, save_agent_config
    except ImportError:
        from chat_contract import load_agent_config, save_agent_config
    cfg = load_agent_config(path)
    slot = cfg.get("web_search")
    slot = dict(slot) if isinstance(slot, dict) else {}
    slot["provider"] = "bocha"
    slot["endpoint"] = str(endpoint or "").strip()
    slot["key_env"] = str(key_env or "").strip() or "BOCHA_API_KEY"
    try:
        count = int(max_results)
    except (TypeError, ValueError):
        count = DEFAULTS["max_results"]
    slot["max_results"] = max(1, min(MAX_RESULTS, count))
    if key_text.strip():
        slot["key_file"] = save_key(key_text)
    cfg["web_search"] = slot
    save_agent_config(cfg, path)
    return cfg


def search(cfg: dict, query: str) -> list[dict]:
    """检索一次并返回结果；失败抛 RuntimeError（消息不含 key）。"""
    conf = config(cfg)
    if conf["provider"] != "bocha":
        raise RuntimeError(f"暂不支持的搜索源：{conf['provider']}")
    key = _key(conf)
    if not key:
        raise RuntimeError(f"环境变量 {conf['key_env']} 未设置")
    q = _query(query)
    if not q:
        return []
    cache_key = (conf["endpoint"], q, conf["max_results"], conf["freshness"])
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    payload = {
        "query": q,
        "summary": True,
        "count": conf["max_results"],
        "freshness": conf["freshness"],
    }
    obj = _post_json(conf["endpoint"], payload,
                     {"Authorization": f"Bearer {key}"},
                     conf["timeout_ms"] / 1000.0)
    results = [r for r in parse_results(obj) if not _is_noise(r, query)]
    results = results[:conf["max_results"]]
    if results:
        _cache_put(cache_key, results)
    return results


NOISE_WORDS = ("黄历", "老黄历", "万年历", "黄道吉日", "财神", "星座运势",
               "算命", "解梦", "周公解梦", "八字")


def _is_noise(item: dict, query: str = "") -> bool:
    """明显与时效问题无关的日历 / 运势页；问题本身就在问这些时不滤。"""
    text = " ".join(str(item.get(k) or "") for k in ("title", "snippet", "url"))
    q = str(query or "")
    if any(word in q for word in NOISE_WORDS):
        return False
    return any(word in text for word in NOISE_WORDS)


def block(results: list[dict], query: str = "") -> str:
    """把结果拼成一段可放进 system / user 的说明。"""
    head = "[联网资料]"
    if query:
        head += f" 查询「{_query(query)}」"
    if not results:
        return (head + "\n本次没有检索到可用资料。涉及实时信息时请直接说明"
                "没有查到，不要编造数字、日期或链接。\n")
    lines = [f"{head}（共 {len(results)} 条，按相关度排序）"]
    for i, item in enumerate(results, 1):
        title = item.get("title") or "（无标题）"
        date = item.get("date") or ""
        lines.append(f"{i}. {title}" + (f"（{date}）" if date else ""))
        if item.get("url"):
            lines.append(f"   {item['url']}")
        if item.get("snippet"):
            lines.append(f"   {item['snippet']}")
    lines.append("以上资料来自外部检索。只依据资料回答；先忽略与问题无关的"
                 "条目（黄历、万年历、星座、广告、导航站等），并核对地名 /"
                 "行政区是否与问题一致，优先官方 / 气象 / 权威媒体；资料没覆盖"
                 "的部分直接说明没有查到，不要编造数字、日期或链接；来源只列"
                 "实际引用的链接。")
    text = "\n".join(lines)
    return text[:BLOCK_CHARS] + ("\n…（资料过长已截断）\n"
                                 if len(text) > BLOCK_CHARS else "")


def _parse_queries(text: str, limit: int) -> list[str]:
    """从模型回复里取检索词：优先 JSON 数组，其次逐行取。"""
    raw = str(text or "").strip()
    data = None
    start, end = raw.find("["), raw.rfind("]")
    if 0 <= start < end:
        try:
            data = json.loads(raw[start:end + 1])
        except ValueError:
            data = None
    if not isinstance(data, list):
        data = [line.strip(" -•\t") for line in raw.splitlines() if line.strip()]
    out: list[str] = []
    for item in data:
        q = str(item).strip().strip('"').strip("'")
        if q and q not in out and len(q) <= 80:
            out.append(q)
    return out[:limit]


def _fallback_queries(question: str, limit: int = 3) -> list[str]:
    q = str(question or "").strip()
    if not q:
        return []
    out = [q]
    if len(q) >= 6:
        out.append(f"{q} 最新进展")
    return out[:limit]


def plan_queries(cfg: dict, question: str, limit: int = 3) -> list[str]:
    """让模型把问题拆成 1~3 条检索词；失败退回原问题（必要时加一条进展）。"""
    try:
        from .chat_provider import complete_once
    except ImportError:
        from chat_provider import complete_once
    prompt = (f"你是检索助手。把用户问题拆成 1-{limit} 条中文网页搜索词，"
              "覆盖不同侧面，不要重复；查询词保持简短（2~8 个词），"
              "不要写成整句，不要加问号、日期、年份或「今天 / 现在」这类相对时间；"
              "不要包含黄历、万年历、星座、算命、解梦等无关词；"
              "只输出 JSON 数组，例如 [\"…\"]。")
    try:
        reply = complete_once(cfg, prompt,
                              [{"role": "user", "content": question}])
    except Exception:                        # noqa: BLE001 —— 拆词失败不影响检索
        return _fallback_queries(question, limit)
    queries = _parse_queries(str(reply.get("content") or ""), limit)
    return queries or _fallback_queries(question, limit)


def supplement_queries(cfg: dict, question: str, seen: list[str],
                       limit: int = 2, exclude=()) -> list[str]:
    """资料不够时让模型换关键词补搜；失败退回「原问题 + 最新」。"""
    try:
        from .chat_provider import complete_once
    except ImportError:
        from chat_provider import complete_once
    titles = "；".join(str(t) for t in seen[:5] if t) or "（无）"
    prompt = (f"已有资料还不够。请换不同角度再给 1-{limit} 条中文搜索词，"
              "从官方 / 实况 / 预报 / 数据源等侧面切入；查询词简短（2~8 个词），"
              "不要改日期、不要堆同义词、不要重复已有查询，"
              "不要包含黄历、万年历、星座等无关词；只输出 JSON 数组。"
              f"已有资料标题：{titles}")
    try:
        reply = complete_once(cfg, prompt,
                              [{"role": "user", "content": question}])
    except Exception:                        # noqa: BLE001 —— 补搜拆词失败不算错
        reply = {}
    queries = [q for q in _parse_queries(
        str(reply.get("content") or ""), limit * 2) if q not in exclude]
    return queries[:limit] or [f"{str(question).strip()} 最新"]


def _dedupe(results: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for item in results:
        key = str(item.get("url") or item.get("title") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def research(cfg: dict, question: str, *, max_queries: int = 3,
             rounds: int = 20, target: int = 10) -> str:
    """主持人检索：拆多词并行搜，资料不够就换词继续搜，直到够或到上限。

    与 Trae 的做法对齐：默认先拆 3 条；合并去重后少于 ``target`` 条时，
    由模型换关键词继续补搜，最多 ``rounds`` 轮（默认 20），不重复已用查询。
    全桌共用同一份结果；未配置或全部失败时返回说明，不抛异常。
    """
    if not ready(cfg):
        return ""
    limit = max(1, min(8, int(max_queries)))
    total_rounds = max(1, min(20, int(rounds)))
    target = max(1, int(target))
    queries = plan_queries(cfg, question, limit)
    used = set(queries)
    errors: list[Exception] = []

    def batch(items: list[str]) -> list[dict]:
        def run(q: str) -> list[dict]:
            try:
                return search(cfg, q)
            except Exception as exc:         # noqa: BLE001 —— 单条失败不拖垮整场
                errors.append(exc)
                return []

        with ThreadPoolExecutor(max_workers=max(1, len(items))) as pool:
            out = []
            for part in pool.map(run, items):
                out.extend(part)
        return out

    rows = batch(queries)
    merged = _dedupe(rows)
    round_no = 1
    while len(merged) < target and round_no < total_rounds:
        seen = [str(r.get("title") or "") for r in merged]
        extras = [q for q in supplement_queries(
            cfg, question, seen, 2, exclude=used)
            if q not in used][:2]
        if not extras:
            break
        used.update(extras)
        queries.extend(extras)
        rows.extend(batch(extras))
        merged = _dedupe(rows)
        round_no += 1
    if not merged:
        if errors:
            msg = str(errors[0]).strip()[:80] or errors[0].__class__.__name__
            return (f"[联网资料] 检索失败：{msg}\n"
                    "请直接说明无法获取实时信息，不要编造数字、日期或链接。\n")
        return block([], question)
    cap = max(10, config(cfg)["max_results"] * 2)
    return block(merged[:cap], " / ".join(queries))


def block_for(cfg: dict, query: str) -> str:
    """搜一次并返回注入块；未配置 / 失败都返回说明，不抛异常。"""
    if not ready(cfg):
        return ""
    try:
        results = search(cfg, query)
    except Exception as exc:                 # noqa: BLE001 —— 不能因此中断对话
        msg = str(exc).strip()[:80] or exc.__class__.__name__
        return (f"[联网资料] 检索失败：{msg}\n"
                "请直接说明无法获取实时信息，不要编造数字、日期或链接。\n")
    return block(results, query)


def sources_footer(results: list[dict], limit: int = 5) -> str:
    """把实际检索到的来源拼成回答脚注；没有可点链接时返回空串。"""
    seen = set()
    lines = []
    for item in results or []:
        url = str(item.get("url") or "").strip()
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        title = str(item.get("title") or "").strip() or url
        lines.append(f"- {title} {url}")
        if len(lines) >= limit:
            break
    return ("\n\n来源：\n" + "\n".join(lines)) if lines else ""


def attach_sources(text: str, results: list[dict]) -> str:
    """正文没带链接时补来源脚注；已有链接就不重复附。"""
    body = str(text or "")
    if "http" in body:
        return body
    return body + sources_footer(results)


def capture_for_pet(cfg: dict, sku: str, stem: str, query: str,
                    sink: list[dict], force: bool = False) -> str:
    """单只桌宠入口：先搜再把结果行追加到 ``sink``，供回答补来源脚注。

    ``force`` 用于用户本轮明确要求联网、但桌宠常驻开关未开的一次性检索。
    """
    if not (force or enabled_for_pet(cfg, sku, stem)) or not ready(cfg):
        return ""
    try:
        rows = search(cfg, query)
    except Exception as exc:                 # noqa: BLE001 —— 不能因此中断对话
        msg = str(exc).strip()[:80] or exc.__class__.__name__
        return (f"[联网资料] 检索失败：{msg}\n"
                "请直接说明无法获取实时信息，不要编造数字、日期或链接。\n")
    sink.extend(rows)
    return block(rows, query)


def block_for_pet(cfg: dict, sku: str, stem: str, query: str) -> str:
    """单只桌宠入口：先看它有没有开本地检索，再决定是否真发请求。"""
    if not enabled_for_pet(cfg, sku, stem):
        return ""
    return block_for(cfg, query)
