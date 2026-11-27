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
