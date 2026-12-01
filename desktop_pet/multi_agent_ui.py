#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多 Agent 扇出窗口：同一问题交给 2~3 个 Agent，各出报告并标冲突。

Agent 来源：优先用「开会评审」的角色（各自 profile / chat 覆盖），
没有开会配置时退回已保存的模型配置。全部只读、不写盘。
"""

from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMessageBox, QPlainTextEdit,
                             QPushButton, QSpinBox, QVBoxLayout)

try:
    from .chat_contract import NORMAL_MAX_TOKENS, clamp_max_tokens, load_agent_config
    from .chat_provider import CancelToken
    from .model_profiles import load_profiles
    from .multi_agent_runtime import (MAX_AGENTS, MAX_EXPERT_CHARS, SYS_EXPERT, SYS_EXPERT_HOST,
                                      build_expert_summary_prompt, now_line)
    from .persona_card import guard_reply, persona_block
except ImportError:
    from chat_contract import NORMAL_MAX_TOKENS, clamp_max_tokens, load_agent_config
    from chat_provider import CancelToken
    from model_profiles import load_profiles
    from multi_agent_runtime import (MAX_AGENTS, MAX_EXPERT_CHARS, SYS_EXPERT, SYS_EXPERT_HOST,
                                     build_expert_summary_prompt, now_line)
    from persona_card import guard_reply, persona_block

SYS_MSG = "你是独立评审 Agent。只给结论和关键理由，不要解释过程，不要调用工具。"
SYS_DISCUSS = (
    "你是会议参与者。先认真核对其他人的事实与理由，再决定同意还是不同意；"
    "只有实质性分歧才反驳，不要为了不同而制造分歧，也不要复述别人的话。"
    "只给判断和关键理由，不要调用工具。")
SYS_HOST = "你是会议主持人。只给最终结论和关键理由，不要复述过程，不要调用工具。"
# 讨论回答至少给这么多 token：全局默认 512 时，推理型模型也会把预算
# 全用在思考上，正文为空（表现为「空 / 失败」）。
MIN_DISCUSS_TOKENS = NORMAL_MAX_TOKENS
EXPERT_REVIEW_TIMEOUT_SECONDS = 180


def _profile_cfg(base: dict, entry: dict) -> dict:
    """把一条已保存配置套到全局 cfg 上；只复制，不改原对象。"""
    cfg = dict(base)
    chat = dict(base.get("chat") or {})
    for key in ("base_url", "model", "key_env"):
        value = str(entry.get(key) or "").strip()
        if value:
            chat[key] = value
    cfg["chat"] = chat
    if "provider" in entry:
        cfg["provider"] = str(entry.get("provider") or "")
    return cfg


def build_agents(limit: int = 3) -> list[dict]:
    """优先开会角色，其次已保存配置；返回 name / cfg / sku / task。"""
    base = load_agent_config()
    try:
        from .meeting import (load_meeting_config, meeting_ready,
                              normalize_config, role_config)
    except ImportError:
        from meeting import (load_meeting_config, meeting_ready,
                             normalize_config, role_config)
    conf = normalize_config(load_meeting_config())
    out: list[dict] = []
    if meeting_ready(conf):
        roles = list(conf.get("roles") or []) + [conf.get("devil")]
        for role in roles[:limit]:
            if not isinstance(role, dict):
                continue
            out.append({"name": str(role.get("name") or "角色"),
                        "cfg": role_config(base, role),
                        "sku": str(role.get("sku") or ""),
                        "task": str(role.get("task") or "chat")})
        if out:
            return out
    profiles = load_profiles()
    for name in sorted(profiles)[:limit]:
        entry = profiles.get(name)
        if not isinstance(entry, dict):
            continue
        out.append({"name": name, "cfg": _profile_cfg(base, entry),
                    "sku": "", "task": "chat"})
    return out


class FanOutWorker(QThread):
    """顺序问每个 Agent；只回报文本，不写盘。"""

    step = pyqtSignal(int, str)
    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, agents: list[dict], question: str, parent=None):
        super().__init__(parent)
        self.agents = list(agents)
        self.question = question
        self._stop = False

    def cancel(self):
        """只阻止后续 Agent 开跑；当前 HTTP 请求等它自己超时。"""
        self._stop = True

    def run(self):
        try:
            try:
                from .chat_provider import stream_chat
                from .multi_agent import debate_gate, fan_out
                from .usage_meter import record_usage
            except ImportError:
                from chat_provider import stream_chat
                from multi_agent import debate_gate, fan_out
                from usage_meter import record_usage
            iterator = iter(enumerate(self.agents))

            def runner(prompt):
                index, agent = next(iterator)
                if self._stop:
                    raise RuntimeError("已取消")
                self.step.emit(index, agent["name"])
                text = "".join(
                    t for t in stream_chat(
                        agent["cfg"], SYS_MSG,
                        [{"role": "user", "content": prompt}],
                        sku=agent.get("sku") or "",
                        task=agent.get("task") or "chat") if t)
                record_usage(agent["cfg"], "multi_agent", prompt, text)
                return {"text": text}

            prompts = [
                f"你是「{a['name']}」。请独立回答下面的问题，"
                f"给出结论和理由：\n{self.question}"
                for a in self.agents]
            out = fan_out(prompts, runner, max_agents=len(self.agents))
            reports = []
            for i, rep in enumerate(out.get("reports") or []):
                reports.append({"name": self.agents[i]["name"],
                                "topic": self.question,
                                "text": str(rep.get("text") or "")})
            gate = debate_gate(reports)
            self.done.emit({"reports": reports,
                            "conflicts": gate.get("conflicts") or []})
        except Exception as exc:                 # 网络 / 配置错误都回窗口
            self.failed.emit(str(exc))


class MultiAgentDialog(QDialog):
    """输入问题 → 扇出 → 报告 + 冲突；不落盘。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("多 Agent 扇出")
        self.resize(720, 620)
        self.setMinimumSize(560, 460)
        self._worker = None

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        head = QLabel("多 Agent 扇出")
        head.setStyleSheet("font-size:18px;font-weight:800;")
        lay.addWidget(head)
        sub = QLabel("同一问题分别问 2~3 个 Agent；只读报告与冲突，"
                     "不写 manifest、不自动执行。角色优先取「开会评审」配置，"
                     "没有就退回已保存的模型配置。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#7b8798;")
        lay.addWidget(sub)

        row = QHBoxLayout()
        row.addWidget(QLabel("选择 Agent（最多 3 个）"))
        row.addStretch(1)
        lay.addLayout(row)
        self.list_agents = QListWidget()
        self.list_agents.setMaximumHeight(120)
        lay.addWidget(self.list_agents)
        self._fill_agents()

        lay.addWidget(QLabel("问题 / 方案"))
        self.ed_question = QPlainTextEdit()
        self.ed_question.setPlaceholderText(
            "例如：这个功能是否应该默认开启？有哪些风险？")
        self.ed_question.setMinimumHeight(110)
        lay.addWidget(self.ed_question)

        lay.addWidget(QLabel("各 Agent 报告"))
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setPlaceholderText("还没有结果。")
        lay.addWidget(self.out, 1)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#7b8798;")
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        self.btn_go = QPushButton("开始扇出")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._start)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_go)
        lay.addLayout(btns)

    def _fill_agents(self):
        """列出可用的开会角色 / 已保存配置，默认勾前两个。"""
        self.list_agents.clear()
        for i, agent in enumerate(build_agents(6)):
            item = QListWidgetItem(agent["name"])
            item.setData(Qt.ItemDataRole.UserRole, agent)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i < 2
                               else Qt.CheckState.Unchecked)
            self.list_agents.addItem(item)

    def _selected_agents(self) -> list[dict]:
        out = []
        for i in range(self.list_agents.count()):
            item = self.list_agents.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return [a for a in out if isinstance(a, dict)][:3]

    def _cancel(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status.setText("已请求取消；当前 Agent 返回后停止。")

    def _start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        question = self.ed_question.toPlainText().strip()
        if not question:
            self.status.setText("先写一个问题。")
            return
        agents = self._selected_agents()
        if not agents:
            QMessageBox.information(
                self, "多 Agent 扇出",
                "先勾选至少一个 Agent：角色来自开会评审，或已保存的模型配置。")
            return
        self.btn_go.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.out.setPlainText("")
        self.status.setText(f"正在问 {len(agents)} 个 Agent…")
        self._worker = FanOutWorker(agents, question, parent=self)
        self._worker.step.connect(
            lambda i, name: self.status.setText(
                f"第 {i + 1}/{len(agents)} 个：{name}…"))
        self._worker.done.connect(self._show)
        self._worker.failed.connect(self._fail)
        self._worker.finished.connect(self._finished)
        self._worker.start()

    def _finished(self):
        self.btn_go.setEnabled(True)
        self.btn_cancel.setEnabled(False)

    def _show(self, result: dict):
        blocks = []
        for rep in result.get("reports") or []:
            blocks.append(f"【{rep.get('name')}】\n{rep.get('text') or '（空）'}")
        conflicts = result.get("conflicts") or []
        if conflicts:
            lines = ["【冲突】"]
            for item in conflicts:
                variants = " / ".join(str(v) for v in item.get("variants") or [])
                lines.append(f"- {item.get('topic')}: {variants}")
            blocks.append("\n".join(lines))
        self.out.setPlainText("\n\n".join(blocks) or "（没有报告）")
        self.status.setText(
            f"完成：{len(result.get('reports') or [])} 份报告，"
            f"{len(conflicts)} 处冲突。只读，未写盘。")

    def _fail(self, msg: str):
        if msg == "已取消":
            self.status.setText("已取消；没有写盘。")
            return
        self.status.setText("失败：" + msg)
        QMessageBox.warning(self, "多 Agent 扇出", msg)


class DiscussWorker(QThread):
    """运行时多轮讨论：串行调用注入的 runner，只回报文本与记录。"""

    step = pyqtSignal(int, str)
    reply = pyqtSignal(dict)        # 每只桌宠说完立即推一条，不等整场结束
    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, agents: list[dict], question: str, rounds: int = 2,
                 max_chars: int = 400, max_tokens: int | None = None,
                 host: bool = False, until_done: bool = False,
                 prior_rounds: list[dict] | None = None, context: str = "",
                 resume_round: int = 0, resume_index: int = 0,
                 carry_replies: list[dict] | None = None,
                 web_search: bool = False, search_query: str = "",
                 parent=None, *, expert: bool = False,
                 expert_review: bool = False, anonymous: bool = False):
        super().__init__(parent)
        self.expert_review = bool(expert_review)
        self.anonymous = bool(anonymous)
        self.expert = bool(expert) or self.expert_review
        self.agents = list(agents)[:MAX_AGENTS] if self.expert else list(agents)
        self.question = question
        self.rounds = rounds
        self.max_chars = max_chars
        # 调用方显式给的上限优先；没给时保底 MIN_DISCUSS_TOKENS
        self.max_tokens = (clamp_max_tokens(max_tokens)
                           if max_tokens else None)
        self.host = self.expert or bool(host)  # agents[0] 兼任主持人
        self.until_done = bool(until_done)   # 讨论到底，达成共识提前停
        # 继续讨论：已有轮次（并入结果）与上一轮观点（拼进提示词）
        self.prior_rounds = [r for r in (prior_rounds or [])
                             if isinstance(r, dict)]
        self.context = str(context or "").strip()
        # 接上文：从第 resume_round 轮的第 resume_index 只继续，carry 是该轮
        # 已经说过的话；resume_round=0 表示从头开始
        try:
            self.resume_round = max(0, int(resume_round or 0))
        except (TypeError, ValueError):
            self.resume_round = 0
        try:
            self.resume_index = max(0, int(resume_index or 0))
        except (TypeError, ValueError):
            self.resume_index = 0
        self.carry_replies = [r for r in (carry_replies or [])
                              if isinstance(r, dict)]
        # 本地联网检索：桌宠会里全桌共用；专家会只补给主持总结
        self.web_search = bool(web_search)
        self.search_query = str(search_query or "").strip()
        self._search_block = ""
        self._stop = False
        self._cancel = CancelToken()

    def cancel(self):
        """严格停止：关掉正在读的响应，阻塞中的请求立即退出。"""
        self._stop = True
        self._cancel.cancel()

    def _agent_cfg(self, agent: dict) -> dict:
        cfg = agent["cfg"]
        chat = dict(cfg.get("chat") or {})
        if self.max_tokens:
            chat["max_tokens"] = self.max_tokens
        else:
            try:
                mt = int(chat.get("max_tokens") or 0)
            except (TypeError, ValueError):
                mt = 0
            if mt < MIN_DISCUSS_TOKENS:
                chat["max_tokens"] = MIN_DISCUSS_TOKENS
        if not self.expert:
            return dict(cfg, chat=chat)
        # 只使用本席显式接口；不路由、不继承桌宠覆盖，也不走可能执行工具的 Agent 子进程。
        provider = str(cfg.get("provider") or "")
        profile = dict((cfg.get("profiles") or {}).get(provider) or {})
        if str(profile.get("surface") or "openai_chat") != "openai_chat":
            raise ValueError("专家会议仅支持 OpenAI Chat 兼容的文本接口")
        if (str(profile.get("auth") or "bearer") == "bearer"
                and not (chat.get("key_env") or chat.get("key_file"))):
            raise ValueError("专家席未指定密钥来源")
        chat.update(search=False, json_mode="off", profile_key_only=True)
        profile.update(json_mode="off")
        return {"chat": chat, "provider": provider, "profiles": {provider: profile}}

    def _expert_search_block(self) -> str:
        """专家会：用本机联网配置检索一次，只补给主持总结。

        不占用任何席位的对话凭据，也不把资料发给其他席位；检索失败
        返回空串，不影响会议继续。
        """
        if self._search_block or self._stop:
            return self._search_block
        try:
            from . import chat_contract as cc
            from . import web_search as ws
        except ImportError:
            import chat_contract as cc
            import web_search as ws
        try:
            base = cc.load_agent_config()
            if not ws.ready(base):
                return ""
            # 会议有时限，检索控制在少量查询内，避免拖过主持总结
            self._search_block = ws.research(
                base, self.search_query or self.question,
                max_queries=2, rounds=3, target=6)
        except Exception:              # noqa: BLE001 —— 检索失败不影响会议
            self._search_block = ""
        return self._search_block

    def _stream_expert(self, agent, prompt, sys_msg, stream_chat):
        cfg = self._agent_cfg(agent)
        if self._stop:
            raise RuntimeError("已取消")
        text = "".join(token for token in stream_chat(
            cfg, sys_msg, [{"role": "user", "content": prompt}],
            cancel=self._cancel) if token).strip()
        if self._stop:
            raise RuntimeError("已取消")
        return cfg, text

    def _summarize(self, result: dict, stream_chat, record_usage):
        """主持人总结；停止后不再调用，避免继续消耗 token。"""
        if self._stop or not self.agents:
            return
        rounds = result.get("rounds") or []
        if not rounds:
            return
        latest = rounds[-1]
        if not isinstance(latest, dict):
            return
        host = self.agents[0]
        # 确认窗口只有最后一轮：主持人只依据这一轮的切片给结论
        lines = [f"会议问题：{self.question}",
                 f"当前时间：{now_line()}",
                 f"第 {latest.get('round')} 轮："]
        for reply in latest.get("replies") or []:
            if not isinstance(reply, dict):
                continue
            text = str(reply.get("text") or "").strip()
            if text:
                lines.append(
                    f"- {reply.get('agent')}：{text[:self.max_chars]}")
        lines.append("你是本次会议的主持人。请用两三句话给出最终统一结论；"
                     "如果仍有分歧，明确点出分歧并给出你的裁决。不要复述过程。")
        prompt = "\n".join(lines)
        if self._search_block:
            prompt = f"{self._search_block}\n\n{prompt}"
        cfg = self._agent_cfg(host)
        try:
            text = "".join(
                token for token in stream_chat(
                    cfg, SYS_HOST,
                    [{"role": "user", "content": prompt}],
                    sku=host.get("sku") or "",
                    task=host.get("task") or "chat",
                    cancel=self._cancel) if token)
        except Exception as exc:        # noqa: BLE001 —— 总结失败只回错误
            result["host_error"] = "已取消" if self._stop else str(exc)
            return
        text = guard_reply(text.strip(), host.get("sku") or "", cfg).strip()
        if not text:
            result["host_error"] = "主持人总结为空"
            return
        result["host_summary"] = text
        result["host_name"] = host["name"]
        record_usage(cfg, "meeting_host", prompt, text)

    def _run_expert(self, discuss, stream_chat, record_usage):
        start_round = self.resume_round or (self.prior_rounds[-1]["round"] + 1
                                            if self.prior_rounds else 1)
        offset = min(self.resume_index, len(self.agents)) if self.resume_round else 0
        calls = 0

        def seat_runner(prompt, agent, round_no):
            nonlocal calls
            calls += 1
            self.step.emit(calls, agent["name"])
            reply = {"round": round_no, "agent": agent["name"],
                     "text": "", "error": True, "error_msg": ""}
            try:
                cfg, text = self._stream_expert(agent, prompt, SYS_EXPERT, stream_chat)
                if not text:
                    raise RuntimeError("专家发言为空")
            except Exception as exc:
                reply["error_msg"] = "已取消" if self._stop else str(exc)
                self.reply.emit(reply)
                raise
            text = text[:max(1, min(MAX_EXPERT_CHARS, self.max_chars))]
            reply.update(text=text, error=False)
            self.reply.emit(reply)
            record_usage(cfg, "meeting", prompt, text)
            return text

        def runner(prompt):
            round_offset, index = divmod(offset + calls, len(self.agents))
            return seat_runner(prompt, self.agents[index], start_round + round_offset)

        if self.expert_review:
            def summary_runner(prompt):
                block = self._expert_search_block() if self.web_search else ""
                if block:
                    prompt = f"{block}\n\n{prompt}"
                cfg, text = self._stream_expert(
                    self.agents[0], prompt, SYS_EXPERT_HOST, stream_chat)
                if text:
                    record_usage(cfg, "meeting_host", prompt, text)
                return text

            # 续会可跳过任意已完成席；由运行时直接传本次席位与轮次。
            return discuss(
                self.question, self.agents, None, rounds=self.rounds,
                max_chars=self.max_chars, should_stop=lambda: self._stop,
                start_round=start_round, start_offset=offset, carry=self.carry_replies,
                expert=True, prior_rounds=self.prior_rounds, expert_review=True,
                anonymous=self.anonymous, seat_runner=seat_runner, summary_runner=summary_runner)

        result = discuss(
            self.question, self.agents, runner, rounds=self.rounds,
            max_chars=self.max_chars, until_done=self.until_done,
            should_stop=lambda: self._stop, start_round=start_round, start_offset=offset,
            carry=self.carry_replies, expert=True, prior_rounds=self.prior_rounds)
        if (not self._stop and not result.get("stopped") and calls
                and any(r["text"] for r in result["transcript"])):
            host = self.agents[0]
            prompt = build_expert_summary_prompt(self.question, host, result["rounds"],
                                                 max_chars=self.max_chars)
            block = self._expert_search_block() if self.web_search else ""
            if block:
                prompt = f"{block}\n\n{prompt}"
            try:
                cfg, text = self._stream_expert(host, prompt, SYS_EXPERT_HOST, stream_chat)
                if not text:
                    raise RuntimeError("主持人总结为空")
            except Exception as exc:
                if not self._stop:
                    result["host_error"] = str(exc)
            else:
                result.update(host_summary=text, host_name=host["name"])
                record_usage(cfg, "meeting_host", prompt, text)
        if self._stop:
            result.update(reason="stopped", stopped=True)
        return result

    def run(self):
        try:
            try:
                from .chat_provider import stream_chat
                from .multi_agent_runtime import discuss
                from .usage_meter import record_usage
            except ImportError:
                from chat_provider import stream_chat
                from multi_agent_runtime import discuss
                from usage_meter import record_usage
            if self.expert_review:
                timed_out = False
                finished = False
                deadline_lock = threading.Lock()

                def expire():
                    nonlocal timed_out
                    with deadline_lock:
                        if finished or self._stop:
                            return
                        timed_out = self._stop = True
                    self._cancel.cancel()

                timer = threading.Timer(EXPERT_REVIEW_TIMEOUT_SECONDS, expire)
                timer.daemon = True
                timer.start()
                try:
                    result = self._run_expert(discuss, stream_chat, record_usage)
                finally:
                    with deadline_lock:
                        finished = True
                    timer.cancel()
                if timed_out:
                    result.update(timed_out=True, stopped=True, reason="stopped", converged=False)
                    result.setdefault("review", {})["ready_for_human_review"] = False
                    for key in ("host_summary", "host_name", "host_error"):
                        result.pop(key, None)
                self.done.emit(result)
                return
            if self.expert:
                self.done.emit(self._run_expert(discuss, stream_chat, record_usage))
                return
            try:
                from . import web_search as ws
            except ImportError:
                import web_search as ws
            # 主持人多词检索：拆 1~3 条并行搜、按 URL 去重，全桌共用同一份
            self._search_block = ""
            if self.web_search and self.agents:
                self._search_block = ws.research(
                    self.agents[0]["cfg"], self.search_query or self.question)
            state = {"index": 0}
            count = len(self.agents) or 1
            start_round = self.resume_round or 1
            offset = self.resume_index if self.resume_round else 0
            offset = min(offset, count)
            first_calls = max(0, count - offset)   # 首轮只跑 offset 之后的人

            def _position(call_no: int) -> int:
                if call_no < first_calls:
                    return offset + call_no
                return (call_no - first_calls) % count

            def _round_no(call_no: int) -> int:
                if call_no < first_calls:
                    return start_round
                return start_round + 1 + (call_no - first_calls) // count

            def runner(prompt):
                if self._stop:
                    raise RuntimeError("已取消")
                if self._search_block:
                    prompt = f"{self._search_block}\n\n{prompt}"
                call_no = state["index"]
                state["index"] += 1
                agent = self.agents[_position(call_no)]
                round_no = _round_no(call_no)
                self.step.emit(call_no + 1, agent["name"])
                cfg = self._agent_cfg(agent)
                sys_msg = SYS_DISCUSS
                block = persona_block(agent.get("sku") or "", cfg,
                                      mode="task",
                                      stem=str(agent.get("stem") or ""))
                if block:
                    sys_msg = f"{SYS_DISCUSS}\n\n{block}"
                try:
                    text = "".join(
                        token for token in stream_chat(
                            cfg, sys_msg,
                            [{"role": "user", "content": prompt}],
                            sku=agent.get("sku") or "",
                            stem=str(agent.get("stem") or ""),
                            task=agent.get("task") or "chat",
                            cancel=self._cancel) if token)
                except Exception as exc:     # noqa: BLE001 —— 及时报错给界面
                    self.reply.emit({
                        "round": round_no, "agent": agent["name"],
                        "text": "", "error": True,
                        "error_msg": "已取消" if self._stop else str(exc)})
                    raise
                text = guard_reply(text, agent.get("sku") or "", cfg,
                                   stem=str(agent.get("stem") or "")).strip()
                self.reply.emit({
                    "round": round_no, "agent": agent["name"],
                    "text": text, "error": False, "error_msg": ""})
                record_usage(
                    cfg, "meeting" if self.host else "multi_agent",
                    prompt, text)
                return {"text": text}

            question = self.question
            if self.prior_rounds and self.context and not self.carry_replies:
                question = (
                    f"{self.question}\n\n此前已有观点（请在此基础上继续讨论，"
                    f"不要重复）：\n{self.context[:2000]}")
            result = discuss(
                question, self.agents, runner, rounds=self.rounds,
                max_agents=len(self.agents), max_chars=self.max_chars,
                until_done=self.until_done,
                should_stop=lambda: self._stop,
                start_round=start_round, start_offset=offset,
                carry=self.carry_replies)
            if isinstance(result, dict) and self.prior_rounds:
                merged: list[dict] = []
                for rnd in self.prior_rounds:
                    if isinstance(rnd, dict):
                        merged.append(dict(rnd))
                new_rounds = [dict(rnd) for rnd in result.get("rounds") or []
                              if isinstance(rnd, dict)]
                if (new_rounds and merged
                        and int(new_rounds[0].get("round") or 0)
                        == int(merged[-1].get("round") or 0)):
                    # 同一轮续写：把这一轮已经说过的发言拼回切片
                    first = dict(new_rounds[0])
                    first["replies"] = (self.carry_replies
                                        + list(first.get("replies") or []))
                    merged[-1] = first
                    merged.extend(new_rounds[1:])
                else:
                    merged.extend(new_rounds)
                result["rounds"] = merged
            if isinstance(result, dict):
                self._summarize(result, stream_chat, record_usage)
                if self._stop:
                    result["stopped"] = True
        except Exception as exc:                 # 网络 / 配置错误都回窗口
            self.failed.emit("已取消" if self._stop else str(exc))
            return
        self.done.emit(result if isinstance(result, dict) else {})


class MultiAgentDiscussDialog(QDialog):
    """运行时多 Agent 互讨论：多轮串行，只读文本，不写盘。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("多 Agent 讨论")
        self.resize(780, 760)
        self.setMinimumSize(600, 560)
        self._worker = None
        self._cancelled = False

        try:
            from .chat_contract import load_agent_config
        except ImportError:
            from chat_contract import load_agent_config
        cfg = load_agent_config()
        conf = cfg.get("multi_agent") if isinstance(cfg, dict) else None
        conf = conf if isinstance(conf, dict) else {}
        try:
            default_rounds = max(1, min(3, int(conf.get("max_rounds") or 2)))
        except (TypeError, ValueError):
            default_rounds = 2
        try:
            self.max_chars = max(50, min(400, int(conf.get("max_chars")
                                               or 400)))
        except (TypeError, ValueError):
            self.max_chars = 400

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        head = QLabel("多 Agent 讨论")
        head.setStyleSheet("font-size:18px;font-weight:800;")
        lay.addWidget(head)
        sub = QLabel("同一问题多轮互看互评：每轮每个 Agent 都能看到上一轮"
                     "其他人的回答。只读讨论记录，不自动裁决、不写盘。")
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#7b8798;")
        lay.addWidget(sub)

        lay.addWidget(QLabel("选择 Agent（最多 3 个）"))
        self.list_agents = QListWidget()
        self.list_agents.setMaximumHeight(120)
        lay.addWidget(self.list_agents)
        self._fill_agents()

        row = QHBoxLayout()
        row.addWidget(QLabel("讨论轮数"))
        self.sp_rounds = QSpinBox()
        self.sp_rounds.setRange(1, 3)
        self.sp_rounds.setValue(default_rounds)
        self.sp_rounds.setToolTip("每多一轮，调用次数按 Agent 数成倍增加")
        row.addWidget(self.sp_rounds)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(QLabel("问题 / 方案"))
        self.ed_question = QPlainTextEdit()
        self.ed_question.setPlaceholderText(
            "例如：这个功能是否应该默认开启？有哪些风险？")
        self.ed_question.setMinimumHeight(90)
        self.ed_question.setMaximumHeight(110)
        lay.addWidget(self.ed_question)

        lay.addWidget(QLabel("讨论记录（结论在首屏）"))
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setPlaceholderText("还没有结果。")
        self.out.setMinimumHeight(220)
        lay.addWidget(self.out, 1)

        self.status = QLabel("")
        self.status.setStyleSheet("color:#7b8798;")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        self.btn_go = QPushButton("开始讨论")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._start)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_go)
        lay.addLayout(btns)

    def _fill_agents(self):
        """列出可选角色 / 已保存配置，默认勾前两个。"""
        self.list_agents.clear()
        for i, agent in enumerate(build_agents(6)):
            item = QListWidgetItem(agent["name"])
            item.setData(Qt.ItemDataRole.UserRole, agent)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i < 2
                               else Qt.CheckState.Unchecked)
            self.list_agents.addItem(item)

    def _selected_agents(self) -> list[dict]:
        out = []
        for i in range(self.list_agents.count()):
            item = self.list_agents.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return [a for a in out if isinstance(a, dict)][:3]

    def _cancel(self):
        self._cancelled = True
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status.setText("已请求取消；当前 Agent 返回后停止。")

    def _start(self):
        if self._worker is not None and self._worker.isRunning():
            return
        question = self.ed_question.toPlainText().strip()
        if not question:
            self.status.setText("先写一个问题。")
            return
        agents = self._selected_agents()
        if not agents:
            QMessageBox.information(
                self, "多 Agent 讨论",
                "先勾选至少一个 Agent：角色来自开会评审，"
                "或已保存的模型配置。")
            return
        rounds = self.sp_rounds.value()
        self._cancelled = False
        self.btn_go.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.out.setPlainText("")
        self.status.setText(
            f"正在讨论：{len(agents)} 个 Agent × {rounds} 轮…")
        self._worker = DiscussWorker(
            agents, question, rounds, self.max_chars, parent=self)
        self._worker.step.connect(
            lambda count, name: self.status.setText(
                f"第 {count} 次调用：{name}…"))
        self._worker.done.connect(self._show)
        self._worker.failed.connect(self._fail)
        self._worker.finished.connect(self._finished)
        self._worker.start()

    def _finished(self):
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.btn_go.setEnabled(True)
        self.btn_cancel.setEnabled(False)

    def _show(self, result: dict):
        cancelled = self._cancelled
        conclusion = []
        consensus = str(result.get("consensus") or "").strip()
        if consensus:
            conclusion.append(f"【末轮共识】\n{consensus}")
        for item in result.get("conflicts") or []:
            if not isinstance(item, dict):
                continue
            variants = " / ".join(str(v) for v in item.get("variants") or [])
            conclusion.append(f"【分歧】\n{variants}")
        if result.get("ok") is not True:
            conclusion.append(f"【未讨论】{result.get('reason') or 'unknown'}")

        blocks = list(conclusion)
        if blocks:
            blocks.append("—— 讨论记录 ——")
        for rnd in result.get("rounds") or []:
            if not isinstance(rnd, dict):
                continue
            blocks.append(f"—— 第 {rnd.get('round')} 轮 ——")
            for reply in rnd.get("replies") or []:
                if not isinstance(reply, dict):
                    continue
                text = reply.get("text") or "（空 / 失败）"
                blocks.append(f"【{reply.get('agent')}】\n{text}")
        self.out.setPlainText("\n\n".join(blocks) or "（没有结果）")
        if cancelled:
            self.status.setText("已取消；只显示已返回的内容，未写盘。")
        else:
            self.status.setText(
                f"完成：{len(result.get('rounds') or [])} 轮，"
                f"{result.get('errors', 0)} 条空/失败。只读，未写盘。")

    def _fail(self, msg: str):
        self.status.setText("失败：" + msg)
        QMessageBox.warning(self, "多 Agent 讨论", msg)

    def reject(self):
        if self._worker is not None and self._worker.isRunning():
            self._cancel()
            self.status.setText("正在等当前 Agent 返回，结束后再关闭。")
            return
        super().reject()

    def closeEvent(self, event):
        if self._worker is not None and self._worker.isRunning():
            self._cancel()
            self.status.setText("正在等当前 Agent 返回，结束后再关闭。")
            event.ignore()
            return
        super().closeEvent(event)
