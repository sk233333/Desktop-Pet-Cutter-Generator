#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""娱乐讨论（语音）纯逻辑：音档、韵律适配、串行门禁、策略与历史隔离。"""

from __future__ import annotations

import hashlib
import json

import pytest

import array
import math
import wave
from pathlib import Path

from desktop_pet import (chat_contract, entertainment_policy as policy,
                         playback_gate, tts_adapter, tts_install, voice_card)
from desktop_pet.meeting_history_store import (build_session, load_sessions,
                                               save_session, session_markdown)
from desktop_pet.multi_agent_runtime import discuss

PROMPT = "青年女性，中高音区偏亮，咬字利落带一点气声，语速略快句尾常上扬，标准普通话气质机敏"


def _card(**over):
    raw = {
        "spec": "desktop_pet_voice",
        "spec_version": "1.0",
        "sku": "vita",
        "gender": "female",
        "engine": "qwen3tts",
        "mode": "custom",
        "speaker_id": "Serena",
        "lang": "Chinese",
        "prosody": {"rate": 0.92, "pitch": 0, "stability": 0.6},
        "voice_prompt": PROMPT,
        "license": "Apache-2.0",
        "source": "https://example.com/model",
        "sha256": "abc123",
        "reference_consent": "n/a",
    }
    raw.update(over)
    return raw


# ---------- voice_card ----------
def test_save_voice_card_roundtrip_and_clamp(tmp_path):
    p = tmp_path / "duo.json"
    card = voice_card.save_voice_card("duo", "custom", "Ryan", 1.05, path=p)
    assert card["speaker_id"] == "Ryan"
    assert card["gender"] == "male"
    assert card["license"] == "builtin"
    assert card["prosody"]["rate"] == 1.05
    loaded = voice_card.load_voice_card("duo", p)
    assert loaded["speaker_id"] == "Ryan"
    # 语速越界按闭集夹紧，音色与许可标记保留
    again = voice_card.save_voice_card("duo", "custom", "Ryan", 2.0, path=p)
    assert again["prosody"]["rate"] == 1.10
    assert again["license"] == "builtin"


def test_save_voice_card_builtin_resets_old_license(tmp_path):
    p = tmp_path / "vita.json"
    p.write_text(json.dumps(_card()), encoding="utf-8")
    card = voice_card.save_voice_card("vita", "custom", "Uncle_Fu", 0.95, path=p)
    assert card["speaker_id"] == "Uncle_Fu"
    assert card["gender"] == "male"
    # 内置音色不涉及真人克隆，许可三件套回到 builtin
    assert card["license"] == "builtin"
    assert card["sha256"] == "builtin"


def test_save_voice_card_clone_ref(tmp_path):
    src = tmp_path / "my_voice.wav"
    src.write_bytes(b"fake-reference-audio")
    card = voice_card.save_voice_card(
        "duo", "clone", path=tmp_path / "duo.json",
        ref_audio=src, ref_text="你好呀。")
    copied = tmp_path / "refs" / "duo_my_voice.wav"
    assert copied.is_file()
    assert card["mode"] == "clone"
    assert card["ref_audio"] == str(copied.resolve())
    assert card["ref_text"] == "你好呀。"
    assert card["license"] == "custom"
    assert card["sha256"] == hashlib.sha256(b"fake-reference-audio").hexdigest()
    # 只改语速时沿用参考音频
    again = voice_card.save_voice_card(
        "duo", "clone", rate=1.05, path=tmp_path / "duo.json")
    assert again["ref_audio"] == card["ref_audio"]
    assert again["prosody"]["rate"] == 1.05
    # 切回内置音色后参考音频清空，许可回到 builtin
    back = voice_card.save_voice_card(
        "duo", "custom", "Vivian", 1.0, path=tmp_path / "duo.json")
    assert back["mode"] == "custom" and back["ref_audio"] == ""
    assert back["license"] == "builtin"


def test_voice_card_languages_inferred(tmp_path):
    assert voice_card.infer_lang("Ono_Anna") == "Japanese"
    assert voice_card.infer_lang("Sohee") == "Korean"
    assert voice_card.infer_lang("not_a_speaker") == "Chinese"
    assert voice_card.normalize_voice(_card(lang="Klingon"), "vita")["lang"] == "Chinese"


def test_save_voice_card_rejects_bad_speaker(tmp_path):
    with pytest.raises(ValueError):
        voice_card.save_voice_card(
            "duo", "custom", "带空格 的id", path=tmp_path / "x.json")


def test_voice_card_clamps_and_drops_unknown():
    card = voice_card.normalize_voice(
        _card(prosody={"rate": 2.0, "pitch": -99, "volume": 9,
                       "stability": 3, "unknown": 1}, extra="drop"), "vita")
    assert card is not None
    assert card["prosody"] == {
        "rate": 1.1, "pitch": -12.0, "volume": 1.5, "stability": 1.0}
    assert "extra" not in card and "unknown" not in card["prosody"]


@pytest.mark.parametrize("field", ["license", "source", "sha256"])
def test_voice_card_requires_license_triplet(field):
    raw = _card()
    raw[field] = ""
    assert voice_card.normalize_voice(raw, "vita") is None


def test_voice_card_enum_defaults_and_public_figure_reject():
    card = voice_card.normalize_voice(
        _card(gender="robot", engine="unknown"), "vita")
    assert card["gender"] == "female"   # 非法 gender 按音色原生性别补全
    assert card["engine"] == "qwen3tts"
    bad = _card(voice_prompt=PROMPT + "，像周杰伦")
    assert voice_card.normalize_voice(bad, "vita") is None


def test_voice_card_clone_without_ref_falls_back_to_custom():
    card = voice_card.normalize_voice(
        _card(mode="clone", ref_audio="voice/ref.wav"), "vita")
    assert card is not None
    assert card["mode"] == "custom" and card["ref_audio"] == ""
    assert card["speaker_id"] == "Serena"


def test_unknown_speaker_falls_back_to_default():
    card = voice_card.normalize_voice(_card(speaker_id="legacy_speaker"), "vita")
    assert card["speaker_id"] == voice_card.DEFAULT_SPEAKER


def test_voice_pool_unique_speakers_and_seat_limits():
    a = voice_card.normalize_voice(_card(), "vita")
    b = voice_card.normalize_voice(_card(sku="bai", speaker_id="Serena"), "bai")
    assert voice_card.duplicate_speakers([a, b]) == ["Serena"]
    assert any("speaker_id" in e for e in voice_card.seat_errors([a, b]))
    # 单人场景合法；13 席才超出 12 席上限
    assert voice_card.seat_errors([a]) == []
    thirteen = [dict(a, speaker_id=f"s{i}") for i in range(13)]
    assert any("最多 12" in e for e in voice_card.seat_errors(thirteen))


def test_scene_presets_cover_five_sizes():
    assert [seats for _sid, _name, seats in voice_card.SCENES] == [1, 2, 3, 6, 12]
    assert voice_card.scene_seats("single") == 1
    assert voice_card.scene_seats("twelve") == 12
    assert voice_card.scene_seats("nope") == 2
    assert voice_card.scene_label("six") == "六人 · 6 席"


def test_voice_estimate_is_marked_estimated():
    est = voice_card.estimate_session(6, 3, 6.0)
    assert est["llm_calls"] == 18
    assert est["est_audio_seconds"] == 108.0
    assert est["estimated"] is True


def test_load_pool_reads_only_valid_cards(tmp_path):
    good = tmp_path / "vita.json"
    good.write_text(json.dumps(_card(), ensure_ascii=False), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_card(sku="bad", sha256=""),
                              ensure_ascii=False), encoding="utf-8")
    pool = voice_card.load_pool(tmp_path)
    assert [c["sku"] for c in pool] == ["vita"]


# ---------- tts_adapter ----------
def test_adapter_ssml_maps_closed_tags():
    card = voice_card.normalize_voice(_card(), "vita")
    out = tts_adapter.to_ssml("嗯[oral_1]好吧[pause_2]。[mark]", card)
    assert '<voice name="Serena"' in out
    assert 'rate="0.92"' in out and 'pitch="0st"' in out
    assert '<break time="250ms"/>' in out
    assert '<mark name="m1"/>' in out
    assert "[oral_1]" not in out


def test_adapter_style_and_plain_fallbacks():
    card = voice_card.normalize_voice(_card(), "vita")
    style = tts_adapter.to_style("[oral_2]真的吗[laugh]？", card)
    assert "口语化：很口语" in style
    assert "笑声" in style
    plain = tts_adapter.to_plain("[oral_2]真的吗[laugh]？[unknown]")
    assert "[" not in plain and "真的吗" in plain


def test_adapter_density_cap_and_unknown_tags():
    text = "[oral_2]" * 8 + "短句" + "[uv_break]"
    plain, events = tts_adapter.parse_tags(text)
    assert "[uv_break]" not in plain
    kept = tts_adapter._density_ok(plain, events)
    assert len([e for e in kept if e["kind"] == "oral"]) == 1


def test_adapter_picks_format_by_engine():
    assert tts_adapter.format_for_engine("qwen3tts") == "plain"
    assert tts_adapter.format_for_engine("cloud") == "style"
    assert tts_adapter.format_for_engine("espeak") == "plain"
    assert tts_adapter.format_for_engine("unknown") == "plain"
    card = voice_card.normalize_voice(_card(engine="cloud"), "vita")
    assert tts_adapter.render_for_card("嗯[pause_1]", card)["format"] == "style"


def test_probe_qwen_never_raises():
    assert isinstance(tts_adapter.probe_qwen(), bool)


# ---------- playback_gate ----------
def test_gate_wait_times_out_without_completion():
    gate = playback_gate.PlaybackGate(timeout_ms=1000)
    gate.begin("a", duration=1.0)
    assert gate.wait(timeout=0.01) == playback_gate.STATE_TIMEOUT
    assert gate.audio_active() is False


def test_gate_completion_waits_gap():
    slept = []
    gate = playback_gate.PlaybackGate(
        gap_ms=200, clock=lambda: 0.0, sleep=slept.append)
    token = gate.begin("a", duration=1.0)
    assert gate.audio_active() is True
    assert gate.complete(token) is True
    assert gate.wait() == playback_gate.STATE_COMPLETED
    assert slept == [0.2]


def test_gate_cancel_breaks_audio_and_never_releases_next():
    gate = playback_gate.PlaybackGate()
    stops = []
    gate.set_stop_callback(lambda: stops.append(1))
    gate.begin("a", duration=1.0)
    assert gate.cancel() is True
    assert stops == [1]
    assert gate.wait() == playback_gate.STATE_CANCELLED
    assert gate.complete(1) is False


def test_gate_strict_serial_blocks_until_player_completes():
    gate = playback_gate.PlaybackGate(timeout_ms=1000)
    player = playback_gate.FakePlayer(gate, auto_complete=False)
    player.play("第一句", "a")
    assert gate.wait(timeout=0.01) == playback_gate.STATE_TIMEOUT
    assert gate.audio_active() is False


def test_fake_player_can_drive_gate_completion():
    gate = playback_gate.PlaybackGate(gap_ms=0)
    player = playback_gate.FakePlayer(gate)
    token = gate.begin("a", duration=1.0)
    player.play("好。", "a", token=token,
                on_done=lambda: gate.complete(token))
    assert gate.wait() == playback_gate.STATE_COMPLETED
    assert player.played[0]["text"] == "好。"


def test_gate_mouth_level_follows_marks():
    now = [0.0]
    gate = playback_gate.PlaybackGate(clock=lambda: now[0])
    gate.begin("a", duration=2.0, mark_total=4)
    assert gate.mouth_level(["l0", "l1", "l2", "l3"]) == "l0"
    gate.on_mark()
    gate.on_mark()
    assert gate.progress() == 0.5
    assert gate.mouth_level(["l0", "l1", "l2", "l3"]) == "l2"
    gate.complete()
    assert gate.mouth_level(["l0", "l1"]) is None


def test_active_gate_registry_is_scoped():
    gate = playback_gate.PlaybackGate()
    playback_gate.set_active(gate)
    assert playback_gate.active_gate() is gate
    other = playback_gate.PlaybackGate()
    playback_gate.clear_active(other)
    assert playback_gate.active_gate() is gate
    playback_gate.clear_active(gate)
    assert playback_gate.active_gate() is None


# ---------- entertainment_policy ----------
def test_lead_is_never_stop_line_in_entertainment():
    assert policy.uses_lead_stop("entertainment") is False
    assert policy.uses_lead_stop("office") is True
    assert policy.uses_lead_stop("expert") is True
    assert policy.mode_rules("entertainment")["lead_stop"] is False


def test_stop_reason_only_user_or_rounds():
    assert policy.stop_reason(1, 3) == ""
    assert policy.stop_reason(3, 3) == "rounds"
    assert policy.stop_reason(1, 3, user_stopped=True) == "user"


def test_sanitize_strips_prefix_meta_and_limits_sentences():
    text = "结论：太晚了。我还要再想想。明天再说吧。"
    assert policy.sanitize_reply(text) == "太晚了。我还要再想想。"
    assert "题面" not in policy.sanitize_reply("题面说了算。换个话题。")


def test_system_prompt_injects_persona_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / ".config" / "desktop_pet" / "persona"
    root.mkdir(parents=True)
    (root / "vita.json").write_text(json.dumps({
        "spec": "desktop_pet_persona", "spec_version": "1.0", "sku": "vita",
        "name": "薇塔", "contradiction": "嘴硬，却会留下来",
        "answer_shape": "先给反应，再补一句理由",
        "interaction_examples": [{"user": "你走吗", "reply": "走啊。……你留我？"}],
        "voice_preset": "sharp",
    }, ensure_ascii=False), encoding="utf-8")
    cfg = {"persona": {"enabled": True}}
    text = policy.system_prompt("vita", cfg)
    assert "[persona]" in text
    assert "嘴硬，却会留下来" in text
    assert "1–2 句" in text


def test_persona_is_skipped_for_expert_mode():
    assert policy.persona_mode("expert") == ""
    assert policy.persona_mode("office") == "task"
    assert policy.persona_mode("entertainment") == "chat"


# ---------- history isolation ----------
def test_entertainment_history_is_a_third_store(tmp_path):
    result = {"rounds": [{"round": 1, "replies": [
        {"agent": "薇塔", "text": "走啊。"}]}]}
    seats = [{"name": f"席{i}", "sku": f"sku{i}"} for i in range(6)]
    session = build_session(
        result, question="你走吗", participants=seats,
        rounds=1, meeting_type="entertainment", voice=True)
    assert save_session(session, root=tmp_path,
                        meeting_type="entertainment") is not None
    saved = load_sessions(tmp_path, meeting_type="entertainment")
    assert saved[0]["voice"] is True
    assert len(saved[0]["participants"]) == 6
    assert (tmp_path / "meeting_history_entertainment.json").exists()
    assert not (tmp_path / "meeting_history.json").exists()
    assert not (tmp_path / "meeting_history_expert.json").exists()
    assert load_sessions(tmp_path) == []


# ---------- runtime cap ----------
def test_entertainment_single_seat_runs():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return "我先说一句。"

    result = discuss("聊聊", [{"name": "独坐"}], runner, rounds=1,
                     max_agents=1, entertainment=True)
    assert len(result["rounds"][0]["replies"]) == 1
    assert len(calls) == 1


def test_entertainment_can_run_six_seats():
    agents = [{"name": f"席{i}"} for i in range(6)]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return "好呀。"

    result = discuss("聊聊", agents, runner, rounds=1, max_agents=6,
                     entertainment=True)
    assert len(result["rounds"][0]["replies"]) == 6
    assert len(calls) == 6


def test_entertainment_twelve_seats_and_history_keeps_all(tmp_path):
    agents = [{"name": f"席{i}"} for i in range(12)]
    calls = []

    def runner(prompt):
        calls.append(prompt)
        return "好呀。"

    result = discuss("聊聊", agents, runner, rounds=1, max_agents=12,
                     entertainment=True)
    assert len(result["rounds"][0]["replies"]) == 12
    assert len(calls) == 12

    session = build_session(
        result, question="聊聊", participants=agents,
        rounds=1, meeting_type="entertainment", voice=False, scene="twelve")
    assert save_session(session, root=tmp_path,
                        meeting_type="entertainment") is not None
    saved = load_sessions(tmp_path, meeting_type="entertainment")[0]
    assert saved["scene"] == "twelve"
    assert len(saved["participants"]) == 12


# ---------- per-stem voice cards ----------
def test_voice_card_per_stem_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_card, "default_root", lambda: tmp_path)
    a = voice_card.save_voice_card(
        "duo", "custom", "Vivian", path=tmp_path / "duo__pose_a.json",
        stem="pose_a")
    b = voice_card.save_voice_card(
        "duo", "custom", "Eric", path=tmp_path / "duo__pose_b.json",
        stem="pose_b")
    assert voice_card.card_key(a) == "duo::pose_a"
    assert voice_card.card_key(b) == "duo::pose_b"
    assert voice_card.voice_path("duo", None, "pose a").name == \
        "duo__pose_a.json"
    assert voice_card.load_voice_card(
        "duo", tmp_path / "duo__pose_a.json", "pose_a")["speaker_id"] == "Vivian"
    pool = voice_card.load_pool(tmp_path)
    assert {voice_card.card_key(c) for c in pool} == {"duo::pose_a",
                                                      "duo::pose_b"}


def test_voice_card_stem_falls_back_to_sku_card(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_card, "default_root", lambda: tmp_path)
    voice_card.save_voice_card("duo", "custom", "Ryan",
                               path=tmp_path / "duo.json")
    card = voice_card.load_voice_card("duo", stem="pose_a")
    assert card["speaker_id"] == "Ryan"
    assert card["stem"] == ""          # 回落的仍是 SKU 级音档
    own = voice_card.save_voice_card("duo", "custom", "Serena",
                                     path=tmp_path / "duo__pose_a.json",
                                     stem="pose_a")
    assert own["stem"] == "pose_a"


def test_build_card_for_guest_is_memory_only():
    card = voice_card.build_card("guest_1", speaker_id="Eric", rate=1.1,
                                 volume=1.2)
    assert card["sku"] == "guest_1" and card["speaker_id"] == "Eric"
    assert card["license"] == "builtin"
    assert card["prosody"]["rate"] == 1.1
    with pytest.raises(ValueError):
        voice_card.build_card("guest_1", mode="clone")
    with pytest.raises(ValueError):
        voice_card.build_card("guest_1", speaker_id="not_a_speaker")


def _write_wav(path: Path, seconds: float = 3.0, rate: int = 44100,
               channels: int = 2, lead: float = 0.4):
    samples = array.array("h")
    total = int(seconds * rate)
    for i in range(total):
        t = i / rate
        value = (int(12000 * math.sin(2 * math.pi * 440 * t))
                 if lead <= t <= seconds - lead else 0)
        for _ in range(channels):
            samples.append(value)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(channels)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(samples.tobytes())
    return path


def test_prepare_reference_trims_resamples_and_validates(tmp_path):
    src = _write_wav(tmp_path / "raw.wav")
    info = voice_card.prepare_reference(src)
    assert info["processed"] is True
    assert 2.0 <= info["duration"] <= 3.0
    with wave.open(info["path"], "rb") as fh:
        assert fh.getnchannels() == 1
        assert fh.getframerate() == 24000
    Path(info["path"]).unlink()
    # 太短的参考音频在保存时被拒绝
    short = _write_wav(tmp_path / "short.wav", seconds=1.0, lead=0.0)
    with pytest.raises(ValueError):
        voice_card.save_voice_card(
            "duo", "clone", path=tmp_path / "duo.json", ref_audio=short)


def test_clone_preprocess_records_consent_and_stem(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_card, "default_root", lambda: tmp_path)
    src = _write_wav(tmp_path / "my voice.wav")
    card = voice_card.save_voice_card(
        "duo", "clone", path=tmp_path / "duo__pose_a.json", stem="pose_a",
        ref_audio=src, ref_text="你好。", consent="已获授权")
    assert card["mode"] == "clone"
    assert card["reference_consent"] == "已获授权"
    assert card["stem"] == "pose_a"
    assert Path(card["ref_audio"]).suffix == ".wav"
    assert "duo_pose_a" in Path(card["ref_audio"]).name
    assert card["sha256"] != "builtin"


# ---------- sentence streaming & cache ----------
def test_split_sentences_keeps_punctuation_and_caps_length():
    assert tts_adapter.split_sentences("第一句。第二句！第三句？") == \
        ["第一句。", "第二句！", "第三句？"]
    long = "长" * 300
    parts = tts_adapter.split_sentences(long, limit=120)
    assert len(parts) == 3 and all(len(p) <= 120 for p in parts)
    assert tts_adapter.split_sentences("") == []


def test_cache_key_stable_and_cache_dir_env(tmp_path, monkeypatch):
    payload = {"cmd": "speak", "text": "你好。", "mode": "custom"}
    assert tts_adapter._cache_key(payload) == \
        tts_adapter._cache_key(dict(payload))
    assert tts_adapter._cache_key(payload) != \
        tts_adapter._cache_key(dict(payload, text="再见。"))
    monkeypatch.setenv("DESKTOP_PET_TTS_CACHE", str(tmp_path))
    assert tts_adapter.cache_dir() == tmp_path


def test_play_streams_sentence_by_sentence(tmp_path, monkeypatch):
    """按句合成：第一句合成完就播，后面的句子边播边合成。"""
    monkeypatch.setattr(tts_adapter, "cache_dir", lambda: tmp_path / "cache")
    counter = {"n": 0}

    def fake_request(payload, timeout=180.0):
        counter["n"] += 1                # 后台预取与播放并发，每次给新文件
        fresh = tmp_path / f"synth{counter['n']}.wav"
        _write_wav(fresh, seconds=0.1, lead=0.0)
        return {"ok": True, "wav": str(fresh)}

    events: list[tuple] = []
    monkeypatch.setattr(tts_adapter._WORKER, "request", fake_request)
    monkeypatch.setattr(
        tts_adapter, "_play_wav",
        lambda path, stop: events.append(("play",)) or True)

    player = tts_adapter.QwenTTSPlayer(
        {"mode": "custom", "speaker_id": "Aiden", "lang": "Chinese"})
    errors: list[Exception] = []
    ok = player.play(
        "第一句。第二句！",
        on_chunk=lambda i, chunk, total, duration: events.append(
            ("chunk", i, chunk, total, duration)),
        on_error=errors.append)

    assert ok is True, errors
    assert [event[0] for event in events] == ["chunk", "play", "chunk", "play"]
    first = events[0]
    assert (first[0], first[1], first[2], first[3]) == (
        "chunk", 0, "第一句。", 2)
    assert first[4] == pytest.approx(0.1, abs=0.02)
    second = events[2]
    assert (second[1], second[2], second[3]) == (1, "第二句！", 2)


def test_prewarm_covers_every_sentence(tmp_path, monkeypatch):
    """预热按句切分，播放时逐句命中缓存，不再请求模型。"""
    monkeypatch.setattr(tts_adapter, "cache_dir", lambda: tmp_path / "cache")
    calls: list[str] = []
    counter = {"n": 0}

    def fake_request(payload, timeout=180.0):
        calls.append(payload["text"])
        counter["n"] += 1
        fresh = tmp_path / f"synth{counter['n']}.wav"
        _write_wav(fresh, seconds=0.1, lead=0.0)
        return {"ok": True, "wav": str(fresh)}

    monkeypatch.setattr(tts_adapter._WORKER, "request", fake_request)
    monkeypatch.setattr(tts_adapter, "_play_wav", lambda path, stop: True)

    player = tts_adapter.QwenTTSPlayer(
        {"mode": "custom", "speaker_id": "Aiden", "lang": "Chinese"})
    assert player.prewarm("第一句。第二句！") is True
    assert calls == ["第一句。", "第二句！"]
    assert player.play("第一句。第二句！") is True
    assert calls == ["第一句。", "第二句！"]


def test_prewarm_synthesizes_once_then_play_hits_cache(tmp_path, monkeypatch):
    """下一条先预热：只合成一次，播放时直接命中缓存，不再等 TTS。"""
    monkeypatch.setattr(tts_adapter, "cache_dir", lambda: tmp_path / "cache")
    source = tmp_path / "synth.wav"
    calls: list[str] = []

    def fake_request(payload, timeout=180.0):
        calls.append(payload["text"])
        _write_wav(source, seconds=0.1, lead=0.0)
        return {"ok": True, "wav": str(source)}

    monkeypatch.setattr(tts_adapter._WORKER, "request", fake_request)
    monkeypatch.setattr(tts_adapter, "_play_wav", lambda path, stop: True)

    player = tts_adapter.QwenTTSPlayer(
        {"mode": "custom", "speaker_id": "Aiden", "lang": "Chinese"})
    assert player.prewarm("下一句。") is True
    assert player.play("下一句。") is True
    assert calls == ["下一句。"]


def test_warm_loads_model_without_synthesis(monkeypatch):
    """召唤预热只发 warm 命令：加载模型，不合成、不出声。"""
    calls: list[dict] = []

    def fake_request(payload, timeout=180.0):
        calls.append(payload)
        return {"ok": True, "loaded": ["custom"]}

    monkeypatch.setattr(tts_adapter._WORKER, "request", fake_request)
    player = tts_adapter.QwenTTSPlayer(
        {"mode": "custom", "speaker_id": "Aiden", "lang": "Chinese"})
    assert player.warm() is True
    assert calls == [{"cmd": "warm", "mode": "custom"}]


def test_warm_uses_clone_mode_when_reference_audio(tmp_path, monkeypatch):
    ref = tmp_path / "ref.wav"
    _write_wav(ref, seconds=0.1, lead=0.0)
    calls: list[dict] = []

    def fake_request(payload, timeout=180.0):
        calls.append(payload)
        return {"ok": True}

    monkeypatch.setattr(tts_adapter._WORKER, "request", fake_request)
    player = tts_adapter.QwenTTSPlayer(
        {"mode": "clone", "ref_audio": str(ref)})
    assert player.warm() is True
    assert calls[0]["mode"] == "clone"


def test_pet_summon_warms_voice_in_background(monkeypatch):
    """召唤桌宠时（已开朗读且有音档）后台预热，不等第一次回话才加载。"""
    import types

    from desktop_pet import pet_window

    class _FakeThread:
        def __init__(self, target, name="", daemon=False):
            self.target = target
            self.name = name

        def start(self):
            self.target()

    warmed: list[dict] = []
    monkeypatch.setattr(pet_window.threading, "Thread", _FakeThread)
    monkeypatch.setattr(
        voice_card, "load_voice_card",
        lambda *a, **k: {"mode": "custom", "speaker_id": "Aiden"})
    monkeypatch.setattr(
        tts_adapter.QwenTTSPlayer, "available", staticmethod(lambda: True))
    monkeypatch.setattr(
        tts_adapter.QwenTTSPlayer, "warm",
        lambda self: warmed.append(self.card) or True)

    window = types.SimpleNamespace(
        chat_enabled=True, _chat_cfg={"chat": {"voice": True}},
        sku="demo", stem="idle")
    window._voice_reply_on = lambda: True
    pet_window.PetWindow._start_voice_warmup(window)
    assert warmed == [{"mode": "custom", "speaker_id": "Aiden"}]


def test_pet_summon_skips_voice_warm_when_voice_off(monkeypatch):
    import types

    from desktop_pet import pet_window

    started: list[str] = []

    class _FakeThread:
        def __init__(self, target, name="", daemon=False):
            started.append(name)

        def start(self):
            raise AssertionError("没开朗读不该预热")

    monkeypatch.setattr(pet_window.threading, "Thread", _FakeThread)
    window = types.SimpleNamespace(
        chat_enabled=True, _chat_cfg={"chat": {"voice": False}},
        sku="demo", stem="idle")
    window._voice_reply_on = lambda: False
    pet_window.PetWindow._start_voice_warmup(window)
    assert started == []


def test_interrupt_voice_stops_worker_and_clears_state():
    """打断朗读：停掉播放线程，清空待显示文本与气泡标记。"""
    import types

    from desktop_pet import pet_window

    stopped: list[int] = []

    class _FakeWorker:
        def stop(self):
            stopped.append(1)

    window = types.SimpleNamespace(
        _tts_worker=_FakeWorker(), _pending_voice_text="你好",
        _voice_bubble_shown=True)
    pet_window.PetWindow._interrupt_voice(window)
    assert stopped == [1]
    assert window._tts_worker is None
    assert window._pending_voice_text == ""
    assert window._voice_bubble_shown is False


def test_close_event_interrupts_voice():
    """关闭 / 切换桌宠走 closeEvent，必须掐断正在播放的朗读。"""
    src = (Path(__file__).resolve().parents[1]
           / "desktop_pet" / "pet_window.py").read_text(encoding="utf-8")
    body = src.split("def closeEvent(self, event):", 1)[1].split(
        "def body_rect", 1)[0]
    assert "self._interrupt_voice()" in body


def test_install_steps_are_copyable():
    steps = tts_adapter.install_steps()
    assert steps and all(isinstance(s, str) and s for s in steps)
    assert any("qwen-tts" in s for s in steps)


def test_windows_venv_and_frozen_worker_paths(monkeypatch, tmp_path):
    """Windows 的 venv 在 Scripts/；冻结包的 worker 要拷出 _MEIPASS 再跑。"""
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    monkeypatch.setenv("DESKTOP_PET_TTS_TOOLS", str(tmp_path / "tools"))
    monkeypatch.setattr(tts_adapter.sys, "platform", "win32")
    assert (tts_adapter.venv_python()
            == tmp_path / "venv" / "Scripts" / "python.exe")
    worker = tmp_path / "bundle" / "qwen_tts_worker.py"
    worker.parent.mkdir()
    worker.write_text("# worker", encoding="utf-8")
    monkeypatch.setattr(
        tts_adapter.sys, "_MEIPASS", str(worker.parent), raising=False)
    copied = tts_adapter.worker_script()
    assert copied == tmp_path / "tools" / "qwen_tts_worker.py"
    assert copied.read_text(encoding="utf-8") == "# worker"


def test_windows_one_click_install_plan(monkeypatch, tmp_path):
    """Windows 不再让用户执行冻结 exe 的 `-m venv`，改用 uv 独立运行时。"""
    monkeypatch.setenv("DESKTOP_PET_QWEN_TTS_VENV", str(tmp_path / "venv"))
    monkeypatch.setenv("DESKTOP_PET_TTS_TOOLS", str(tmp_path / "tools"))
    monkeypatch.setattr(tts_install.sys, "platform", "win32")
    monkeypatch.setattr(tts_install.platform, "machine", lambda: "AMD64")
    steps = tts_install.manual_steps()
    text = "\n".join(steps)
    assert "qwen-tts" in text and "modelscope" in text
    assert "uv.exe venv --python 3.12" in text
    assert "python.exe" in text
    assert "python3 -m venv" not in text
    assert tts_install._uv_asset() == "uv-x86_64-pc-windows-msvc.zip"
    assert any("uv.exe" in s for s in tts_adapter.install_steps())


# ---------- configurable until_done & resume ----------
def test_until_done_rounds_override_and_start_round():
    counter = {"n": 0}

    def runner(prompt):
        counter["n"] += 1
        return (f"不同意。第{counter['n']}条理由都不同，"
                "避免被判定为已收敛。")

    agents = [{"name": "甲"}, {"name": "乙"}]
    result = discuss("聊聊", agents, runner, rounds=1, until_done=True,
                     until_rounds=3, start_round=2, max_agents=2,
                     entertainment=True)
    assert [r["round"] for r in result["rounds"]] == [2, 3]
    assert counter["n"] == 4


def test_until_done_default_cap_is_eight():
    agents = [{"name": "甲"}, {"name": "乙"}]

    def runner(prompt):
        return "不同意。这是另一条完全不同的理由，不会收敛。"

    result = discuss("聊聊", agents, runner, rounds=1, until_done=True,
                     max_agents=2, entertainment=True)
    assert len(result["rounds"]) == 8


def test_session_markdown_exports_rounds_and_summary():
    md = session_markdown({
        "question": "聊聊",
        "at": "2026-12-01T10:00:00",
        "mode": "until_done",
        "rounds": 1,
        "participants": [{"name": "甲"}],
        "rounds_data": [{"round": 1,
                         "replies": [{"agent": "甲", "text": "你好"}]}],
        "host_summary": "总结",
    })
    assert md.startswith("# 聊聊")
    assert "讨论到底" in md
    assert "**甲**：你好" in md
    assert "## 主持人总结" in md and "总结" in md


def test_entertainment_enabled_by_default(tmp_path):
    """配置层缺省为 true；界面已不提供开关，不再读取这个字段。"""
    cfg = chat_contract.load_agent_config(tmp_path / "missing.json")
    assert cfg["entertainment"]["enabled"] is True

    off = tmp_path / "agent.json"
    off.write_text('{"entertainment": {"enabled": false}}', encoding="utf-8")
    assert (chat_contract.load_agent_config(off)["entertainment"]
            ["enabled"] is False)


def test_entertainment_pool_reuses_office_meeting_pet_space(tmp_path,
                                                            monkeypatch):
    """候选池与「办公桌开会」同源：沿用它的桌宠空间名单与逐形象命名。"""
    from desktop_pet import entertainment_room_ui as room
    from desktop_pet import meeting_room_ui as meeting

    monkeypatch.setattr(meeting, "load_pets", lambda: [
        {"sku": "custom", "stem": "3b3d9f", "name": "小乙",
         "png": tmp_path / "a.png", "label": ""},
        {"sku": "custom", "stem": "demo_pet_anime3_pet", "name": "小丙",
         "png": tmp_path / "b.png", "label": ""},
    ])
    cards = {"custom::3b3d9f": {"speaker_id": "Serena"}}
    pets = room._manifest_pets({}, cards)
    assert [p["name"] for p in pets] == ["小乙", "小丙"]
    assert pets[0]["key"] == "custom::3b3d9f"
    assert pets[0]["card"]["speaker_id"] == "Serena"
    assert pets[1]["card"] is None


def test_pet_png_reads_pet_space_root(tmp_path, monkeypatch):
    """SKU 级兜底图也读桌宠空间根目录，而不是仓库内旧副本。"""
    from desktop_pet import entertainment_room_ui as room
    from desktop_pet import user_data

    sku_dir = tmp_path / "skusample"
    sku_dir.mkdir()
    (sku_dir / "manifest.json").write_text(
        json.dumps({"items": [{"stem": "a"}]}), encoding="utf-8")
    (sku_dir / "a.png").write_bytes(b"x")
    monkeypatch.setattr(user_data, "assets_root", lambda: tmp_path)
    assert room._pet_png("skusample") == str(sku_dir / "a.png")



