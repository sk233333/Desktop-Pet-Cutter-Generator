#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行时多 Agent 互讨论（AUTH-04）：只产出文本与讨论记录。

本模块刻意保持无副作用：只返回讨论文本和结构化记录，不写状态、不写盘、
不自动裁决，也不读写表情/眨眼数据。所有模型调用都通过调用方注入的
``runner(prompt) -> str | dict`` 串行完成，不启动线程或进程，也不依赖 Qt。

为避免运行失控，轮数、Agent 数、单条回答长度与传给下一轮的上下文总量
都有硬上限。
"""

from __future__ import annotations

import re
import time
import unicodedata

MAX_ROUNDS = 3
MAX_UNTIL_ROUNDS = 8          # 「讨论到底」的硬上限，防无限循环
MAX_AGENTS = 4
MAX_CHARS = 400
CONVERGE_RATIO = 0.55         # 两两相似度都到这里就算统一结论


def _clamp_int(value, default, lo, hi) -> int:
    """把 value 转成整数并夹到 [lo, hi]；非法值回落到 default。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(default)
        except (TypeError, ValueError):
            number = lo
    return max(lo, min(hi, number))


def _as_text(value) -> str:
    return value if isinstance(value, str) else ""


def now_line(now=None) -> str:
    """本地时间一行，带星期；模型没有实时时钟，只能由 prompt 提供。"""
    stamp = time.localtime() if now is None else time.localtime(now)
    week = "一二三四五六日"[stamp.tm_wday]
    return time.strftime("%Y年%m月%d日 %H:%M", stamp) + f" 星期{week}"


def _normalize(text: str) -> str:
    """归一化：去掉空白与标点，只保留实义字符。"""
    kept = []
    for char in text:
        if char.isspace():
            continue
        if unicodedata.category(char).startswith("P"):
            continue
        kept.append(char)
    return "".join(kept)


def _bigrams(text: str) -> set[str]:
    key = _normalize(text)
    if len(key) < 2:
        return {key} if key else set()
    return {key[i:i + 2] for i in range(len(key) - 1)}


def _similarity(left: str, right: str) -> float:
    """字符二元组 Jaccard；用来判断是否已经说到同一个结论。"""
    a, b = _bigrams(left), _bigrams(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


AGREE_WORDS = ("同意", "赞成", "认可")
DISAGREE_WORDS = ("不同意", "不赞成", "不认可")
_SENTENCE_ENDS = "。！？!?；;\n"
STANCE_WINDOW = 100           # 表态窗口：模型可能先写「核对：…」再表态
_VERDICT_SENTENCE_MAX = 16    # 独立表态句（归一化后）最多这么长
_SENTENCE_SPLIT = re.compile(r"[。！？!?；;\n]")
_LEAD_PREFIXES = ("我同意", "我也同意", "我赞成", "我认可", "同意", "赞成",
                  "认可", "最终结论", "我的结论", "答案是", "结论是",
                  "答案", "结论", "简答", "回答")
_LEAD_SEPARATORS = ("——", "—", "：", "，", "、", ",", ";")
_PREFIX_TRIM = "，,：: 、\u3000"
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
              "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_NUMBER_CHARS = set("0123456789") | set(_CN_DIGITS) | set(_CN_UNITS)
NUMBER_HINTS = ("多少", "几", "等于", "计算", "求")


def _asks_number(question: str) -> bool:
    """问题是不是在要一个数（多少岁 / 2+3=？ / 等于几）。"""
    text = _as_text(question)
    if any(char.isdigit() or char in _CN_DIGITS for char in text):
        return True
    return any(hint in text for hint in NUMBER_HINTS)


def _number_value(run: str):
    """把数字串（阿拉伯或中文）转成数值；无法解析返回 None。"""
    if not run:
        return None
    if all(char in "0123456789" for char in run):
        return int(run)
    if not any(char in _CN_DIGITS or char in _CN_UNITS for char in run):
        return None
    total, number = 0, 0
    for char in run:
        if char in _CN_DIGITS:
            number = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            total += (number or 1) * _CN_UNITS[char]
            number = 0
        else:
            return None
    return total + number


def _trailing_answer(key: str):
    """第一句末尾的数值结论：(数值, 单位)；结尾没有干净的数字就返回 None。

    数字后面最多挂 2 个字（岁 / 个月 / 元），挂得太长说明数字只是一句
    解释的一部分（如「3 天不够」），不能当成结论。
    """
    tail = 0
    while tail < len(key) and key[-1 - tail] not in _NUMBER_CHARS:
        tail += 1
    if tail >= len(key) or tail > 2:
        return None
    end = len(key) - tail
    start = end
    while start > 0 and key[start - 1] in _NUMBER_CHARS:
        start -= 1
    value = _number_value(key[start:end])
    if value is None:
        return None
    return value, key[end:]


def _lead(text: str) -> str:
    """取第一句结论（到第一个句末标点），用于比较短答案是否一致。"""
    raw = _as_text(text).strip()
    for position, char in enumerate(raw):
        if char in _SENTENCE_ENDS:
            raw = raw[:position]
            break
    # 「同意，结论：2+3=5」：前缀可能连着出现，且后面跟着逗号 / 冒号
    changed = True
    while changed and raw:
        changed = False
        for prefix in _LEAD_PREFIXES:
            if raw.startswith(prefix):
                raw = raw[len(prefix):].lstrip(_PREFIX_TRIM)
                changed = True
                break
    # 结论后面常接破折号 / 逗号再解释（「5——这种题…」），只比结论那段
    for separator in _LEAD_SEPARATORS:
        position = raw.find(separator)
        if position > 0:
            raw = raw[:position]
    return _normalize(raw)


def _lead_same(left: str, right: str, numeric: bool = False) -> bool:
    """两句结论是否一致：相同、数值答案相同、或是一方开头。

    `numeric=True`（问题在要一个数）时，用第一句末尾的数字作答比较，
    「四岁」「4岁」「4」都算同一个结论；数字不同则直接判为分歧。
    """
    a, b = _lead(left), _lead(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if numeric:
        answer_a, answer_b = _trailing_answer(a), _trailing_answer(b)
        if answer_a is not None and answer_b is not None:
            if answer_a[0] != answer_b[0]:
                return False
            unit_a, unit_b = answer_a[1], answer_b[1]
            return unit_a == unit_b or not unit_a or not unit_b
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if short.isdigit():
        return long.startswith(short) or long.endswith(short)
    return len(short) >= 4 and long.startswith(short)


def _stance(text: str) -> str:
    """看回答里的明确表态：agree / disagree / ''（没明确表态）。

    先按句读切成短句：模型常先写一段「核对：…」，再单独一句
    「**同意。**」。只看开头 STANCE_WINDOW 个字会漏掉这种后置表态
    （实测一条三行核对后，表态落在第 158 个字）。只有短句里出现表态
    词才算，正文长句里的「我不同意……」仍走原窗口规则判断，避免把
    顺带提到的「同意」误当成整轮结论。
    """
    raw = _as_text(text)
    agree = disagree = False
    for chunk in _SENTENCE_SPLIT.split(raw):
        key = _normalize(chunk)
        if not key or len(key) > _VERDICT_SENTENCE_MAX:
            continue
        if any(word in key for word in DISAGREE_WORDS):
            disagree = True
        elif any(word in key for word in AGREE_WORDS):
            agree = True
    if disagree:
        return "disagree"
    if agree:
        return "agree"
    head = _normalize(raw)[:STANCE_WINDOW]
    if not head:
        return ""
    if any(word in head for word in DISAGREE_WORDS):
        return "disagree"
    if any(word in head for word in AGREE_WORDS):
        return "agree"
    return ""


def converged(replies, threshold: float = CONVERGE_RATIO,
              numeric: bool = False) -> bool:
    """本轮已形成统一结论：全员明确同意，结论一致，或两两相似度达标。

    少于两条非空回答不算收敛：只有一方表过态（或其余回答失败）时没有
    可对照的第二方，不能据此提前结束讨论。任一方明确「不同意」也不算
    收敛，即使措辞上有大量重合。`numeric=True` 表示问题在要一个数，
    此时第一句末尾的数字答案相同（四岁 / 4 岁）也算一致。
    """
    texts = [_as_text(r.get("text")).strip()
             for r in replies or [] if isinstance(r, dict)]
    texts = [t for t in texts if t]
    if len(texts) < 2:
        return False
    stances = [_stance(text) for text in texts]
    if any(stance == "disagree" for stance in stances):
        return False
    if all(stance == "agree" for stance in stances):
        return True
    # 第一句结论一致也算统一（如「2」「2」「我认为1+1等于2」）
    if all(_lead_same(texts[i], texts[j], numeric=numeric)
           for i in range(len(texts)) for j in range(i + 1, len(texts))):
        return True
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if _similarity(texts[i], texts[j]) < threshold:
                return False
    return True


def _parse_agents(agents, limit: int) -> list[dict]:
    """接受 ["A"] 或 [{"name","persona"}]，丢弃无名条目后截断到 limit。"""
    items = list(agents) if isinstance(agents, (list, tuple)) else []
    parsed: list[dict] = []
    for item in items:
        if isinstance(item, str):
            name, persona = item.strip(), ""
        elif isinstance(item, dict):
            name = _as_text(item.get("name")).strip()
            persona = _as_text(item.get("persona")).strip()
        else:
            continue
        if not name:
            continue
        parsed.append({"name": name, "persona": persona})
    return parsed[:limit]


def _reply_text(raw) -> str:
    if isinstance(raw, dict):
        return _as_text(raw.get("text"))
    return _as_text(raw)


def _fit_previous(items, budget: int) -> list[dict]:
    """把上一轮观点按顺序填入 budget 字符，超出部分截断丢弃。"""
    fitted: list[dict] = []
    remaining = max(0, budget)
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = _as_text(item.get("text")).strip()
        if not text or remaining <= 0:
            continue
        if len(text) > remaining:
            text = text[:remaining]
        fitted.append({
            "agent": _as_text(item.get("agent")).strip(),
            "text": text,
        })
        remaining -= len(text)
    return fitted


def build_prompt(question, agent, *, round_no, previous, own=None,
                 rebuttal: bool = False,
                 previous_title: str = "上一轮其他人的观点",
                 now=None) -> str:
    """拼出单个 Agent 的提示词：名字/人设、问题、他人观点、自己上一轮。"""
    if isinstance(agent, dict):
        name = _as_text(agent.get("name")).strip()
        persona = _as_text(agent.get("persona")).strip()
    else:
        name, persona = _as_text(agent).strip(), ""
    question = _as_text(question).strip()

    head = f"你是{name}" if name else "你是讨论参与者"
    if persona:
        head += f"（{persona}）"
    head += (f"，这是第{_clamp_int(round_no, 1, 1, MAX_UNTIL_ROUNDS)}"
             "轮讨论。")

    lines = [head, f"问题：{question}",
             f"当前时间：{now_line(now)}"]

    previous_lines = []
    for item in previous or []:
        if not isinstance(item, dict):
            continue
        text = _as_text(item.get("text")).strip()
        if not text:
            continue
        who = _as_text(item.get("agent")).strip()
        previous_lines.append(f"- {who}：{text}" if who else f"- {text}")
    if previous_lines:
        lines.append(f"{previous_title}：")
        lines.extend(previous_lines)

    own_text = _as_text(own.get("text")).strip() if isinstance(own, dict) else ""
    if own_text:
        lines.append("你上一轮的观点：")
        lines.append(f"- {own_text}")

    if rebuttal:
        lines.append("请先逐条核对上面观点的事实与理由，再给出你的判断：")
        lines.append("- 如果核心结论一致，直接说「同意」，并用一句补充你认为最"
                     "关键的理由；不要为了显得独立而制造分歧。")
        lines.append("- 只有存在实质性分歧（事实、逻辑或取舍不同）时才说"
                     "「不同意」，指出具体是哪一条、为什么它不成立，再给出你"
                     "的结论。")
        lines.append("- 不要复述别人的话，也不要为了反驳而反驳；如果你因此"
                     "修正了自己的结论，说明是哪条理由改变了你。")
    else:
        lines.append("请在第一句直接给出你的结论，再用一两句话说明理由；"
                     "只给出你自己的看法，不要复述别人的话。")
    return "\n".join(lines)


def discuss(question, agents, runner, *, rounds=2, max_agents=4,
            max_chars=400, until_done=False, should_stop=None,
            start_round=1, start_offset=0, carry=None, now=None) -> dict:
    """让多个 Agent 串行多轮互看互评，返回文本与讨论记录。

    每轮按顺序让每个 Agent 看到「问题 + 上一轮其他人的回答」；runner
    抛错或返回空只记为该条错误，不中断整体讨论。本函数不裁决、不写盘。

    - `until_done=True`：最多 MAX_UNTIL_ROUNDS 轮；每轮结束把本轮发言单独
      存成一个 round 切片，只对这个切片做收敛确认，不回看历史；确认为真
      立即结束，剩余轮次全部丢弃；
    - `should_stop()` 返回 True 时立刻停止，不再调用任何 Agent；
    - `start_round` / `start_offset` / `carry`：从第 start_round 轮的第
      start_offset 只桌宠接着讨论（「继续」用），carry 是该轮已经说过的
      发言；不传就是从第 1 轮第一只开始。
    - `now`：固定「当前时间」用的时间戳，默认取本机时间（测试用）。
    """
    first_round = max(1, _clamp_int(start_round, 1, 1, MAX_UNTIL_ROUNDS))
    if until_done:
        # 整场讨论最多 8 轮：接着上次的轮次往下数，不重新计数
        total_rounds = max(1, MAX_UNTIL_ROUNDS - (first_round - 1))
    else:
        total_rounds = _clamp_int(rounds, 2, 0, MAX_ROUNDS)
    limit = _clamp_int(max_agents, MAX_AGENTS, 0, MAX_AGENTS)
    budget = _clamp_int(max_chars, MAX_CHARS, 1, MAX_CHARS)

    parsed = _parse_agents(agents, limit)
    if not parsed:
        return {
            "ok": False,
            "reason": "no_agents",
            "rounds": [],
            "transcript": [],
            "consensus": "",
            "conflicts": [],
            "converged": False,
            "stopped": False,
        }

    offset = _clamp_int(start_offset, 0, 0, len(parsed))
    question_text = _as_text(question).strip()
    numeric_question = _asks_number(question_text)
    rounds_out: list[dict] = []
    transcript: list[dict] = []
    errors = 0
    stopped = False
    reached = False

    # carry：续写那一轮里已经说过的发言，按当时的桌宠位置带上 index
    previous: list[dict] = []
    for position, item in enumerate(carry or []):
        if not isinstance(item, dict):
            continue
        text = _as_text(item.get("text")).strip()
        if not text:
            continue
        try:
            index = int(item.get("index"))
        except (TypeError, ValueError):
            index = position
        if not 0 <= index < len(parsed):
            continue
        previous.append({
            "agent": _as_text(item.get("agent")).strip(),
            "text": text,
            "index": index,
        })

    def _halt() -> bool:
        return bool(should_stop is not None and should_stop())

    for step in range(total_rounds):
        round_no = first_round + step
        if _halt():
            stopped = True
            break
        replies: list[dict] = []
        reply_index: list[int] = []           # 每条回答对应的真实桌宠位置
        for index, agent in enumerate(parsed):
            if step == 0 and index < offset:
                continue                      # 续写：前面的人已经说过了
            if _halt():
                stopped = True
                break
            others = [
                {"agent": item["agent"], "text": item["text"]}
                for item in previous
                if item["index"] != index
            ]
            own = next(
                (item for item in previous if item["index"] == index), None)
            prompt = build_prompt(
                question_text,
                agent,
                round_no=round_no,
                previous=_fit_previous(others, budget),
                own=own,
                rebuttal=bool(until_done and round_no >= 2),
                previous_title=("本轮已发言者的观点"
                                if (step == 0 and offset > 0)
                                else "上一轮其他人的观点"),
                now=now,
            )
            try:
                raw = runner(prompt)
            except Exception as exc:      # runner 失败只影响这一条
                raw = None
                err = str(exc)
            else:
                err = ""
            text = _reply_text(raw).strip()[:budget]
            error = not text
            if error:
                errors += 1
            replies.append({
                "agent": agent["name"],
                "text": text,
                "error": error,
                "error_msg": err,
            })
            reply_index.append(index)
            transcript.append({
                "agent": agent["name"],
                "round": round_no,
                "text": text,
            })
        if replies:
            # 本轮切片：只把这一轮单独存下来，作为唯一的收敛确认窗口
            round_slice = {"round": round_no, "replies": replies}
            rounds_out.append(round_slice)
            previous = [
                {"agent": reply["agent"], "text": reply["text"],
                 "index": position}
                for reply, position in zip(replies, reply_index)
                if reply["text"]
            ]
        if stopped:
            break
        if until_done and converged(replies, numeric=numeric_question):
            # 本轮切片已统一：立刻结束，后面排队的轮次全部丢弃
            reached = True
            break

    # 只依据最后一轮统计共识与分歧
    groups: dict[str, dict] = {}
    order: list[str] = []
    last_replies = rounds_out[-1]["replies"] if rounds_out else []
    previous_texts: list[str] = []
    for reply in last_replies:
        text = reply["text"]
        if not text:
            continue
        previous_texts.append(text)
        key = _normalize(text)
        if not key:
            continue
        if key not in groups:
            groups[key] = {"text": text, "count": 0}
            order.append(key)
        groups[key]["count"] += 1

    # 末轮全员明确同意、或第一句结论一致：措辞不同也算统一，不再报「分歧」
    all_agree = (len(previous_texts) >= 2
                 and all(_stance(text) == "agree" for text in previous_texts))
    all_lead_same = (len(previous_texts) >= 2
                     and all(_lead_same(previous_texts[i], previous_texts[j],
                                        numeric=numeric_question)
                             for i in range(len(previous_texts))
                             for j in range(i + 1, len(previous_texts))))
    unified = all_agree or all_lead_same

    consensus = ""
    if order:
        best = max(groups[key]["count"] for key in order)
        winners = [key for key in order if groups[key]["count"] == best]
        if len(winners) == 1:
            consensus = groups[winners[0]]["text"]
        elif unified:
            # 全员同意以第一条为准；只有结论一致时取最短那句，别把玩笑话当结论
            consensus = (previous_texts[0] if all_agree
                         else min(previous_texts, key=len))

    conflicts = []
    # 被停止的那一轮没走完，不能拿残缺切片报「分歧」
    if not stopped and len(order) > 1 and not unified:
        conflicts.append({"variants": [groups[key]["text"] for key in order[:3]]})

    return {
        "ok": True,
        "reason": "stopped" if stopped else "ok",
        "rounds": rounds_out,
        "transcript": transcript,
        "consensus": consensus,
        "conflicts": conflicts,
        "errors": errors,
        "until_done": bool(until_done),
        "converged": bool(reached),
        "stopped": bool(stopped),
    }


def summarize(result, *, max_chars=400) -> str:
    """给气泡展示的一段话：优先共识，其次最多拼两条非空回答。"""
    if not isinstance(result, dict):
        return ""
    budget = _clamp_int(max_chars, MAX_CHARS, 1, MAX_CHARS)

    consensus = _as_text(result.get("consensus")).strip()
    if consensus:
        return consensus[:budget]

    texts: list[str] = []
    rounds = result.get("rounds")
    if isinstance(rounds, (list, tuple)) and rounds:
        last = rounds[-1]
        replies = last.get("replies") if isinstance(last, dict) else None
        for reply in replies or []:
            if not isinstance(reply, dict):
                continue
            text = _as_text(reply.get("text")).strip()
            if text:
                texts.append(text)
            if len(texts) >= 2:
                break

    if not texts:
        for item in result.get("transcript") or []:
            if not isinstance(item, dict):
                continue
            text = _as_text(item.get("text")).strip()
            if text:
                texts.append(text)
            if len(texts) >= 2:
                break

    if not texts:
        return ""
    return "；".join(texts)[:budget]
