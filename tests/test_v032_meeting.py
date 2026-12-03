"""v0.3.2：配置期多角色评审（开会）纯逻辑与接线守卫。

全部 Qt-free；ask / stream / clock 均注入，不连真实 API。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import meeting as mt                                       # noqa: E402
import meeting_history_store as mh                         # noqa: E402


def _cfg(**over):
    raw = {
        "enabled": True,
        "max_rounds": 2,
        "timeout_ms": 5000,
        "roles": [{"name": "视觉", "sku": "a"},
                  {"name": "动作", "sku": "b"}],
        "devil": {"name": "反方"},
    }
    raw.update(over)
    return mt.normalize_config(raw)


def _agree(role, prompt):
    return {"verdict": "agree", "reason": "ok",
            "trace": {"ttft_ms": 100, "first5s": 10, "total": 10}}


def test_v032_role_config_carries_key_file_and_max_tokens():
    base = {"chat": {"base_url": "https://base.invalid/v1", "model": "m",
                     "max_tokens": 120}}
    role = {"name": "视觉", "chat": {
        "key_env": "ROLE_KEY", "key_file": "/tmp/role.key",
        "max_tokens": 2000, "timeout_ms": 60000}}
    got = mt.role_config(base, role)["chat"]
    assert got["key_file"] == "/tmp/role.key"
    assert got["max_tokens"] == 2000
    assert got["timeout_ms"] == 60000
    assert got["enabled"] is True


def test_v032_role_config_carries_search_toggle():
    base = {"chat": {"base_url": "https://base.invalid/v1", "model": "m"}}
    role = {"name": "搜索位", "chat": {"search": {"field": "web_search_options",
                                                 "value": {}}}}
    got = mt.role_config(base, role)["chat"]
    assert got["search"] == {"field": "web_search_options", "value": {}}
    # 没写的角色不继承出搜索字段
    assert "search" not in mt.role_config(base, {"name": "普通"})["chat"]


def test_v032_verdict_json_tolerates_fence_and_prose():
    assert mt._loads('```json\n{"verdict":"agree","reason":"ok"}\n```')
    assert mt._loads('说明：{"verdict":"agree","reason":"ok"} 完毕')["verdict"] == "agree"
    assert mt._loads("不是 JSON") is None


def test_v032_meeting_room_ui_wiring():
    room = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    assert "class OfficeScene" in room
    assert "class MeetingRoomDialog" in room
    assert 'chat["json_mode"] = "off"' in room
    # 开会改为「添加桌宠」：1~4 只，只列已单独接入 API 的桌宠
    assert "MAX_PETS = 4" in room
    assert "＋ 添加桌宠" in room
    assert "未接入 API" in room
    assert '"api": pet["api_name"]' in room        # 名牌第二行 = 接口名
    assert '"persona": pet["persona"]' in room     # 每只保持自己的人设
    assert "error_msg" in room                     # 失败时显示真实原因
    # 开会可调 token 上限：常用档位 + 自定义
    assert "Token 上限" in room
    assert "TokenLimitPicker" in room
    assert "token_picker" in room
    assert "max_tokens=tokens" in room
    worker = (ROOT / "desktop_pet" / "multi_agent_ui.py").read_text(
        encoding="utf-8")
    assert "MIN_DISCUSS_TOKENS" in worker          # 讨论不受全局 120 截断
    assert "self.max_tokens" in worker             # 显式上限优先于保底
    app = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "办公桌开会…" in app
    assert "_open_meeting_room" in app
    # 桌宠空间 AI 菜单里也能单独限制 token
    assert "限制 Token…" in app
    assert "write_pet_max_tokens" in app
    assert "TokenLimitDialog" in app
    provider = (ROOT / "desktop_pet" / "chat_provider.py").read_text(
        encoding="utf-8")
    assert 'override.get("max_tokens")' in provider


def test_v032_host_until_done_and_strict_stopwiring():
    room = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    # 主持人：坐正中、下拉可换、总结在最后
    assert "cb_host" in room
    assert "_host_key" in room
    assert "def _ordered" in room
    assert "host=True" in room
    # 轮数可选「讨论到底」
    assert "讨论到底" in room
    assert "until_done=until" in room
    # 严格停止：按钮取消 + 关窗切断并兜底终止线程
    assert "worker.cancel()" in room
    assert "worker.wait(2000)" in room
    assert "worker.terminate()" in room
    assert "def reject" in room              # Esc 关窗同样严格停止
    assert "def _halt_worker" in room
    assert "_on_host_changed" in room
    # 停止后不再总结、不再发请求
    assert "已停止" in room

    worker = (ROOT / "desktop_pet" / "multi_agent_ui.py").read_text(
        encoding="utf-8")
    assert "SYS_HOST" in worker
    assert "SYS_DISCUSS" in worker          # 讨论用「先核对再表态」的系统提示
    assert "不要为了不同而制造分歧" in worker
    assert '"meeting_host"' in worker           # 总结 token 记在主持人
    assert "当前时间" in worker                 # 总结也带上当前时间
    assert "now_line" in worker
    assert "until_done=self.until_done" in worker
    assert "self._cancel.cancel()" in worker    # 严格停止令牌
    assert "should_stop=lambda: self._stop" in worker


def _fake_result(**over):
    result = {
        "ok": True,
        "rounds": [
            {"round": 1, "replies": [
                {"agent": "主持人", "text": "我建议先做小范围验证"},
                {"agent": "成员", "text": "同意，但要先补监控"}]},
            {"round": 2, "replies": [
                {"agent": "主持人", "text": "结论：先验证并补监控"},
                {"agent": "成员", "text": "同意这个结论"}]},
        ],
        "host_summary": "最终结论：先小范围验证，同时补监控。",
        "host_name": "主持人",
        "converged": True,
        "stopped": False,
        "errors": 0,
    }
    result.update(over)
    return result


def test_v032_meeting_history_save_load_delete(tmp_path):
    participants = [{"name": "主持人", "sku": "a", "stem": "p1"},
                    {"name": "成员", "sku": "b", "stem": "p2"}]
    session = mh.build_session(_fake_result(), question="要不要上线？",
                               participants=participants, mode="rounds",
                               rounds=2, now=1_700_000_000)
    assert session["status"] == "done" and session["converged"] is True
    assert len(session["rounds_data"]) == 2
    saved = mh.save_session(session, root=tmp_path)
    assert saved and saved["id"]           # 保存时补上唯一 id

    rows = mh.load_sessions(tmp_path)
    assert len(rows) == 1
    assert rows[0]["question"] == "要不要上线？"
    assert rows[0]["host"] == "主持人"
    assert [p["sku"] for p in rows[0]["participants"]] == ["a", "b"]
    assert rows[0]["rounds_data"][1]["replies"][1]["text"] == "同意这个结论"

    # 文件权限 0600，避免会议内容被同机其他用户读
    mode = (tmp_path / "meeting_history.json").stat().st_mode & 0o777
    assert mode == 0o600

    assert mh.delete_session(saved["id"], root=tmp_path) is True
    assert mh.load_sessions(tmp_path) == []
    assert not (tmp_path / "meeting_history.json").exists()
    assert mh.delete_session(saved["id"], root=tmp_path) is False


def test_v032_meeting_history_continue_updates_same_record(tmp_path):
    session = mh.build_session(_fake_result(), question="继续试试",
                               participants=[{"name": "主持人", "sku": "a"}],
                               now=1_700_000_000)
    saved = mh.save_session(session, root=tmp_path)
    again = dict(saved)
    again["question"] = "继续试试（已继续）"
    mh.save_session(again, root=tmp_path)          # 同 id → 覆盖，不新增
    rows = mh.load_sessions(tmp_path)
    assert len(rows) == 1
    assert rows[0]["id"] == saved["id"]
    assert rows[0]["question"].endswith("（已继续）")


def test_v032_meeting_history_caps_and_sanitizes(tmp_path):
    long_text = "很长的发言" * 400
    session = mh.build_session(_fake_result(rounds=[{"round": 1, "replies": [
        {"agent": "主持人", "text": long_text}]}]), question="q" * 900,
        participants=[{"name": "x", "sku": "s"}] * 6, now=1_700_000_000)
    saved = mh.save_session(session, root=tmp_path)
    assert len(saved["question"]) == mh.MAX_QUESTION
    assert len(saved["participants"]) == 4
    assert len(saved["rounds_data"][0]["replies"][0]["text"]) == mh.MAX_TEXT

    for i in range(mh.MAX_SESSIONS + 5):
        mh.save_session(mh.build_session(
            _fake_result(), question=f"问题{i}",
            participants=[], now=1_700_000_000 + i), root=tmp_path)
    assert len(mh.load_sessions(tmp_path)) == mh.MAX_SESSIONS


def test_v032_meeting_history_bad_file_is_empty(tmp_path):
    (tmp_path / "meeting_history.json").write_text("{not json",
                                                   encoding="utf-8")
    assert mh.load_sessions(tmp_path) == []
    assert mh.save_session({"question": "恢复"}, root=tmp_path) is not None
    assert mh.clear_sessions(tmp_path) is True
    assert mh.load_sessions(tmp_path) == []


def test_v032_meeting_history_and_continue_wiring():
    room = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    assert "MeetingHistoryDialog" in room
    assert "load_sessions" in room and "save_session" in room
    assert "delete_session" in room
    assert "历史记录…" in room and "删除对话" in room
    assert "def _continue" in room and "prior_rounds=prior" in room
    assert "def _load_session" in room and "def _delete_conversation" in room

    # 每只桌宠说完就增量显示，不等整场结束
    assert "def _on_reply" in room
    assert "self._worker.reply.connect(self._on_reply)" in room
    assert "render_rounds=False" in room

    worker = (ROOT / "desktop_pet" / "multi_agent_ui.py").read_text(
        encoding="utf-8")
    assert "prior_rounds" in worker
    # 继续讨论：从暂停那位接上文，续写同一轮并把它已说过的发言拼回切片
    assert "resume_round" in worker and "resume_index" in worker
    assert "self.carry_replies" in worker
    assert "def _resume_point" in room
    assert "resume_round=resume_round" in room
    assert "carry_replies=carry" in room
    assert "reply = pyqtSignal(dict)" in worker
    assert 'self.reply.emit({' in worker
    # 主持人总结只看最后一轮切片，不回看历史
    assert "rounds[-3:]" not in worker
    assert "latest = rounds[-1]" in worker


def test_v032_missing_config_is_disabled(tmp_path):
    cfg = mt.load_meeting_config(tmp_path / "missing.json")
    assert cfg["enabled"] is False
    assert mt.meeting_ready(cfg) is False
    calls = []
    got = mt.discuss({}, "plan", cfg=cfg,
                     ask=lambda role, prompt: calls.append(role) or _agree(role, prompt))
    assert got["status"] == "disabled"
    assert got["opinions"] == []
    assert calls == []


def test_v032_normalize_bounds_rounds_timeout_roles():
    raw = {"enabled": True, "max_rounds": 99, "timeout_ms": 1,
           "roles": [{"name": f"r{i}"} for i in range(9)]}
    cfg = mt.normalize_config(raw)
    assert cfg["max_rounds"] == mt.MAX_ROUNDS
    assert cfg["timeout_ms"] == 1000
    assert len(cfg["roles"]) == mt.MAX_ROLES
    assert cfg["devil"]["name"] == "反方"
    assert mt.normalize_config({"max_rounds": 0})["max_rounds"] == 1


def test_v032_all_agree_only_marks_ready_for_human_review():
    seen = []

    def ask(role, prompt):
        seen.append((role["name"], prompt))
        return _agree(role, prompt)

    got = mt.discuss({}, "方案 A", cfg=_cfg(), ask=ask)
    assert got["status"] == "ready_for_human_review"
    assert got["reason"] == "all_agree"
    assert [o["role"] for o in got["opinions"]] == ["视觉", "动作", "反方"]
    assert all(o["verdict"] == "agree" for o in got["opinions"])
    # 后面的角色能看到前面意见，但中间列表只在内存
    assert "前面意见" in seen[1][1] and "视觉" in seen[1][1]
    assert set(got) == {"status", "reason", "opinions", "trace", "roles"}


def test_v032_any_reject_becomes_conflict():
    def ask(role, prompt):
        if role["name"] == "动作":
            return {"verdict": "reject", "reason": "会绕人工确认"}
        return _agree(role, prompt)

    got = mt.discuss({}, "方案 B", cfg=_cfg(), ask=ask)
    assert got["status"] == "conflict"
    assert got["reason"] == "rejected"
    assert got["opinions"][-1]["verdict"] == "reject"
    assert "人工确认" in got["opinions"][-1]["reason"]


def test_v032_devil_is_always_asked():
    names = []

    def ask(role, prompt):
        names.append(role["name"])
        return _agree(role, prompt)

    mt.discuss({}, "方案 C", cfg=_cfg(), ask=ask)
    assert names[-1] == "反方"


def test_v032_timeout_hard_stops_before_next_request():
    tick = [0.0]

    def clock():
        tick[0] += 10.0
        return tick[0]

    calls = []
    got = mt.discuss({}, "方案 D", cfg=_cfg(timeout_ms=1000),
                     ask=lambda role, prompt: calls.append(role) or _agree(role, prompt),
                     clock=clock)
    assert got["status"] == "conflict"
    assert got["reason"] == "timeout"
    assert calls == []


def test_v032_missing_key_fails_before_stream(monkeypatch):
    monkeypatch.delenv("V032_NO_KEY", raising=False)
    base = {"chat": {"enabled": False, "key_env": "V032_NO_KEY"},
            "provider": "p", "profiles": {"p": {"auth": "bearer"}}}
    role = {"name": "视觉", "sku": "a", "profile": "p",
            "chat": {"base_url": "https://meeting.invalid/v1",
                     "model": "m", "key_env": "V032_NO_KEY"}}
    calls = []

    def stream(*a, **k):
        calls.append(1)
        yield "{}"

    ask = mt.make_ask(base, stream=stream)
    with pytest.raises(mt.MeetingError):
        ask(role, "prompt")
    assert calls == []


def test_v032_per_role_provider_and_token_trace(monkeypatch):
    monkeypatch.setenv("V032_KEY", "dummy")
    base = {"chat": {"enabled": False, "base_url": "https://base.invalid/v1",
                     "model": "base-model", "key_env": "V032_KEY"},
            "provider": "p", "profiles": {"p": {"auth": "bearer"}}}
    role = {"name": "视觉", "sku": "sku-a", "profile": "p",
            "chat": {"base_url": "https://role.invalid/v1",
                     "model": "role-model", "key_env": "V032_KEY"}}
    seen = {}

    def stream(cfg, sys_msg, messages, *, sku="", task="chat"):
        seen["model"] = cfg["chat"]["model"]
        seen["enabled"] = cfg["chat"]["enabled"]
        seen["sku"] = sku
        yield '{"verdict":"agree",'
        yield '"reason":"ok"}'

    got = mt.make_ask(base, stream=stream)(role, "prompt")
    assert got["verdict"] == "agree"
    assert got["trace"]["total"] > 0
    assert got["trace"]["first5s"] == got["trace"]["total"]
    assert seen == {"model": "role-model", "enabled": True, "sku": "sku-a"}
    # 只改本次副本，不翻转全局关闭状态
    assert base["chat"]["enabled"] is False


def test_v032_extra_fields_do_not_leak_into_opinions():
    def ask(role, prompt):
        return {"verdict": "agree", "reason": "ok", "tool": "exec",
                "url": "https://secret.invalid", "key": "sk-xxx"}

    got = mt.discuss({}, "方案 E", cfg=_cfg(), ask=ask)
    assert got["status"] == "ready_for_human_review"
    for op in got["opinions"]:
        assert set(op) == {"role", "round", "verdict", "reason"}
    text = json.dumps(got, ensure_ascii=False)
    assert "secret.invalid" not in text and "sk-xxx" not in text


def test_v032_meeting_never_writes_or_commits():
    src = (ROOT / "desktop_pet" / "meeting.py").read_text(encoding="utf-8")
    assert "commit_changes" not in src
    assert "save_draft" not in src
    assert "manifest_io" not in src


def test_v032_ui_and_overlay_are_wired():
    ui = (ROOT / "desktop_pet" / "ui_app.py").read_text(encoding="utf-8")
    assert "多角色开会评审" in ui
    assert "MeetingWorker" in ui
    assert "ready_for_human_review" in ui
    assert "_save_annotate_draft(report, dlg)" in ui

    pet = (ROOT / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    assert "def show_token_stats" in pet
    assert "（估算）" in pet
    assert "TTFT" in pet

    worker = (ROOT / "desktop_pet" / "meeting_worker.py").read_text(
        encoding="utf-8")
    assert "QThread" in worker and "discuss" in worker


def test_v032_example_is_default_off_without_ids_or_hosts():
    raw = (ROOT / "desktop_pet" / "meeting.json.example").read_text(
        encoding="utf-8")
    data = json.loads(raw)
    assert data["enabled"] is False
    assert "http://" not in raw and "https://" not in raw
    assert "sk-" not in raw
    for role in data["roles"] + [data["devil"]]:
        assert role["chat"]["base_url"] == ""
        assert role["chat"]["model"] == ""


def _expert_agents():
    from multi_agent_runtime import EXPERT_ROLES

    return [{"name": f"{i}号席 · {EXPERT_ROLES[role][0]}", "expert_role": role,
             "persona": "不应注入的人设", "sku": "pet", "cfg": {
                 "provider": "p",
                 "profiles": {"p": {"stream": "none", "json_mode": "object"}},
                 "chat": {"enabled": True, "base_url": f"https://seat{i}.invalid/v1",
                          "model": f"model{i}", "key_env": f"TEST_EXPERT_SEAT_{i}",
                          "search": True, "max_tokens": 100},
                 "skus": {"pet": {"chat": {"search": True, "model": "pet"}}},
                 "routing": {"enabled": True}}}
            for i, role in enumerate(("product", "architect"), 1)]


def test_expert_resume_separates_previous_and_current_round():
    from multi_agent_runtime import discuss

    agents = _expert_agents()
    a, b = [agent["name"] for agent in agents]
    prior = [{"round": 1, "replies": [{"agent": a, "text": "甲独立判断"},
                                       {"agent": b, "text": "乙独立判断"}]},
             {"round": 2, "replies": [{"agent": a, "text": "甲本轮新判断"},
                                       {"agent": b, "text": "", "error": True}]}]
    prompts = []
    texts = iter(("乙续写新判断", "甲第三轮", "乙第三轮"))
    result = discuss("议题", agents, lambda p: prompts.append(p) or next(texts),
                     expert=True, start_round=2, start_offset=1, rounds=2,
                     prior_rounds=prior, carry=prior[-1]["replies"][:1])
    assert "甲独立判断" in prompts[0]
    assert "甲本轮新判断" not in prompts[0] and "乙独立判断" not in prompts[0]
    assert "乙续写新判断" in prompts[1] and "甲本轮新判断" in prompts[2]
    assert all("独立判断" not in prompt for prompt in prompts[1:])
    assert [rnd["round"] for rnd in result["rounds"]] == [1, 2, 3]
    assert len(result["transcript"]) == 6 and result["errors"] == 0


def test_expert_worker_host_context_and_provider_isolation(monkeypatch):
    pytest.importorskip("PyQt6.QtCore")
    import chat_provider as cp
    import multi_agent_ui as ui
    import web_search

    def forbidden(*args, **kwargs):
        pytest.fail("专家模式不应调用桌宠人设、过滤或联网检索")

    monkeypatch.setattr(ui, "persona_block", forbidden)
    monkeypatch.setattr(ui, "guard_reply", forbidden)
    # 本机未配置联网搜索时，专家会不应发起检索（主持席检索另见专门用例）
    monkeypatch.setattr(web_search, "ready", lambda cfg: False)
    monkeypatch.setattr(web_search, "research", forbidden)
    monkeypatch.setenv("TEST_EXPERT_SEAT_1", "fake-seat-one")
    monkeypatch.setenv("TEST_EXPERT_SEAT_2", "fake-seat-two")
    payloads = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def read(self):
            return json.dumps({"choices": [{"message": {
                "content": f"测试发言<{len(payloads)}>"}}]}).encode()

    def open_fake(req, *, timeout):
        payloads.append((req.full_url, req.get_header("Authorization"), json.loads(req.data)))
        return Response()

    monkeypatch.setattr(cp.urllib.request, "urlopen", open_fake)
    agents = _expert_agents()
    original = json.dumps(agents)
    worker = ui.DiscussWorker(agents, "议题" + "甲" * 5000 + "未送入总结的附件末尾",
                              rounds=3, expert=True, web_search=True, max_tokens=300)
    steps, replies, results, failures = [], [], [], []
    worker.step.connect(lambda *args: steps.append(args))
    worker.reply.connect(replies.append)
    worker.done.connect(results.append)
    worker.failed.connect(failures.append)
    worker.run()
    assert not failures and len(steps) == len(replies) == 6
    assert len(payloads) == 7 and json.dumps(agents) == original
    for i, (url, key, body) in enumerate(payloads):
        seat = i % 2 + 1
        assert url == f"https://seat{seat}.invalid/v1/chat/completions"
        assert key == ("Bearer fake-seat-one" if seat == 1 else "Bearer fake-seat-two")
        assert body["model"] == f"model{seat}" and body["max_tokens"] == 300
        assert set(body) == {"model", "max_tokens", "messages", "stream"}
        assert "不应注入的人设" not in str(body["messages"])
    prompts = [body["messages"][-1]["content"] for _, _, body in payloads]
    assert all("测试发言<" not in prompt for prompt in prompts[:2])
    assert "测试发言<2>" in prompts[2] and "测试发言<1>" not in prompts[2]
    assert "测试发言<1>" in prompts[3] and "测试发言<3>" not in prompts[3]
    summary = prompts[-1]
    assert "测试发言<1>" not in summary and "未送入总结的附件末尾" not in summary
    assert all(f"测试发言<{i}>" in summary for i in range(3, 7))
    assert all(s in summary for s in ("推荐方案", "未解决分歧", "待验证事项", "下一步"))
    assert results[0]["host_name"] == agents[0]["name"]
    assert results[0]["host_summary"] == "测试发言<7>"


@pytest.mark.parametrize("cancel_on_step", [False, True])
def test_expert_worker_stops_without_another_request(monkeypatch, cancel_on_step):
    pytest.importorskip("PyQt6.QtCore")
    import chat_provider as cp
    import multi_agent_ui as ui

    calls = []
    worker = ui.DiscussWorker(_expert_agents(), "议题", expert=True)

    def stream(*args, **kwargs):
        calls.append(1)
        worker.cancel()
        yield "被打断的内容"

    monkeypatch.setattr(cp, "stream_chat", stream)
    if cancel_on_step:
        worker.step.connect(lambda *_: worker.cancel())
    results = []
    worker.done.connect(results.append)
    worker.run()
    assert len(calls) == (0 if cancel_on_step else 1)
    assert results[0]["stopped"] and "host_summary" not in results[0]
    assert results[0]["rounds"][0]["replies"][0]["error"]


def test_expert_worker_single_seat_failure_does_not_block_others(monkeypatch):
    pytest.importorskip("PyQt6.QtCore")
    import chat_provider as cp
    import multi_agent_ui as ui

    worker = ui.DiscussWorker(_expert_agents(), "议题", expert=True)
    replies, results, calls = [], [], []

    def stream(cfg, system, prompts, *, cancel):
        calls.append(cfg["chat"]["model"])
        if len(calls) == 1:
            raise RuntimeError("模拟单席失败")
        yield "其余请求成功"

    monkeypatch.setattr(cp, "stream_chat", stream)
    worker.reply.connect(replies.append)
    worker.done.connect(results.append)
    worker.run()
    assert calls == ["model1", "model2", "model1", "model2", "model1"]
    assert replies[0]["error_msg"] == "模拟单席失败"
    assert results[0]["errors"] == 1
    assert results[0]["host_summary"] == "其余请求成功"


def test_expert_worker_keeps_1200_chars_but_host_context_is_sliced(monkeypatch):
    pytest.importorskip("PyQt6.QtCore")
    import chat_provider as cp
    import multi_agent_ui as ui
    from multi_agent_runtime import discuss

    agents = _expert_agents()
    text = "甲" * 400 + "长发言的后半段" + "乙" * 1000
    worker = ui.DiscussWorker(agents, "议题", max_chars=1200, expert=True)
    replies, results, prompts = [], [], []

    def stream(cfg, system, messages, *, cancel):
        prompts.append(messages[0]["content"])
        yield text

    monkeypatch.setattr(cp, "stream_chat", stream)
    worker.reply.connect(replies.append)
    worker.done.connect(results.append)
    worker.run()
    assert len(prompts) == 5
    assert all(reply["text"] == text[:1200] for reply in replies)
    assert all(reply["text"] == text[:1200] for reply in results[0]["transcript"])
    assert text[:1200] in prompts[2] and text not in prompts[2]
    assert prompts[-1].count("甲" * 400) == 4 and "长发言的后半段" not in prompts[-1]
    ordinary = discuss("议题", agents, lambda _: text, max_chars=1200)
    assert all(reply["text"] == text[:400] for reply in ordinary["transcript"])


def _j(stance, conclusion, reason, challenge="", confidence=None):
    obj = {"stance": stance, "conclusion": conclusion, "reason": reason}
    if challenge:
        obj["challenge"] = challenge
    if confidence is not None:
        obj["confidence"] = confidence
    return json.dumps(obj, ensure_ascii=False)


def _review_run(scripts, **kw):
    """scripts: {席位索引: [每轮回复...]}；返回 (result, 调用记录)。"""
    from multi_agent_runtime import discuss

    agents = _expert_agents()
    calls = []
    counters = {0: 0, 1: 0}

    def seat_runner(prompt, agent, round_no):
        idx = agents.index(agent)
        calls.append((idx, round_no, prompt))
        value = scripts[idx][counters[idx]]
        counters[idx] += 1
        if isinstance(value, Exception):
            raise value
        return value

    result = discuss("先做试点吗？", agents, lambda p: "总结建议：先试点",
                     expert=True, expert_review=True, rounds=kw.pop("rounds", 2),
                     seat_runner=seat_runner, summary_runner=lambda p: "总结建议：先试点",
                     **kw)
    return result, calls


def test_expert_review_round_one_converged_is_not_ready():
    ans = "先做小范围试点再推广"
    r1 = _j("support", ans, "试点成本低且可回退")
    result, calls = _review_run({0: [r1, r1], 1: [r1, r1]})
    review = result["review"]
    assert review["first_round_converged"] is True
    assert review["ready_for_human_review"] is False and review["challenged"] is False
    # 首轮收敛不能直接结束：反方必须在第二轮质询
    assert max(rnd for _, rnd, _ in calls) >= 2


def test_expert_review_devil_challenge_and_ready():
    ans = "先做小范围试点再推广"
    support = _j("support", ans, "试点成本低且可回退")
    devil = _j("support", ans, "试点周期短可快速验证",
               challenge="若试点用户样本过少，结论可能失真，需要至少 30 个样本验证")
    result, _ = _review_run({0: [support, support], 1: [support, devil]})
    review = result["review"]
    assert review["challenged"] is True and review["devil"].startswith("2号席")
    assert review["ready_for_human_review"] is True
    assert result["converged"] is True


def test_expert_review_devil_without_challenge_not_ready():
    ans = "先做小范围试点再推广"
    support = _j("support", ans, "试点成本低且可回退")
    result, _ = _review_run({0: [support, support], 1: [support, support]})
    review = result["review"]
    assert review["challenged"] is False
    assert review["ready_for_human_review"] is False
    assert result["converged"] is False


def test_expert_review_dissent_recorded_and_unparsable_not_support():
    ans = "先做小范围试点再推广"
    good = _j("support", ans, "试点成本低且可回退")
    oppose = _j("oppose", "暂缓上线，先补风险评估", "合规风险尚未评估", confidence=0.8)
    result, _ = _review_run({0: [good], 1: [oppose]}, rounds=1)
    review = result["review"]
    assert review["ready_for_human_review"] is False
    assert any(d["stance"] == "oppose" for d in review["dissents"])
    assert review["agrees"] == 1
    # 非结构化文本：失败席，不假定支持
    result2, _ = _review_run({0: [good], 1: ["我同意"]}, rounds=1)
    assert result2["review"]["agrees"] == 0
    assert result2["review"]["ready_for_human_review"] is False
    assert result2["errors"] == 1


def test_expert_review_seat_failure_stops_without_summary():
    ans = "先做小范围试点再推广"
    good = _j("support", ans, "试点成本低且可回退")
    result, calls = _review_run({0: [good], 1: [RuntimeError("超时")]})
    assert result["review"]["ready_for_human_review"] is False
    assert result["reason"] == "partial_failure"
    assert "host_summary" not in result
    assert max(rnd for _, rnd, _ in calls) == 1


def test_expert_review_anonymous_hides_seat_names_in_cross_round():
    ans = "先做小范围试点再推广"
    support = _j("support", ans, "试点成本低且可回退")
    devil = _j("support", ans, "试点周期短可快速验证", challenge="样本过少会失真，需 30 个样本验证")
    _, calls = _review_run({0: [support, support], 1: [support, devil]}, anonymous=True)
    names = [a["name"] for a in _expert_agents()]
    round2 = [prompt for _, rnd, prompt in calls if rnd == 2]
    assert round2
    for prompt in round2:
        assert "答案 " in prompt
        # 其他席的署名不得出现在交叉质询材料里（自己的身份提示除外）
        assert not any(f"{name}：" in prompt or f"【{name}】" in prompt for name in names)
    result, _ = _review_run({0: [support, support], 1: [support, devil]}, anonymous=True)
    assert any(r["agent"] == names[0] for r in result["rounds"][0]["replies"])


def test_expert_review_stop_before_summary():
    from multi_agent_runtime import discuss

    agents = _expert_agents()
    ans = "先做小范围试点再推广"
    support = _j("support", ans, "试点成本低且可回退")
    state = {"n": 0}

    def seat_runner(prompt, agent, round_no):
        state["n"] += 1
        return support

    summaries = []
    result = discuss("议题", agents, lambda p: "x", expert=True, expert_review=True,
                     rounds=2, seat_runner=seat_runner,
                     summary_runner=lambda p: summaries.append(p) or "s",
                     should_stop=lambda: state["n"] >= 1)
    assert result["stopped"] is True and not summaries
    assert result["review"]["ready_for_human_review"] is False


def test_history_expert_v2_fields_and_legacy_compat(tmp_path):
    review = {"ready_for_human_review": True, "devil": "2号席", "challenged": True,
              "agrees": 2, "hollow": False, "first_round_converged": True,
              "dissents": [{"agent": "a", "round": 1, "stance": "reserve", "reason": "r"}],
              "secret": "sk-xxx"}
    base = dict(question="q", participants=[{"name": "a", "seat": 1}])
    rec = mh.build_session({"rounds": [{"round": 1, "replies": [{"agent": "a", "text": "t"}]}]},
                           meeting_type="expert", anonymous=True, review=review,
                           confirmed=True, **base)
    saved = mh.save_session(rec, tmp_path, meeting_type="expert", strict=True)
    assert saved["anonymous"] is True and saved["confirmed"] is True
    assert "secret" not in saved["review"] and saved["review"]["dissents"][0]["stance"] == "reserve"
    loaded = mh.load_sessions(tmp_path, meeting_type="expert")[0]
    assert loaded["confirmed"] is True and loaded["review"]["agrees"] == 2
    # 未就绪的回执不能保持已确认
    rec2 = mh.build_session({"rounds": [{"round": 1, "replies": [{"agent": "a", "text": "t"}]}]},
                            meeting_type="expert", review={"ready_for_human_review": False},
                            confirmed=True, **base)
    assert mh.save_session(rec2, tmp_path, meeting_type="expert")["confirmed"] is False
    # 旧记录（无 V2 字段）不自动视为已确认；桌宠记录不带 V2 字段
    legacy = {"question": "q", "rounds_data": [{"round": 1, "replies": [{"agent": "a", "text": "t"}]}]}
    assert mh._clean_session(legacy, meeting_type="expert")["confirmed"] is False
    assert "review" not in mh._clean_session(legacy, meeting_type="pet")


def test_history_strict_write_failure_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rec = mh.build_session({"rounds": [{"round": 1, "replies": [{"agent": "a", "text": "t"}]}]},
                           question="q", participants=[], meeting_type="expert")
    with pytest.raises(OSError):
        mh.save_session(rec, blocker / "sub", meeting_type="expert", strict=True)
    assert mh.save_session(rec, blocker / "sub", meeting_type="expert") is not None


def test_expert_worker_search_only_feeds_host_summary(monkeypatch):
    """主持席联网：只拼进主持总结提示，不发给其他席位，不勾选就不检索。"""
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    import chat_contract
    import multi_agent_ui
    import web_search

    agents = [{"name": "1 号席 · 主持", "cfg": {}, "task": "chat"},
              {"name": "2 号席 · 反方", "cfg": {}, "task": "chat"}]
    monkeypatch.setattr(chat_contract, "load_agent_config", lambda: {"web_search": {}})
    monkeypatch.setattr(web_search, "ready", lambda cfg: True)
    calls = []
    monkeypatch.setattr(
        web_search, "research",
        lambda cfg, q, **kw: calls.append((q, kw)) or
        "[联网资料] 来源：https://example.com")
    prompts = []

    def fake_stream(cfg, sys_msg, msgs, **kw):
        prompts.append(msgs[-1]["content"])
        yield "主持总结"

    def fake_discuss(question, parsed, runner, **kw):
        assert runner is None
        return {"ok": True, "rounds": [],
                "host_summary": kw["summary_runner"]("总结提示"), "review": {}}

    worker = multi_agent_ui.DiscussWorker(
        agents, "议题", rounds=1, expert=True, expert_review=True,
        web_search=True, search_query="检索议题")
    monkeypatch.setattr(worker, "_agent_cfg", lambda agent: {"chat": {}})
    result = worker._run_expert(fake_discuss, fake_stream, lambda *a, **k: None)
    assert result["host_summary"] == "主持总结"
    assert len(calls) == 1 and calls[0][0] == "检索议题"
    assert len(prompts) == 1
    assert prompts[0].startswith("[联网资料]")
    assert prompts[0].endswith("总结提示")

    worker2 = multi_agent_ui.DiscussWorker(
        agents, "议题", rounds=1, expert=True, expert_review=True,
        web_search=False, search_query="检索议题")
    monkeypatch.setattr(worker2, "_agent_cfg", lambda agent: {"chat": {}})
    prompts.clear()
    calls.clear()
    worker2._run_expert(fake_discuss, fake_stream, lambda *a, **k: None)
    assert calls == [] and prompts == ["总结提示"]


def test_expert_worker_search_skipped_when_not_ready(monkeypatch):
    """本机没配搜索时即使勾选也不发检索、不拼资料。"""
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    import chat_contract
    import multi_agent_ui
    import web_search

    monkeypatch.setattr(chat_contract, "load_agent_config", lambda: {})
    monkeypatch.setattr(web_search, "ready", lambda cfg: False)
    called = []
    monkeypatch.setattr(web_search, "research", lambda *a, **k: called.append(1) or "x")
    worker = multi_agent_ui.DiscussWorker(
        [{"name": "1 号席 · 主持", "cfg": {}, "task": "chat"}],
        "议题", rounds=1, expert=True, expert_review=True,
        web_search=True, search_query="议题")
    monkeypatch.setattr(worker, "_agent_cfg", lambda agent: {"chat": {}})
    assert worker._expert_search_block() == ""
    assert called == []
