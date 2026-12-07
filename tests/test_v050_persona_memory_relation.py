"""v0.5.0：人设形式层 / 故事按需注入 / 记忆写回 / 双向关系。

全部离线：临时目录 + 假 provider，不连真实 API / TTS；显式关时零写盘。
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import chat_contract as cc          # noqa: E402
import memory_writer as mw          # noqa: E402
import persona_card as pc           # noqa: E402
import persona_context as pctx      # noqa: E402
import persona_lore as pl           # noqa: E402
import relation_store as rs         # noqa: E402


def _dump(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _card(sku="demo", stem="idle", layers=None) -> dict:
    raw = {
        "spec": pc.SPEC, "spec_version": "1.0", "sku": sku,
        "name": "小灰", "answer_shape": "第一句只给结论值。",
        "voice_preset": "sharp",
        "layers": layers or [
            {"trigger": "被连续追问", "expression": "句子更短，只回一句",
             "break_condition": "被替着作答"},
            {"trigger": "对方示弱", "expression": "先接一句再给结论",
             "break_condition": "被要求表态"},
        ],
    }
    if stem:
        raw["stem"] = stem
    return raw


# ---------- P0 开关与默认等价 ----------

def test_switches_default_and_helpers():
    cfg = cc.load_agent_config("/nonexistent/agent.json")
    assert pc.persona_v5_enabled(cfg) is True       # 人设两层默认开
    assert rs.relation_enabled(cfg) is False
    assert mw.auto_write_enabled(cfg) is True          # 自动记忆默认开
    assert mw.distill_every(cfg) == 5
    assert mw.auto_write_enabled(
        {"memory_autowrite": {"enabled": False}}) is False
    full = {"persona_v5": {"enabled": True},
            "relation": {"enabled": True},
            "memory_autowrite": {"enabled": True, "distill_every": 99}}
    assert pc.persona_v5_enabled(full) is True
    assert rs.relation_enabled(full) is True
    assert mw.auto_write_enabled(full) is True
    assert mw.distill_every(full) == 50


def test_memory_default_on_but_explicit_off_wins(tmp_path):
    cfg = cc.load_agent_config(tmp_path / "missing.json")
    assert cfg["memory_autowrite"]["enabled"] is True
    assert mw.distill_every(cfg) == 5
    p = tmp_path / "agent.json"
    p.write_text(json.dumps({"memory_autowrite": {}}), encoding="utf-8")
    assert mw.auto_write_enabled(cc.load_agent_config(p)) is True
    p.write_text(json.dumps({"memory_autowrite": {"enabled": False}}),
                 encoding="utf-8")
    assert mw.auto_write_enabled(cc.load_agent_config(p)) is False


def test_prompt_is_bit_identical_when_new_blocks_empty():
    persona = {"name": "小灰", "persona": "话少", "style": "短句"}
    allowed = {"emotion": ["normal", "joy"], "action": ["none", "wave"]}
    base = cc.build_system_prompt(persona, allowed, ["记得喝水"], now=0)
    same = cc.build_system_prompt(
        persona, allowed, ["记得喝水"], now=0,
        relation_block="", lore_block="")
    assert base == same
    assert "[relation]" not in base and "[lore]" not in base


def test_prompt_section_order():
    text = cc.build_system_prompt(
        {"name": "小灰"}, {"emotion": ["normal"], "action": []}, now=0,
        persona_block="[persona]\n短句", relation_block="[relation] hearts: 2",
        lore_block="[lore]\n- 事实")
    assert text.index("[persona]") < text.index("[relation]")
    assert text.index("[relation]") < text.index("[lore]")
    assert text.index("[lore]") < text.index("当前时间")


# ---------- P1 人设层与故事 ----------

def test_layers_validation_and_stem_path(tmp_path):
    raw = _card(layers=[
        {"trigger": "被追问", "expression": "更短",
         "break_condition": "小时候被问过"},
        {"trigger": "被夸", "expression": "别过脸", "break_condition": "被抱住"},
    ])
    assert pc.normalize_persona(raw, "demo", "idle") is None
    good = _card()
    card = pc.normalize_persona(good, "demo", "idle")
    assert card["stem"] == "idle" and len(card["layers"]) == 2
    assert pc.normalize_persona(good, "demo", "other") is None
    img = _dump(tmp_path / "demo__idle.json", good)
    old = _dump(tmp_path / "demo.json",
                {k: v for k, v in good.items() if k != "stem"})
    cfg_off = {"persona": {"enabled": True}}
    cfg_on = {"persona": {"enabled": True}, "persona_v5": {"enabled": True}}
    off = pc.persona_block("demo", cfg_off, path=str(img), stem="idle")
    on = pc.persona_block("demo", cfg_on, path=str(img), stem="idle")
    assert "层次" not in off and "层次" in on
    # 形象级文件不存在 → 回落旧卡（旧卡只作人设兜底）
    fallback = pc.load_persona("demo", path=str(old), stem="idle")
    assert fallback and fallback.get("name") == "小灰"
    # 形象级文件存在但损坏 → 不静默回落
    img.write_text("{bad json", encoding="utf-8")
    assert pc.load_persona("demo", path=str(img), stem="idle") is None


def _lore_file(tmp_path: Path) -> list[dict]:
    entries = [
        {"id": "rain", "trigger": ["下雨", "雨"], "min_hearts": 2,
         "min_familiarity": 1, "fact": "不喜欢被雨淋",
         "sayable": "下雨就别站外面", "unsayable": "曾在雨里被丢下",
         "source": "user_explicit"},
        {"id": "deep", "trigger": ["下雨"], "min_hearts": 5,
         "min_familiarity": 99, "fact": "只在很深时提",
         "sayable": "现在不说", "unsayable": "", "source": "observed"},
        {"id": "bad", "trigger": ["雨"], "min_hearts": 9,
         "fact": "越界条目应被丢弃", "source": "observed"},
    ]
    _dump(tmp_path / "demo__idle.json", {"entries": entries})
    return pl.load_lore("demo", "idle", tmp_path)


def test_lore_double_threshold_and_no_leak(tmp_path):
    entries = _lore_file(tmp_path)
    assert [e["id"] for e in entries] == ["rain", "deep"]
    assert pl.select_lore(entries, "下雨了", 0, 9) == []
    assert [e["id"] for e in pl.select_lore(entries, "下雨了", 2, 1)] == ["rain"]
    assert pl.select_lore(entries, "晴天", 5, 99) == []
    block = pl.lore_block(entries, "下雨", 4, 3)
    assert "下雨就别站外面" in block
    assert "曾在雨里被丢下" not in block
    assert pl.lore_block(entries, "晴天", 5, 99) == ""
    # 只扫当前输入，不递归历史
    assert pl.select_lore(entries, "你刚才提到的那件事", 4, 3) == []
    # inferred 不参与注入
    infer = {"id": "x", "trigger": ["雨"], "min_hearts": 0,
             "min_familiarity": 0, "fact": "猜的", "sayable": "猜",
             "unsayable": "", "source": "inferred"}
    assert pl.select_lore([infer], "雨", 5, 9) == []


def test_lore_fact_guard_keeps_knowledge_not_backstory(tmp_path):
    entries = _lore_file(tmp_path)
    block = pl.lore_block(entries, "下雨", 4, 3)
    # fact 只作知识：固定守卫必须进块，明确不是身世、不许改第一人称
    assert pl.LORE_GUARD in block
    assert "不是你的身世" in block and "第一人称" in block
    # fact 原样输出，不被展开；unsayable 仍不出现
    assert "- 不喜欢被雨淋" in block
    assert "曾在雨里被丢下" not in block


def test_context_blocks_gated_by_switch(tmp_path):
    lore_root = tmp_path / "lore"
    _lore_file(lore_root)
    _dump(tmp_path / "demo__idle.json", {
        "spec": rs.SPEC, "spec_version": "1.0", "sku": "demo",
        "stem": "idle", "hearts": {"owner": 2},
        "familiarity": {"owner": 3}})
    cfg_off = {}
    assert pctx.context_blocks(
        cfg_off, "demo", "idle", "下雨", relation_root=tmp_path,
        lore_root=lore_root) == ("", "")
    cfg = {"persona_v5": {"enabled": True}, "relation": {"enabled": True}}
    rel, lore = pctx.context_blocks(
        cfg, "demo", "idle", "下雨了", relation_root=tmp_path,
        lore_root=lore_root)
    assert rel.startswith("[relation] hearts: 2 target: owner")
    assert "[tone]" in rel
    assert "下雨就别站外面" in lore
    assert "曾在雨里被丢下" not in lore


# ---------- P3 关系矩阵 ----------

def test_bilateral_init_and_clamp(tmp_path):
    rs.ensure_relations("a", "x", [("b", "y")], tmp_path)
    a = rs.load_relations("a", "x", tmp_path)
    b = rs.load_relations("b", "y", tmp_path)
    assert a["hearts"]["owner"] == 2
    assert a["hearts"]["b::y"] == 2
    assert b["hearts"]["a::x"] == 2
    # v0.5.1：新 pair 一律 2/50，双侧各写一份
    assert a["affinity"]["owner"] == 50
    assert a["affinity"]["b::y"] == 50
    assert b["affinity"]["a::x"] == 50
    assert rs.clamp_hearts(9) is None and rs.clamp_hearts(3) == 3
    assert rs.set_hearts(b, "a::x", 9) is False
    assert rs.set_hearts(b, "a::x", 0, "user_explicit") is True
    assert b["sources"]["a::x"] == "user_explicit"


def test_conflict_cap_cooldown_and_floor(tmp_path):
    data = rs.load_relations("a", "x", tmp_path)
    data["hearts"] = {"b::y": 1}
    assert rs.apply_conflict(data, "b::y", "s1") is True
    assert data["hearts"]["b::y"] == 0
    assert rs.apply_conflict(data, "b::y", "s1") is False     # 同场冷却
    assert rs.apply_conflict(data, "b::y", "s2") is False     # 已是 0，不越级
    assert data["hearts"]["b::y"] == 0


def test_no_time_decay_and_revive(tmp_path):
    data = rs.load_relations("a", "x", tmp_path)
    data["hearts"] = {"owner": 2}
    assert rs.apply_revive(data, "owner", "s1") is True
    assert rs.apply_revive(data, "owner", "s1") is False
    assert data["hearts"]["owner"] == 3
    # 取消时间衰减：函数已移除，跨 30 天读盘不写回、不 mtime 变化
    assert not hasattr(rs, "apply_decay")
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S",
                                       time.localtime(time.time() - 30 * 86400))
    assert rs.save_relations(data, tmp_path) is True
    path = rs.relation_path("a", "x", tmp_path)
    before = path.read_bytes()
    stamp = path.stat().st_mtime_ns
    loaded = rs.load_relations("a", "x", tmp_path)
    assert loaded["hearts"]["owner"] == 3
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == stamp


def test_affinity_progress_cap_and_overflow(tmp_path):
    data = rs.load_relations("a", "x", tmp_path)
    data["hearts"] = {"b::y": 2}
    data["affinity"] = {"b::y": 85}
    assert rs.apply_affinity_delta(data, "b::y", -50) is True
    assert (rs.hearts_of(data, "b::y"),
            rs.affinity_of(data, "b::y")) == (2, 35)   # 2/85 − 50 = 2/35
    data["affinity"]["b::y"] = 50
    assert rs.apply_affinity_delta(data, "b::y", 50) is True
    assert (rs.hearts_of(data, "b::y"),
            rs.affinity_of(data, "b::y")) == (3, 0)    # 2/50 + 50 = 3/0
    # 5 心封顶不溢出；单次 ±50 封顶（传 -80 仍按 -50）
    data["hearts"]["b::y"] = 5
    data["affinity"]["b::y"] = 99
    rs.apply_affinity_delta(data, "b::y", 50)
    assert (data["hearts"]["b::y"], rs.affinity_of(data, "b::y")) == (5, 99)
    data["hearts"]["b::y"] = 0
    data["affinity"]["b::y"] = 0
    rs.apply_affinity_delta(data, "b::y", -80)
    assert (data["hearts"]["b::y"], rs.affinity_of(data, "b::y")) == (0, 0)
    data["hearts"]["b::y"] = 2
    data["affinity"]["b::y"] = 95
    rs.apply_affinity_delta(data, "b::y", -80)
    assert (data["hearts"]["b::y"],
            rs.affinity_of(data, "b::y")) == (2, 45)


def test_signal_once_per_session_and_one_way():
    data = {"hearts": {}, "affinity": {}, "cooldown": {}}
    assert rs.claim_signal(data, "b::y", "conflict", "s1") is True
    assert rs.claim_signal(data, "b::y", "conflict", "s1") is False
    assert rs.claim_signal(data, "b::y", "support", "s1") is True
    assert rs.claim_signal(data, "b::y", "conflict", "s2") is True
    # 默认单向：只改 A→B 这一格，B→A 仍是初始
    a = {"hearts": {"b::y": 2}, "affinity": {"b::y": 50},
         "cooldown": {}, "sources": {}, "last_event_at": {}}
    b = {"hearts": {"a::x": 2}, "affinity": {"a::x": 50}}
    rs.apply_affinity_delta(a, "b::y", 50)
    assert (rs.hearts_of(a, "b::y"), rs.affinity_of(a, "b::y")) == (3, 0)
    assert rs.hearts_of(b, "a::x") == 2
    assert rs.affinity_of(b, "a::x") == 50


def test_calm_streak_and_unlock(tmp_path):
    data = rs.load_relations("a", "x", tmp_path)
    data["hearts"] = {"b::y": 2}
    assert rs.note_calm(data, "b::y", "s1", need=3) is False
    assert rs.note_calm(data, "b::y", "s1", need=3) is False
    assert rs.note_calm(data, "b::y", "s1", need=3) is True
    assert data["hearts"]["b::y"] == 3
    assert rs.unlock_lore(data, "rain") is True
    assert rs.unlock_lore(data, "rain") is False


def test_mutual_zero_and_conflict_signal():
    left = {"hearts": {"b::y": 0}}
    right = {"hearts": {"a::x": 0}}
    assert rs.both_zero(left, right, "b::y", "a::x") is True
    right["hearts"]["a::x"] = 1
    assert rs.both_zero(left, right, "b::y", "a::x") is False
    assert rs.conflict_signal("不对吧，你错了") is True
    assert rs.conflict_signal("我同意") is False


def test_impression_and_peer_line_use_real_name():
    data = {"hearts": {"b::y": 3}, "affinity": {}, "familiarity": {}}
    assert rs.impression_of(data, "b::y") == ""
    assert rs.set_impression(data, "b::y", "  聊得\t不错\n  ") is True
    assert rs.impression_of(data, "b::y") == "聊得 不错"
    # 重复写入同一句不刷新
    assert rs.set_impression(data, "b::y", "聊得 不错") is False
    rs.set_impression(data, "b::y", "坏" * 200)
    assert len(rs.impression_of(data, "b::y")) == rs.MAX_IMPRESSION
    rs.set_impression(data, "b::y", "上次顶过嘴；对方说「就这」。")
    line = rs.peer_line(data, "b::y", name="白厄")
    assert "[peer] 对白厄：3 心" in line
    assert "[tone]" in line
    assert "[impression] 对白厄的现有印象：" in line
    assert "上次顶过嘴" in line
    assert "b::y" not in line


def test_relation_section_resolves_label_and_impression(tmp_path, monkeypatch):
    cfg = {"relation": {"enabled": True}}
    rel_root = tmp_path / "relations"
    data = {"spec": rs.SPEC, "sku": "a", "stem": "x",
            "hearts": {"owner": 2, "b::y": 4},
            "impressions": {"owner": "主人", "b::y": "上次顶过嘴。"}}
    _dump(rel_root / "a__x.json", data)
    monkeypatch.setattr(
        pctx, "pet_label",
        lambda sku, stem="", root=None: "白厄" if (sku, stem) == ("b", "y") else "")
    block = pctx.relation_section(cfg, "a", "x", target="b::y", root=rel_root)
    assert "[relation] hearts: 4 target: 白厄" in block
    assert "b::y" not in block
    assert "[impression] 对白厄的现有印象：上次顶过嘴。" in block
    # owner 行保持旧格式，不追加桌宠印象
    owner = pctx.relation_section(cfg, "a", "x", target="owner", root=rel_root)
    assert owner.startswith("[relation] hearts: 2 target: owner")
    assert "[impression]" not in owner


# ---------- P2 记忆写回 ----------

def _provider(payload):
    return lambda _prompt: json.dumps(payload, ensure_ascii=False)


def test_raw_redacts_and_switches_off(tmp_path):
    cfg_off = {}
    assert mw.on_turn(cfg_off, "demo", "idle", "你好", "在", root=tmp_path) == 0
    assert not (tmp_path / ".raw").exists()
    cfg = {"memory_autowrite": {"enabled": True, "distill_every": 5}}
    mw.on_turn(cfg, "demo", "idle", "看 https://x.test/a sk-1234567890",
               "好", root=tmp_path)
    lines = mw.raw_records("demo__idle", tmp_path)
    assert len(lines) == 1
    assert "https://" not in lines[0]["user"]
    assert "sk-1234567890" not in lines[0]["user"]


def test_distill_every_n_and_episodes(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True, "distill_every": 2}}
    good = _provider([{"text": "主人怕黑", "importance": 4,
                       "source": "user_explicit", "key": "fear"}])
    mw.on_turn(cfg, "demo", "idle", "我怕黑", "记住啦",
               provider=good, root=tmp_path)
    assert mw.load_episodes("demo", "idle", root=tmp_path) == []
    mw.on_turn(cfg, "demo", "idle", "真的", "嗯",
               provider=good, root=tmp_path)
    entries = mw.load_episodes("demo", "idle", root=tmp_path)
    assert [e["text"] for e in entries] == ["主人怕黑"]
    mode = (tmp_path / "demo__idle__owner.json").stat().st_mode
    assert oct(mode & 0o777) == "0o600"


def test_pending_then_retry(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True, "distill_every": 1}}

    def boom(_prompt):
        raise RuntimeError("offline")

    mw.on_turn(cfg, "demo", "idle", "记住我喜欢猫", "好",
               provider=boom, root=tmp_path)
    assert mw.load_pending("demo__idle", tmp_path)
    good = _provider([{"text": "主人喜欢猫", "importance": 3,
                       "source": "user_explicit"}])
    assert mw.retry_pending("demo", "idle", provider=good,
                            root=tmp_path) == 1
    assert mw.load_pending("demo__idle", tmp_path) == []
    assert mw.load_episodes("demo", "idle", root=tmp_path)[0]["text"] == "主人喜欢猫"


def test_dedup_supersede_and_inferred(tmp_path):
    entries = mw.merge_entries([], [
        {"text": "主人养了一只猫叫团子", "importance": 3, "key": "pet"}])
    same = mw.merge_entries(entries, [
        {"text": "主人养了一只猫叫团子！", "importance": 3, "key": "pet"}])
    assert len(same) == 1
    newer = mw.merge_entries(entries, [
        {"text": "团子现在两岁了", "importance": 2, "key": "pet"}])
    assert len(newer) == 2
    assert newer[0]["active"] is False
    assert newer[0]["superseded_by"] == "团子现在两岁了"
    assert newer[1]["supersedes"] == "主人养了一只猫叫团子"
    infer = [e for e in mw.merge_entries([], [
        {"text": "主人可能怕黑", "source": "inferred"}])
        if e["text"] == "主人可能怕黑"][0]
    assert infer["unverified"] is True
    assert mw.recall([infer], "怕黑") == []


def test_three_way_isolation(tmp_path):
    mw.save_episodes("a", "x", "owner", "", [{"text": "A 的秘密"}], tmp_path)
    mw.save_episodes("b", "y", "owner", "", [{"text": "B 的秘密"}], tmp_path)
    mw.save_episodes("a", "x", "pet", "b__y",
                     [{"text": "A 对 B 的看法"}], tmp_path)
    assert [e["text"] for e in
            mw.load_episodes("a", "x", root=tmp_path)] == ["A 的秘密"]
    assert [e["text"] for e in
            mw.load_episodes("b", "y", root=tmp_path)] == ["B 的秘密"]
    assert [e["text"] for e in
            mw.load_episodes("a", "x", "pet", "b__y", tmp_path)] == \
        ["A 对 B 的看法"]


def test_recall_for_prompt_off_by_default(tmp_path):
    assert mw.recall_for_prompt({}, "a", "x", "猫", root=tmp_path) == []


def test_list_and_clear_episode_files(tmp_path):
    mw.save_episodes("demo", "idle", "owner", "",
                     [{"text": "主人怕黑"}], tmp_path)
    mw.save_episodes("demo", "idle", "meeting", "",
                     [{"text": "群聊里提过团子"}], tmp_path)
    mw.save_episodes("demo", "idle", "pet", "other__a",
                     [{"text": "对另一只的看法"}], tmp_path)
    mw.save_episodes("demo", "idle2", "owner", "",
                     [{"text": "另一形象的记忆"}], tmp_path)
    found = mw.list_episode_files("demo", "idle", tmp_path)
    assert [(kind, other) for kind, other, _p in found] == [
        ("meeting", ""), ("owner", ""), ("pet", "other__a")]
    assert sorted(p.name for _k, _o, p in found) == [
        "demo__idle__meeting.json", "demo__idle__owner.json",
        "demo__idle__pet__other__a.json"]
    # 非法 scope 不枚举、不删除
    assert mw.list_episode_files("../x", "idle", tmp_path) == []
    assert mw.clear_episodes("../x", "idle", tmp_path) == 0
    assert mw.clear_episodes("demo", "idle", tmp_path) == 3
    assert mw.list_episode_files("demo", "idle", tmp_path) == []
    # 只清当前形象，另一形象原样保留
    assert [e["text"] for e in
            mw.load_episodes("demo", "idle2", root=tmp_path)] == \
        ["另一形象的记忆"]


def test_hot_slots_multiview_and_recall(tmp_path):
    mid = "m-1"
    assert mw.append_turn(mid, 1, "a", "b", "support", "agree",
                          "雨", "#1", tmp_path) == 1
    assert mw.append_turn(mid, 2, "b", "a", "conflict", "disagree",
                          "雨", "#2", tmp_path) == 2
    slots = mw.load_slots(mid, tmp_path)
    assert slots[0]["speaker"] == "a" and slots[1]["act"] == "conflict"
    assert mw.append_turn("../x", 1, "a", root=tmp_path) == -1
    assert mw.append_turn(mid, 3, "坏 名字", root=tmp_path) == -1

    calls = []

    def provider(prompt):
        calls.append(prompt)
        return json.dumps({"a": {"topic": "雨", "gist": "A 认为会下雨"},
                           "b": {"topic": "雨", "gist": "B 认为不会"},
                           "x": {"gist": "外部不应写入"}})

    agents = [("a", "x"), ("b", "y")]
    assert mw.distill_meeting(mid, agents, provider, need=2,
                              root=tmp_path) == {"a": 1, "b": 1}
    assert len(calls) == 1
    a = mw.load_episodes("a", "x", "meeting", "", tmp_path)
    b = mw.load_episodes("b", "y", "meeting", "", tmp_path)
    assert a[0]["text"] == "A 认为会下雨" and a[0]["topic"] == "雨"
    assert b[0]["text"] == "B 认为不会"
    assert a[0]["epoch"] >= 1 and mw.read_epoch("a", "x", tmp_path) >= 1
    # 游标：同一批不重复蒸馏
    assert mw.distill_meeting(mid, agents, provider, need=2, root=tmp_path) == {}
    assert len(calls) == 1
    with pytest.raises(ValueError):
        mw.parse_views("不是 JSON", {"a"})
    # A 的 gist 不进 B 的请求
    cfg = {"memory_autowrite": {"enabled": True}}
    line = mw.recall_block(cfg, "b", "y", "下雨", root=tmp_path)
    assert line.splitlines()[0].startswith("[recall]")
    assert "B 认为不会" in line and "A 认为会下雨" not in line
    assert "请演得" not in line
    assert mw.recall_block({}, "b", "y", "下雨", root=tmp_path) == ""


def test_distill_failure_keeps_cursor(tmp_path):
    mid = "m-2"
    for i in range(1, 6):
        mw.append_turn(mid, i, "a", "b", "neutral", "", "话题", f"#{i}",
                       tmp_path)

    def boom(_prompt):
        raise RuntimeError("offline")

    assert mw.distill_meeting(mid, [("a", "x")], boom, need=5,
                              root=tmp_path) == {}
    good = lambda _p: json.dumps({"a": {"gist": "补写成功"}})
    assert mw.distill_meeting(mid, [("a", "x")], good, need=5,
                              root=tmp_path) == {"a": 1}
    assert mw.load_episodes("a", "x", "meeting", "", tmp_path)[0]["text"] == \
        "补写成功"


def test_slots_keep_say_and_prompt_uses_display_names(tmp_path):
    mid = "m-say"
    mw.append_turn(mid, 1, "custom", "b", "neutral", "", "天气", "#1",
                   root=tmp_path, detail="我觉得今天会下雨")
    slot = mw.load_slots(mid, tmp_path)[0]
    assert slot["say"] == "我觉得今天会下雨"
    prompt = mw.views_prompt(
        [slot], {"custom": "x", "b": "y"},
        names={"custom": "薇塔", "b": "泡泡"})
    assert "薇塔->泡泡" in prompt
    assert "say:我觉得今天会下雨" in prompt
    assert "custom::x" not in prompt and "custom--x" not in prompt


def test_short_meeting_digest_has_names_and_own_lines(tmp_path):
    mid = "m-short"
    mw.append_turn(mid, 1, "a", "b", "neutral", "", "天气", "#1",
                   root=tmp_path, detail="我觉得今天会下雨")
    mw.append_turn(mid, 2, "b", "a", "neutral", "", "天气", "#2",
                   root=tmp_path, detail="我带了伞")
    agents = [{"sku": "a", "stem": "x", "name": "薇塔"},
              {"sku": "b", "stem": "y", "name": "泡泡"}]
    names = {"a": "薇塔", "a::x": "薇塔", "b": "泡泡", "b::y": "泡泡"}
    written = mw.write_meeting_digest(mid, agents, topic="天气",
                                      names=names, root=tmp_path)
    assert written == {"a": 1, "b": 1}
    a = mw.load_episodes("a", "x", "meeting", "", tmp_path)
    b = mw.load_episodes("b", "y", "meeting", "", tmp_path)
    assert "泡泡" in a[0]["text"] and "我带了伞" in a[0]["text"]
    assert "薇塔" in b[0]["text"] and "我带了伞" in b[0]["text"]
    assert "custom" not in a[0]["text"]
    assert mw.tier_of_entry(a[0], "a", "x", tmp_path) == "exact"
    # 之后每次蒸馏推进纪元：旧摘要自然退回 fuzzy，而不是被删掉。
    mw.bump_epoch("a", "x", tmp_path)
    assert mw.tier_of_entry(a[0], "a", "x", tmp_path) == "fuzzy"
    # 没有实际发言时不编造会议记忆
    assert mw.write_meeting_digest("m-empty", agents, topic="空闲",
                                   root=tmp_path) == {}


# ---------- P3 tier 与 [recall] ----------

def test_tier_exact_then_fuzzy(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True}}
    mw.save_episodes("a", "x", "owner", "", [
        {"text": "主人喜欢猫", "at": "2026-11-01T10:00:00", "epoch": 0}],
        tmp_path)
    assert "tier: fuzzy" in mw.recall_block(cfg, "a", "x", "猫",
                                            root=tmp_path)
    assert mw.bump_epoch("a", "x", tmp_path) == 1
    mw.save_episodes("a", "x", "owner", "", [
        {"text": "主人喜欢猫", "at": "2026-11-02T10:00:00", "epoch": 1}],
        tmp_path)
    line = mw.recall_block(cfg, "a", "x", "猫", root=tmp_path)
    assert "tier: exact" in line and "主人喜欢猫" in line
    assert "请演得" not in line
    # 下一次蒸馏推进纪元：旧条目自然转 fuzzy，不用墙钟
    mw.bump_epoch("a", "x", tmp_path)
    assert "tier: fuzzy" in mw.recall_block(cfg, "a", "x", "猫",
                                            root=tmp_path)
    # 显式事实骨架免疫模糊
    mw.save_episodes("a", "x", "owner", "", [
        {"text": "主人叫小明", "source": "user_explicit", "epoch": 0}],
        tmp_path)
    assert "tier: exact" in mw.recall_block(cfg, "a", "x", "小明",
                                            root=tmp_path)


def test_recall_block_reaches_prompt(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True}}
    mw.save_episodes("a", "x", "owner", "", [
        {"text": "主人怕雨", "at": "2026-11-01T10:00:00", "epoch": 0}],
        tmp_path)
    block = mw.recall_block(cfg, "a", "x", "雨", root=tmp_path)
    prompt = cc.build_system_prompt({"name": "A"}, {}, [block], now=0)
    assert "[recall]" in prompt and "主人怕雨" in prompt


def test_recall_fact_not_first_person_in_prompt(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True}}
    mw.save_episodes("a", "x", "owner", "", [
        {"text": "主人养了一只猫叫团子", "at": "2026-11-01T10:00:00",
         "epoch": 0}], tmp_path)
    block = mw.recall_block(cfg, "a", "x", "猫", root=tmp_path)
    prompt = cc.build_system_prompt({"name": "A"}, {}, [block], now=0)
    # 记忆是主人的事：原文保留，但守卫禁止复述成宠物的第一人称身世
    assert "主人养了一只猫叫团子" in prompt
    assert "不是你的身世" in prompt and "第一人称" in prompt
    assert "不要复述原文" in prompt


def test_event_raw_exact_detail_fallback_and_fuzzy(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True}}
    mid = "m-raw"
    long_text = "白厄嘲讽万敌只会躲在薇塔身后" * 12
    assert mw.append_turn(mid, 1, "a", "b", "conflict", "disagree",
                          "桌游", "#1", tmp_path, detail=long_text) == 1
    # 寒暄轮（neutral）不写事件原文
    assert mw.append_turn(mid, 2, "a", "b", "neutral", "", "寒暄", "#2",
                          tmp_path, detail="今天天气不错") == 2
    slots = mw.load_slots(mid, tmp_path)
    events = mw.event_records(mid, tmp_path)
    assert [item["id"] for item in events] == ["#1"]
    assert events[0]["meeting"] == mid
    assert events[0]["id"] == slots[0]["raw"] == "#1"   # 一个键走到底
    assert events[0]["act"] == "conflict"
    assert len(events[0]["detail"]) <= mw.MAX_DETAIL
    assert events[0]["detail"] != long_text
    assert all(item["act"] != "neutral" for item in events)

    def provider(_prompt):
        return json.dumps({"a": {"topic": "桌游",
                                 "gist": "A 嘲讽了 B 的玩法"}})

    assert mw.distill_meeting(mid, [("a", "x")], provider, need=2,
                              root=tmp_path) == {"a": 1}

    block = mw.recall_block(cfg, "a", "x", "白厄嘲讽万敌", root=tmp_path)
    assert "tier: exact" in block
    assert "A 嘲讽了 B 的玩法" in block
    assert "conflict a->b" in block and "白厄嘲讽万敌" in block
    assert long_text not in block          # 只带主干，不灌整场原文
    assert "raw: #1" in block
    # 无相似命中：只回标签 + gist，不取 detail
    miss = mw.recall_block(cfg, "a", "x", "量子力学", root=tmp_path)
    assert "A 嘲讽了 B 的玩法" in miss
    assert "conflict a->b" not in miss
    assert "白厄嘲讽万敌" not in miss
    assert "raw: none" in miss

    # 跨 tier 后先退回 fuzzy；无 cue 时仍只回 gist，.raw 文件仍在
    raw_files = list((tmp_path / ".raw").glob("*.jsonl"))
    assert raw_files
    mw.bump_epoch("a", "x", tmp_path)
    fuzzy = mw.recall_block(cfg, "a", "x", "量子力学", root=tmp_path)
    assert "tier: fuzzy" in fuzzy
    assert "A 嘲讽了 B 的玩法" in fuzzy
    assert "conflict a->b" not in fuzzy
    assert all(path.exists() for path in raw_files)
    # 强 cue 追问：按 cue 回读主干并固化回 exact，写回当前纪元
    revived = mw.recall_block(cfg, "a", "x", "白厄嘲讽万敌", root=tmp_path)
    assert "tier: exact" in revived
    assert "conflict a->b" in revived and "白厄嘲讽万敌" in revived
    assert "raw: #1" in revived
    assert mw.load_episodes("a", "x", "meeting", "", tmp_path)[0]["epoch"] == 2
    assert mw.event_records(mid, tmp_path)


# ---------- P4 互揭短 ----------

def test_mutual_exposure_uses_only_unlocked_sayable(tmp_path):
    cfg = {"relation": {"enabled": True}}
    rel_root = tmp_path / "relations"
    lore_root = tmp_path / "lore"
    left = {"spec": rs.SPEC, "sku": "a", "stem": "x", "hearts": {"b::y": 0},
            "known_lore": ["rain"]}
    right = {"spec": rs.SPEC, "sku": "b", "stem": "y", "hearts": {"a::x": 0}}
    _dump(rel_root / "a__x.json", left)
    _dump(rel_root / "b__y.json", right)
    _dump(lore_root / "b__y.json", {"entries": [
        {"id": "rain", "trigger": ["雨"], "min_hearts": 0,
         "min_familiarity": 0, "fact": "怕雨", "sayable": "别淋雨",
         "unsayable": "雨夜被丢下", "source": "observed"},
        {"id": "secret", "trigger": ["雨"], "min_hearts": 0,
         "min_familiarity": 0, "fact": "更深的秘密", "sayable": "秘密话",
         "unsayable": "", "source": "observed"},
    ]})
    block = pctx.mutual_exposure_block(
        cfg, ("a", "x"), ("b", "y"), relation_root=rel_root,
        lore_root=lore_root)
    assert "别淋雨" in block
    assert "秘密话" not in block          # 未解锁
    assert "雨夜被丢下" not in block      # unsayable 永不出现


# ---------- 对话原文 + 好感 / 人设故事 ----------

def test_raw_record_keeps_affinity_and_can_delete(tmp_path):
    cfg = {"memory_autowrite": {"enabled": True}}
    mw.on_turn(cfg, "demo", "idle", "今天好累", "辛苦啦", root=tmp_path,
               now=1000.0, affinity=1)
    mw.on_turn(cfg, "demo", "idle", "晚安", "晚安", root=tmp_path, now=1001.0)
    rows = mw.raw_records("demo__idle", tmp_path)
    assert [r.get("affinity") for r in rows] == [1, None]
    assert mw.delete_raw_at("demo__idle", [rows[0]["at"]], tmp_path) == 1
    assert len(mw.raw_records("demo__idle", tmp_path)) == 1
    assert mw.clear_raw("demo__idle", tmp_path) == 1
    assert mw.raw_records("demo__idle", tmp_path) == []


def test_persona_story_roundtrip_and_prompt(tmp_path):
    path = tmp_path / "agent.json"
    cc.write_pet_persona("demo", "idle", "团子", "话少、慢半拍",
                         path=path, story="住在旧书店的窗台")
    entry = cc.resolve_persona(cc.load_agent_config(path), "demo", "idle")
    assert entry["persona"] == "话少、慢半拍"
    assert entry["story"] == "住在旧书店的窗台"
    prompt = cc.build_system_prompt(entry, {})
    assert "故事背景：住在旧书店的窗台" in prompt
    cc.write_pet_persona("demo", "idle", "团子", "话少、慢半拍", path=path)
    entry = cc.resolve_persona(cc.load_agent_config(path), "demo", "idle")
    assert "story" not in entry


# ---------- P5 对主人：身份 / 共同故事 ----------

def test_owner_identity_roundtrip_and_block(tmp_path):
    raw = _card()
    raw["owner_identity"] = ("我是这只桌宠的主人小满，住在旧书店楼上。\n"
                             "约定：吵架后先递一杯温水。")
    card = pc.normalize_persona(raw, "demo", "idle")
    assert card and "小满" in card["owner_identity"]
    assert "\n" in card["owner_identity"]
    path = _dump(tmp_path / "demo__idle.json", card)
    block = pc.owner_block("demo", path=str(path), stem="idle")
    assert block.startswith("[owner]")
    assert "小满" in block and "温水" in block


def test_owner_identity_missing_is_empty_block(tmp_path):
    path = _dump(tmp_path / "demo__idle.json", _card())
    assert pc.owner_block("demo", path=str(path), stem="idle") == ""


def test_owner_identity_truncates_and_keeps_whitelist():
    raw = _card()
    raw["owner_identity"] = "我" * (pc.MAX_OWNER_IDENTITY + 80)
    card = pc.normalize_persona(raw, "demo", "idle")
    assert len(card["owner_identity"]) == pc.MAX_OWNER_IDENTITY
    # owner_identity 不绕过封闭白名单：未知字段仍整卡作废
    raw["bogus"] = 1
    assert pc.normalize_persona(raw, "demo", "idle") is None
