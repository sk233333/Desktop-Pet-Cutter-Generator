"""v0.5.0 GUI：记忆窗口新增只读「关系」页。离屏跑，不写用户目录。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402

import memory_ui  # noqa: E402
import chat_contract  # noqa: E402
import persona_editor_ui  # noqa: E402


def _no_user_config(monkeypatch):
    """开关读写只碰内存，不动真实 agent.json。"""
    cfg = {}

    def save(data):
        cfg.clear()
        cfg.update(data)
        return True

    monkeypatch.setattr(chat_contract, "load_agent_config", lambda: dict(cfg))
    monkeypatch.setattr(chat_contract, "save_agent_config", save)
    return cfg


def test_persona_editor_payloads(tmp_path, monkeypatch):
    monkeypatch.setattr(persona_editor_ui, "load_persona",
                        lambda *a, **k: {})
    layers = [
        {"trigger": "被追问", "expression": "更短", "break_condition": "被替答"},
        {"trigger": "被夸", "expression": "别过脸", "break_condition": "被抱住"},
    ]
    assert persona_editor_ui.save_layers(
        "demo", "idle", layers, root=tmp_path / "persona") is True
    data = (tmp_path / "persona" / "demo__idle.json").read_text(
        encoding="utf-8")
    assert "被追问" in data
    assert persona_editor_ui.save_layers(
        "demo", "idle", layers[:1], root=tmp_path / "persona") is False
    entries = [{"id": "rain", "trigger": ["雨"], "min_hearts": 2,
                "min_familiarity": 1, "fact": "怕雨", "sayable": "别淋雨",
                "unsayable": "旧事", "source": "observed"},
               {"id": "bad", "trigger": [], "fact": "非法"}]
    assert persona_editor_ui.save_lore_entries(
        "demo", "idle", entries, root=tmp_path / "lore") is True
    lore = (tmp_path / "lore" / "demo__idle.json").read_text(
        encoding="utf-8")
    assert "别淋雨" in lore and "非法" not in lore


def test_chat_worker_persists_remember(monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import chat_worker

    calls = []
    monkeypatch.setattr(chat_worker, "append_memory",
                        lambda key, text: calls.append((key, text)))
    # 关系写盘换到内存，避免测试碰真实 ~/.config
    hearts = {"owner": 0}
    monkeypatch.setattr(chat_worker, "ensure_relations",
                        lambda sku, stem: {"spec": "relation"})
    monkeypatch.setattr(chat_worker, "apply_familiarity",
                        lambda data, key, n: True)
    monkeypatch.setattr(chat_worker, "apply_affinity_delta",
                        lambda data, key, n: hearts.__setitem__(
                            key, hearts.get(key, 0) + n) or 1)
    saved = []
    monkeypatch.setattr(chat_worker, "save_relations",
                        lambda data: saved.append(dict(data)) or True)
    # 三个 v0.5.0 开关全关也应落盘：这是模型显式给出的「记住…」
    worker = chat_worker.ChatWorker(
        {}, {}, {}, [{"role": "user", "content": "记住我喜欢毛线"}],
        sku="demo", stem="idle")
    worker._after_turn({"text": "记住啦", "remember": " 喜欢毛线 "})
    assert calls == [("demo--idle", "喜欢毛线")]
    worker._after_turn({"text": "嗯"})
    assert calls == [("demo--idle", "喜欢毛线")]
    # 关系开关默认关，但每轮对话都要给主人加好感
    assert hearts["owner"] == 2
    assert len(saved) == 2


def test_chat_worker_injects_owner_block_even_when_persona_off(monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import chat_worker

    seen = {}
    monkeypatch.setattr(chat_worker, "context_blocks", lambda *a, **k: ("", ""))
    monkeypatch.setattr(chat_worker, "persona_block", lambda *a, **k: "")
    monkeypatch.setattr(chat_worker, "owner_block",
                        lambda *a, **k: "[owner] 我是主人小满")
    monkeypatch.setattr(chat_worker, "build_system_prompt",
                        lambda persona, allowed, memories, **kw:
                        seen.update(kw) or "SYS")
    monkeypatch.setattr(chat_worker.ChatWorker, "_run_once",
                        lambda self, sys_msg, messages, prefetched:
                        seen.update(run_sys=sys_msg))
    worker = chat_worker.ChatWorker(
        {}, {}, {}, [{"role": "user", "content": "在吗"}],
        sku="demo", stem="idle")
    worker.run()
    assert "[owner] 我是主人小满" in seen["persona_block"]
    assert seen["run_sys"] == "SYS"


def test_save_owner_identity_keeps_layers_and_deletes(tmp_path, monkeypatch):
    root = tmp_path / "persona"
    card_file = root / "demo__idle.json"

    def fake_load(sku, path, stem):
        return (json.loads(card_file.read_text(encoding="utf-8"))
                if card_file.exists() else {})

    monkeypatch.setattr(persona_editor_ui, "load_persona", fake_load)
    layers = [
        {"trigger": "被追问", "expression": "更短", "break_condition": "被替答"},
        {"trigger": "被夸", "expression": "别过脸", "break_condition": "被抱住"},
    ]
    assert persona_editor_ui.save_layers("demo", "idle", layers, root=root)
    assert persona_editor_ui.save_owner_identity(
        "demo", "idle", "我是小满，它是我的桌宠。", root=root) is True
    data = json.loads(card_file.read_text(encoding="utf-8"))
    assert data["owner_identity"] == "我是小满，它是我的桌宠。"
    assert data["layers"] == layers                    # 互不覆盖
    assert (card_file.stat().st_mode & 0o777) == 0o600
    assert persona_editor_ui.save_owner_identity("demo", "idle", " ", root=root)
    data = json.loads(card_file.read_text(encoding="utf-8"))
    assert "owner_identity" not in data and data["layers"] == layers


def test_purge_pets_removes_files_manifest_and_user_data(tmp_path):
    """永久删除只动这一只：素材 / manifest 条目 / 专属用户数据，不碰同目录其他只。"""
    pytest.importorskip("cv2")
    import ui_app

    class _Owner:
        def __init__(self):
            self.logs = []
            self.purged = []
            self.refreshed = 0

        def _log(self, msg):
            self.logs.append(msg)

        def _close_pet(self, src):
            pass

        def _purge_pet_data(self, sku, stem):
            self.purged.append((sku, stem))

        def _refresh_space(self):
            self.refreshed += 1

    owner = _Owner()
    owner._remove_manifest_item = ui_app.LaunchUI._remove_manifest_item.__get__(owner)
    owner._purge_pets = ui_app.LaunchUI._purge_pets.__get__(owner)

    out = tmp_path / "demo"
    out.mkdir()
    for name in ("a.png", "a.webp", "a_preview.png", "a_eyes1.png", "b.png"):
        (out / name).write_bytes(b"x")
    (out / "manifest.json").write_text(json.dumps(
        {"items": [{"stem": "a", "label": "团子"}, {"stem": "b"}]},
        ensure_ascii=False), encoding="utf-8")

    done = owner._purge_pets([(out, {"stem": "a", "label": "团子"})])

    assert done == 1
    assert not (out / "a.png").exists()
    assert not (out / "a_eyes1.png").exists()
    assert (out / "b.png").exists()          # 同目录其他桌宠不受影响
    assert owner.purged == [("demo", "a")]
    assert owner.refreshed == 1
    items = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]
    assert [it["stem"] for it in items] == ["b"]


def test_persona_editor_dialog_has_owner_tab(monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(persona_editor_ui, "load_persona",
                        lambda *a, **k: {"owner_identity": "我是小满"})
    monkeypatch.setattr(persona_editor_ui, "load_lore", lambda *a, **k: [])
    dlg = persona_editor_ui.PersonaEditorDialog(None, "demo", "idle")
    assert dlg.tabs.count() == 3
    assert dlg.tabs.tabText(0) == "对主人"
    assert dlg.tab_owner.text() == "我是小满"


def test_memory_window_has_relation_tab(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files",
                        lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: {
        "hearts": {"owner": 2, "other::x": 0},
        "familiarity": {"owner": 3},
        "sources": {"owner": "code", "other::x": "user_explicit"},
        "known_lore": ["rain"],
    })
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"])
    try:
        assert win.tabs.count() == 2
        assert win.tabs.tabText(0) == "记忆"
        assert win.tabs.tabText(1) == "关系"
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 主人：2 心" in text
        assert "user_explicit" in text
        assert "已知对方故事 1 条" in text
    finally:
        win.close()


def test_memory_window_aggregates_episodes(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [
        {"text": "主人怕黑", "at": "2025-01-01T10:00:00"}])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [
        ("owner", "", tmp_path / "demo__idle__owner.json")])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [
        {"text": "主人喜欢猫", "at": "2025-01-02T10:00:00",
         "source": "observed"}])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        assert win.list_items.count() == 2
        texts = [win.list_items.item(i).text()
                 for i in range(win.list_items.count())]
        assert any("[长期]" in t and "主人怕黑" in t for t in texts)
        assert any("[摘要]" in t and "主人喜欢猫" in t for t in texts)
        # 搜索只保留命中项
        win.ed_search.setText("猫")
        assert win.list_items.count() == 1
        win.ed_search.clear()
        assert "长期 1" in win.status.text()
        assert "摘要 1" in win.status.text()
    finally:
        win.close()


def test_memory_window_switches_write_config(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])  # noqa: F841
    cfg = _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        win.chk_memory.setChecked(True)
        assert cfg["memory_autowrite"]["enabled"] is True
        win.spin_every.setValue(8)
        assert cfg["memory_autowrite"]["distill_every"] == 8
        win.chk_relation.setChecked(True)
        assert cfg["relation"]["enabled"] is True
        win.chk_persona.setChecked(True)
        assert cfg["persona_v5"]["enabled"] is True
    finally:
        win.close()


def test_memory_window_relation_is_read_only(tmp_path, monkeypatch):
    """关系页只能看，心数只能靠聊天涨；不提供任何手动改入口。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    data = {"hearts": {"owner": 2}, "familiarity": {"owner": 0},
            "sources": {"owner": "code"}, "known_lore": []}
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: data)
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        # 手动心数相关的控件与方法都不该再存在
        assert not hasattr(win, "spin_hearts")
        assert not hasattr(win, "cb_rel_target")
        assert not hasattr(win, "_fix_hearts")
        assert not hasattr(win, "_init_relations")
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 主人：2 心" in text
        btn_texts = [b.text() for b in win.findChildren(QPushButton)]
        assert "校正心数" not in btn_texts
        assert "初始化关系" not in btn_texts
    finally:
        win.close()


def test_memory_window_relation_target_shows_pet_name(tmp_path, monkeypatch):
    """关系页把内部键 sku::stem 显示成桌宠名，owner 显示成主人。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: {
        "hearts": {"owner": 2, "custom::bgy_001_pet": 3},
        "familiarity": {}, "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    monkeypatch.setattr(memory_ui, "load_persona",
                        lambda sku, *a, **k: {"name": "蜜蜜"}
                        if sku == "custom" else None)
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"],
                                 current="demo--idle")
    try:
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 主人：2 心" in text
        assert "对 蜜蜜：3 心" in text
        assert "custom::bgy_001_pet" not in text   # 不再暴露内部键
    finally:
        win.close()


def test_memory_window_relation_falls_back_to_manifest_label(tmp_path, monkeypatch):
    """从桌宠窗口打开时只传当前 labels，其他桌宠仍按 manifest 解析出名字。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_persona", lambda *a, **k: None)
    monkeypatch.setattr(memory_ui, "_asset_label",
                        lambda sku, stem: "薇塔" if sku == "custom" else "")
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: {
        "hearts": {"custom::3513_pet": 2}, "familiarity": {},
        "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"],
                                 current="demo--idle",
                                 labels={"demo--idle": "白厄"})
    try:
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 薇塔：2 心" in text
        assert "custom::3513_pet" not in text
    finally:
        win.close()


def test_memory_window_relation_row_shows_impression(tmp_path, monkeypatch):
    """关系页除了心数，还要显示散会留下的印象，且不泄露内部键。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_persona", lambda *a, **k: None)
    monkeypatch.setattr(memory_ui, "_asset_label", lambda sku, stem: "白厄")
    monkeypatch.setattr(memory_ui, "load_relations", lambda *a, **k: {
        "hearts": {"custom::bgy_001_pet": 2}, "familiarity": {},
        "sources": {}, "known_lore": [],
        "impressions": {"custom::bgy_001_pet":
                        "聊「桌游」时顶过嘴；白厄说「就这」。"}})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"],
                                 current="demo--idle",
                                 labels={"demo--idle": "蜜蜜"})
    try:
        text = "\n".join(win.list_rel.item(i).text()
                         for i in range(win.list_rel.count()))
        assert "对 白厄：2 心" in text
        assert "印象：聊「桌游」时顶过嘴" in text
        assert "custom::bgy_001_pet" not in text
    finally:
        win.close()


def test_entertainment_impressions_feed_next_meeting(tmp_path, monkeypatch):
    """散会写印象；下一次相遇时 peer 段用心数 + 真实名 + 印象。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room
    import relation_store as rs

    rel_root = tmp_path / "relations"
    monkeypatch.setattr(
        room, "ensure_relations",
        lambda sku, stem="", peers=(), root=None:
        rs.ensure_relations(sku, stem, peers, rel_root))
    monkeypatch.setattr(
        room, "save_relations",
        lambda data, root=None: rs.save_relations(data, rel_root))

    cfg = {"relation": {"enabled": True},
           "memory_autowrite": {"enabled": True},
           "entertainment": {}, "skus": {}}
    a = {"name": "蜜蜜", "key": "a", "sku": "a", "stem": "", "cfg": cfg}
    b = {"name": "白厄", "key": "b", "sku": "b", "stem": "", "cfg": cfg}
    worker = room.EntertainmentWorker([a, b], "聊聊桌游", 1, voice=False)
    slots = [
        {"t": 1, "speaker": "a", "target": "b", "act": "support",
         "stance": "agree", "topic": "桌游", "say": "白厄这个玩法不错。"},
        {"t": 2, "speaker": "b", "target": "a", "act": "conflict",
         "stance": "disagree", "topic": "桌游", "say": "才不是，你根本不会。"},
    ]
    monkeypatch.setattr(room.memory_writer, "load_slots",
                        lambda *a, **k: slots)
    worker._write_impressions()

    data_a = rs.load_relations("a", "", rel_root)
    imp_a = rs.impression_of(data_a, "b")
    assert "白厄" in imp_a and "才不是" in imp_a
    assert "顶过嘴" in imp_a
    data_b = rs.load_relations("b", "", rel_root)
    imp_b = rs.impression_of(data_b, "a")
    assert "蜜蜜" in imp_b and "玩法不错" in imp_b

    peer = worker._peer_context(b, a)
    assert "[peer] 对蜜蜜：2 心" in peer
    assert "[impression] 对蜜蜜的现有印象：" in peer
    assert imp_b in peer
    assert "a::" not in peer and "a--" not in peer


def test_entertainment_runner_injects_peer_impression(tmp_path, monkeypatch):
    """第二位发言时，提问里要带上一位的真实名、心数与印象。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room
    import relation_store as rs

    rel_root = tmp_path / "relations"
    monkeypatch.setattr(
        room, "ensure_relations",
        lambda sku, stem="", peers=(), root=None:
        rs.ensure_relations(sku, stem, peers, rel_root))
    monkeypatch.setattr(
        room, "save_relations",
        lambda data, root=None: rs.save_relations(data, rel_root))
    monkeypatch.setattr(room, "context_blocks", lambda *a, **k: ("", ""))
    monkeypatch.setattr(room, "mutual_exposure_block", lambda *a, **k: "")
    monkeypatch.setattr(room, "guard_reply", lambda text, *a, **k: text)
    monkeypatch.setattr(room, "load_lore", lambda *a, **k: [])
    monkeypatch.setattr(room, "record_usage", lambda *a, **k: None)
    monkeypatch.setattr(room.memory_writer, "auto_write_enabled",
                        lambda *a, **k: False)

    for sku, peer, text in (("a", "b", "上次说过玩法。"),
                            ("b", "a", "上次聊得不错。")):
        data = rs.ensure_relations(sku, "", [(peer, "")], rel_root)
        rs.set_impression(data, peer, text)
        rs.save_relations(data, rel_root)

    seen = []

    def fake_stream(cfg, system, messages, **kwargs):
        seen.append((kwargs.get("sku"),
                     str((messages or [{}])[0].get("content") or "")))
        return iter(["这个玩法不错。"])

    monkeypatch.setattr(room, "stream_chat", fake_stream)
    cfg = {"relation": {"enabled": True},
           "memory_autowrite": {"enabled": False},
           "entertainment": {}, "skus": {}}
    a = {"name": "蜜蜜", "key": "a", "sku": "a", "stem": "", "cfg": dict(cfg)}
    b = {"name": "白厄", "key": "b", "sku": "b", "stem": "", "cfg": dict(cfg)}
    worker = room.EntertainmentWorker([a, b], "聊聊桌游", 1, voice=False)
    worker.run()
    app.processEvents()

    by_sku = {}
    for sku, content in seen:
        if "主持人" in content:
            continue
        by_sku.setdefault(sku, []).append(content)
    first = "\n".join(by_sku.get("a") or [])
    second = "\n".join(by_sku.get("b") or [])
    assert "[peer] 对白厄：2 心" in first
    assert "上次说过玩法" in first
    assert "[peer] 对蜜蜜：2 心" in second
    assert "上次聊得不错" in second
    assert "::" not in first and "--" not in first


def test_memory_window_raw_rows_carry_affinity_badge(tmp_path, monkeypatch):
    """对话原文把每轮好感变化交给右侧徽标，不再塞进正文。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    monkeypatch.setattr(memory_ui, "relation_path",
                        lambda *a, **k: tmp_path / "demo__idle.json")
    monkeypatch.setattr(memory_ui, "raw_records", lambda *a, **k: [
        {"at": "2025-01-01T10:00:00", "user": "嗨", "reply": "嗯",
         "affinity": 1},
        {"at": "2025-01-01T10:01:00", "user": "哼", "reply": "……",
         "affinity": -1},
        {"at": "2025-01-01T10:02:00", "user": "旧", "reply": "记录"},
    ])
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        rows = [win.list_items.item(i) for i in range(3)]
        assert rows[0].data(memory_ui.DELTA_ROLE) == 1
        assert rows[1].data(memory_ui.DELTA_ROLE) == -1
        assert rows[2].data(memory_ui.DELTA_ROLE) == 0
        assert "好感" not in rows[0].text()
    finally:
        win.close()


def test_memory_window_reset_wipes_bottom_layer(tmp_path, monkeypatch):
    """重置要真的删到底层：记忆、原文、摘要、待蒸馏、关系、纪元、聊天记录。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    _no_user_config(monkeypatch)
    monkeypatch.setattr(memory_ui, "load_memory", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "list_episode_files", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_episodes", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "raw_records", lambda *a, **k: [])
    monkeypatch.setattr(memory_ui, "load_relations",
                        lambda *a, **k: {"hearts": {}, "familiarity": {},
                                         "sources": {}, "known_lore": []})
    rel = tmp_path / "demo__idle.json"
    rel.write_text("{}", encoding="utf-8")
    tier = tmp_path / "demo__idle.tier"
    tier.write_text('{"epoch": 3}', encoding="utf-8")
    monkeypatch.setattr(memory_ui, "relation_path", lambda *a, **k: rel)
    monkeypatch.setattr(memory_ui, "epoch_path", lambda *a, **k: tier)
    calls = {}

    def save_pending(rest, *a, **k):
        calls["pending"] = rest
        return True

    monkeypatch.setattr(memory_ui, "clear_memory",
                        lambda key: calls.setdefault("memory", key) or True)
    monkeypatch.setattr(memory_ui, "clear_episodes",
                        lambda sku, stem: calls.setdefault(
                            "episodes", (sku, stem)) and 0)
    monkeypatch.setattr(memory_ui, "clear_raw",
                        lambda scope: calls.setdefault("raw", scope) and 0)
    monkeypatch.setattr(memory_ui, "load_pending", lambda *a, **k: [
        {"scope": "demo__idle", "text": "x"}, {"scope": "other", "text": "y"}])
    monkeypatch.setattr(memory_ui, "rewrite_pending", save_pending)
    monkeypatch.setattr(memory_ui, "clear_history",
                        lambda key: calls.setdefault("history", key) or True)

    class _MB:
        StandardButton = memory_ui.QMessageBox.StandardButton

        @staticmethod
        def warning(*a, **k):
            return _MB.StandardButton.Yes

    monkeypatch.setattr(memory_ui, "QMessageBox", _MB)
    win = memory_ui.MemoryWindow(None, skus=["demo--idle"], current="demo--idle")
    try:
        win._reset()
        assert calls["memory"] == "demo--idle"
        assert calls["episodes"] == ("demo", "idle")
        assert calls["raw"] == "demo__idle"
        assert calls["history"] == "demo--idle"
        assert calls["pending"] == [{"scope": "other", "text": "y"}]
        assert not rel.exists()
        assert not tier.exists()
        assert "已重置" in win.status.text()
        assert "无法找回" in win.status.text()
    finally:
        win.close()


def test_entertainment_failure_is_visible(monkeypatch):
    """接口失败不能静默结束：聊天区要看到哪一席、因为什么失败。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {}, "skus": {}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    dlg = room.EntertainmentRoomDialog()
    try:
        dlg._on_reply({"round": 1, "agent": "蜜蜜", "text": "",
                       "error": True,
                       "error_msg": "HTTP Error 401: Unauthorized"})
        shown = dlg.chat.toPlainText()
        assert "蜜蜜 发言失败" in shown
        assert "401" in shown
        dlg._on_failed("HTTP Error 401: Unauthorized")
        assert "失败：HTTP Error 401" in dlg.chat.toPlainText()
    finally:
        dlg.close()


def test_entertainment_worker_emits_error_reply_on_api_failure(monkeypatch):
    """接口 401 时 worker 仍要发错误回执，结束结果要带上失败条数。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    def boom(*a, **k):
        raise RuntimeError("HTTP Error 401: Unauthorized")

    monkeypatch.setattr(room, "stream_chat", boom)
    monkeypatch.setattr(room, "record_usage", lambda *a, **k: None)
    monkeypatch.setattr(room, "relation_enabled", lambda *a, **k: False)
    monkeypatch.setattr(room.memory_writer, "auto_write_enabled",
                        lambda *a, **k: False)
    monkeypatch.setattr(room, "context_blocks", lambda *a, **k: ("", ""))
    monkeypatch.setattr(room, "mutual_exposure_block", lambda *a, **k: "")

    base = {"entertainment": {}, "skus": {}}
    agents = [
        {"name": "蜜蜜", "cfg": dict(base),
         "sku": "custom_imported", "stem": "54cdd2fe"},
        {"name": "努努斯", "cfg": dict(base),
         "sku": "custom", "stem": "3513dbf3"},
    ]
    worker = room.EntertainmentWorker(agents, "聊聊今天", 2, voice=False)
    replies, done = [], []
    worker.reply.connect(replies.append)
    worker.done.connect(done.append)
    worker.run()                       # 同步执行，直接检查信号与统计
    app.processEvents()                # 回执由播放线程发出，排队后在这里取出

    assert replies, "失败也要逐席回执，不能静默"
    assert all(r.get("error") for r in replies)
    assert "401" in replies[0]["error_msg"]
    assert done and done[0]["errors"] == len(replies)
    assert done[0]["rounds"], "轮次仍按既有语义跑完"


def test_entertainment_seat_disables_json_mode(monkeypatch):
    """讨论是纯文本：席位配置必须显式关掉 json_mode，避免服务端 400。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    class _Sig:
        def connect(self, *a, **k):
            pass

    class FakeWorker:
        def __init__(self, agents, *a, **k):
            made["agents"] = agents
            self.step = self.reply = self.done = self.failed = _Sig()
            self.speech = _Sig()
            self.finished = _Sig()

        def start(self):
            pass

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {"scene": "duo"},
                                 "skus": {}, "chat": {"json_mode": "object"}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    seen = {}

    def fake_role(cfg, role):
        seen.update(role.get("chat") or {})
        return cfg

    monkeypatch.setattr(room, "role_config", fake_role)
    made = {}
    monkeypatch.setattr(room, "EntertainmentWorker", FakeWorker)
    dlg = room.EntertainmentRoomDialog()
    try:
        dlg._seats = [
            {"sku": "custom_imported", "stem": "s1", "key": "k1",
             "name": "蜜蜜"},
            {"sku": "custom", "stem": "s2", "key": "k2",
             "name": "努努斯"},
        ]
        dlg.ed_question.setPlainText("你们谁更可爱？")
        dlg._start()
        assert seen.get("json_mode") == "off"
        assert made.get("agents"), "应当照常创建席位"
    finally:
        dlg.close()


def test_entertainment_room_has_no_enable_switch(monkeypatch):
    """娱乐讨论默认可用：不再有「启用娱乐讨论」勾选框或关闭拦截。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room
    from PyQt6.QtWidgets import QCheckBox

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {}, "skus": {}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    dlg = room.EntertainmentRoomDialog()
    try:
        labels = {box.text() for box in dlg.findChildren(QCheckBox)}
        assert "启用娱乐讨论" not in labels
        assert not hasattr(dlg, "chk_enabled")
        assert not hasattr(dlg, "enabled")
    finally:
        dlg.close()


def test_ai_child_dialogs_are_non_modal():
    """skill / 路由窗不得用 exec() 把 launch.py 主窗口锁死。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import ui_app
    from PyQt6.QtWidgets import QDialog

    class _Owner:
        def _refresh_status(self):
            pass

    made = []

    def factory(_parent):
        dlg = QDialog()
        made.append(dlg)
        return dlg

    owner = _Owner()
    ui_app.AIPanelDialog._show_child_dialog(owner, "_probe", factory)
    dlg = made[0]
    assert dlg.isModal() is False
    assert dlg.isVisible() is True
    # 重复点击只复用同一个窗，不叠出多个
    ui_app.AIPanelDialog._show_child_dialog(owner, "_probe", factory)
    assert len(made) == 1
    dlg.close()


def test_seat_picker_shows_pet_space_api_and_voice():
    """选席位时直接看到桌宠空间已绑定的接口 / 音色，不再二次配置。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    pool = [
        {"sku": "demo", "stem": "idle", "key": "demo::idle", "name": "蜜蜜",
         "card": {"speaker_id": "Aiden"},
         "chat": {"base_url": "https://x", "model": "m"},
         "api_name": "DeepSeek", "reason": ""},
        {"sku": "plain", "stem": "a", "key": "plain::a", "name": "小白",
         "card": None, "chat": {}, "api_name": "未接入 API",
         "reason": "未接入 API"},
    ]
    dlg = room.SeatPickerDialog(pool, 1, [], voice=True)
    try:
        texts = [dlg.list_pool.item(i).text()
                 for i in range(dlg.list_pool.count())]
        assert "接口：DeepSeek" in texts[0]
        assert "音色：Aiden" in texts[0]
        assert "接口：跟随全局" in texts[1]
        assert "音色：无音档" in texts[1]
    finally:
        dlg.close()


def test_seat_menu_reads_pet_space_config(monkeypatch):
    """点头像只留音量 / 静音 / 试听；接口与音色只读展示，不再重复选择。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room
    import model_profiles

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    monkeypatch.setattr(room.tts_adapter.QwenTTSPlayer, "available",
                        staticmethod(lambda: False))
    monkeypatch.setattr(
        chat_contract, "pet_chat_override",
        lambda cfg, sku, stem: {"base_url": "https://x",
                                "model": "deepseek-chat"})
    monkeypatch.setattr(model_profiles, "load_profiles", lambda: {
        "DeepSeek": {"base_url": "https://x", "model": "deepseek-chat"}})

    dlg = room.EntertainmentRoomDialog(None)
    seen = []

    def fake_exec(self, *a, **k):
        seen.extend(act.text() for act in self.actions())
        return None

    monkeypatch.setattr(room.QMenu, "exec", fake_exec)
    try:
        dlg._seats = [{"sku": "demo", "stem": "idle", "key": "demo::idle",
                       "name": "蜜蜜", "card": {"speaker_id": "Aiden"}}]
        dlg._edit_seat(0)
    finally:
        dlg.close()

    assert not any("接口 / 模型" in text for text in seen)
    assert not any(text.startswith("音色…") for text in seen)
    info = [text for text in seen if text.startswith("接口：")]
    assert info and "DeepSeek" in info[0] and "Aiden" in info[0]
    assert "在桌宠空间修改" in info[0]
    assert "静音（只显示文本）" in seen
    assert "试听一句" in seen


def test_manifest_pet_matches_voice_card_with_pet_suffix(monkeypatch):
    """形象 stem 带 _pet 后缀时，仍要匹配到已保存的专属音档。"""
    import entertainment_room_ui as room
    import meeting_room_ui
    import voice_card

    hash32 = "54cdd2fe2fd00727816a3f877c083105"
    monkeypatch.setattr(meeting_room_ui, "load_pets", lambda: [{
        "sku": "custom_imported", "stem": f"{hash32}_pet", "name": "蜜蜜",
        "png": "", "chat": {}, "api_name": "", "eligible": True,
        "reason": ""}])
    card = {"sku": "custom_imported", "stem": hash32,
            "speaker_id": "Ryan"}
    cards = {voice_card.card_key(card): card}

    pets = room._manifest_pets({}, cards)

    assert pets[0]["card"] is card
    assert pets[0]["key"] == f"custom_imported::{hash32}_pet"


def test_entertainment_reply_text_follows_speech_progress(monkeypatch):
    """文字按音频时长逐字出现；未播完的部分由最终回执补齐且不重复。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {}, "skus": {}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    dlg = room.EntertainmentRoomDialog()
    try:
        dlg._on_speech({"round": 1, "agent": "蜜蜜", "index": 0,
                        "total": 1, "text": "你好呀。今天不错。",
                        "duration": 2.0})
        assert "你好呀。" not in dlg.chat.toPlainText()   # 刚开口，还没打到
        live = dlg._live_bubble
        assert live is not None and live["pos"] == 0

        live["started"] -= 1.0        # 模拟播到一半
        dlg._tick_live_text()
        mid = dlg.chat.toPlainText()
        assert "你好呀。" in mid
        assert "今天不错。" not in mid   # 没播到的句子不能提前出现

        dlg._on_reply({"round": 1, "agent": "蜜蜜",
                       "text": "你好呀。今天不错。", "error": False,
                       "playback": "completed"})
        shown = dlg.chat.toPlainText()
        assert shown.count("你好呀。") == 1
        assert shown.count("今天不错。") == 1
        assert "DP_LIVE" not in shown

        # 播放中途停下：最终回执把剩下没播的句子补上，同样只出现一次
        dlg._on_speech({"round": 2, "agent": "努努斯", "index": 0,
                        "total": 1, "text": "先听到这句。剩下这句没播。",
                        "duration": 3.0})
        dlg._on_reply({"round": 2, "agent": "努努斯",
                       "text": "先听到这句。剩下这句没播。", "error": False,
                       "playback": "cancelled"})
        shown = dlg.chat.toPlainText()
        assert shown.count("先听到这句。") == 1
        assert shown.count("剩下这句没播。") == 1
        assert "已停止" in shown
        assert "DP_LIVE" not in shown
    finally:
        dlg.close()


class _FakeGate:
    def begin(self, sku, duration=0.0):
        return ("token", sku)

    def on_mark(self):
        pass

    def complete(self, token):
        pass

    def cancel(self):
        pass

    def wait(self):
        return "completed"


class _FakePlayer:
    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.plays = 0
        self.done = False

    def play(self, text, sku, token=None, on_mark=None, on_chunk=None,
             on_done=None, on_error=None):
        import time
        if on_chunk:
            on_chunk(0, text, 1, 0.01)
        time.sleep(self.delay)
        self.plays += 1
        self.done = True
        if on_done:
            on_done()
        return True


def _worker_agent(name, key):
    return {"name": name, "key": key, "sku": key, "stem": "",
            "cfg": {"entertainment": {}, "skus": {}}}


def test_entertainment_prefetch_limited_to_half_round():
    """最多提前半轮：播放中的那条 + 最多再提前 1 条，第三条必须等。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import threading
    import entertainment_room_ui as room

    a, b = _worker_agent("蜜蜜", "a"), _worker_agent("努努斯", "b")
    worker = room.EntertainmentWorker([a, b], "聊聊今天", 1)
    assert worker.play_window == 1
    assert worker._acquire_slot() is True   # 正在播的那条
    assert worker._acquire_slot() is True   # 提前生成的下半轮

    result = []
    thread = threading.Thread(
        target=lambda: result.append(worker._acquire_slot()), daemon=True)
    thread.start()
    thread.join(0.3)
    assert thread.is_alive() and result == [], "第三条要等第一条播完，不能整场先跑完"

    worker._release_pending()         # 模拟第一条播完
    thread.join(1.0)
    assert result == [True]
    worker._release_pending()
    worker._release_pending()


def test_entertainment_prewarms_next_queued_line():
    """当前条开播时，把队首下一条交给播放器预热，说完可直接接上。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import time
    import entertainment_room_ui as room

    a, b = _worker_agent("蜜蜜", "a"), _worker_agent("努努斯", "b")
    player = _FakePlayer()
    calls = []
    player.prewarm = calls.append
    worker = room.EntertainmentWorker([a, b], "聊聊今天", 1)
    worker.players = {"a": player, "b": player}
    worker._play_q.put((b, "下一句。", 1))

    worker._prewarm_next()
    deadline = time.time() + 2.0
    while not calls and time.time() < deadline:
        time.sleep(0.01)
    assert calls == ["下一句。"]


def test_entertainment_next_seat_starts_before_playback_ends(monkeypatch):
    """当前席还在播时下一席已开始生成；回执仍按语音顺序、播完才出现。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from PyQt6.QtCore import Qt
    import entertainment_room_ui as room

    monkeypatch.setattr(room, "stream_chat",
                        lambda *a, **k: iter(["好的。"]))
    monkeypatch.setattr(room, "guard_reply", lambda text, *a, **k: text)
    monkeypatch.setattr(room, "context_blocks", lambda *a, **k: ("", ""))
    monkeypatch.setattr(room, "mutual_exposure_block", lambda *a, **k: "")
    monkeypatch.setattr(room, "relation_enabled", lambda *a, **k: False)
    monkeypatch.setattr(room.memory_writer, "auto_write_enabled",
                        lambda *a, **k: False)
    monkeypatch.setattr(room, "record_usage", lambda *a, **k: None)

    player = _FakePlayer(delay=0.2)
    a, b = _worker_agent("蜜蜜", "a"), _worker_agent("努努斯", "b")
    seen = []

    def fake_discuss(question, agents, runner, **kwargs):
        for i in range(3):
            runner(f"第{i}次")
            seen.append(player.done)
        return {"rounds": [], "transcript": []}

    monkeypatch.setattr(room, "discuss", fake_discuss)
    worker = room.EntertainmentWorker(
        [a, b], "聊聊今天", 2, voice=True, gate=_FakeGate(),
        players={"a": player, "b": player})
    worker._host_summary = lambda result: ""
    replies = []
    worker.reply.connect(replies.append, Qt.ConnectionType.DirectConnection)
    worker.run()

    assert seen[0] is False, "runner 不能等这一段播完才返回"
    assert player.plays == 3
    assert [r["agent"] for r in replies] == ["蜜蜜", "努努斯", "蜜蜜"]
    assert all(r["playback"] == "completed" for r in replies)


def test_entertainment_host_summary_is_spoken_after_playback(monkeypatch):
    """散会后主持收尾也走播放线程，最后一条出声并标记已说。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from PyQt6.QtCore import Qt
    import entertainment_room_ui as room

    monkeypatch.setattr(room, "stream_chat",
                        lambda *a, **k: iter(["好的。"]))
    monkeypatch.setattr(room, "guard_reply", lambda text, *a, **k: text)
    monkeypatch.setattr(room, "context_blocks", lambda *a, **k: ("", ""))
    monkeypatch.setattr(room, "mutual_exposure_block", lambda *a, **k: "")
    monkeypatch.setattr(room, "relation_enabled", lambda *a, **k: False)
    monkeypatch.setattr(room.memory_writer, "auto_write_enabled",
                        lambda *a, **k: False)
    monkeypatch.setattr(room, "record_usage", lambda *a, **k: None)

    player = _FakePlayer()
    a, b = _worker_agent("蜜蜜", "a"), _worker_agent("努努斯", "b")
    speaks = []

    def fake_discuss(question, agents, runner, **kwargs):
        runner("第1次")
        runner("第2次")
        return {"rounds": [{"round": 1,
                            "replies": [{"agent": "蜜蜜", "text": "好的。"}]}],
                "transcript": [], "errors": 0}

    monkeypatch.setattr(room, "discuss", fake_discuss)
    worker = room.EntertainmentWorker(
        [a, b], "聊聊今天", 1, voice=True, gate=_FakeGate(),
        players={"a": player, "b": player})
    worker._host_summary = lambda result: "今天就聊到这里。"
    worker.speech.connect(speaks.append, Qt.ConnectionType.DirectConnection)
    done = []
    worker.done.connect(done.append, Qt.ConnectionType.DirectConnection)
    worker.run()

    assert speaks[-1]["round"] == 0
    assert speaks[-1]["text"] == "今天就聊到这里。"
    assert speaks[-1]["stopped"] is False
    assert speaks[-1]["errors"] == 0
    assert done[0]["host_summary"] == "今天就聊到这里。"
    assert done[0]["host_summary_spoken"] is True
    assert player.plays == 3            # 两条发言 + 主持收尾


def test_entertainment_distill_runs_off_generation_thread(monkeypatch):
    """自动记忆蒸馏多调一次模型，必须放后台，不能卡在生成线程里。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import threading
    import time
    import entertainment_room_ui as room

    gate = threading.Event()
    seen = {}

    def fake_distill(session_id, ids, call, need=0, **kwargs):
        seen["thread"] = threading.current_thread().name
        seen["names"] = kwargs.get("names")
        gate.wait(2.0)

    monkeypatch.setattr(room.memory_writer, "distill_meeting",
                        fake_distill)
    a, b = _worker_agent("蜜蜜", "a"), _worker_agent("努努斯", "b")
    worker = room.EntertainmentWorker([a, b], "聊聊今天", 1)
    worker._distill = lambda agent, prompt: "x"

    start = time.time()
    worker._queue_distill(a, 5)
    assert time.time() - start < 0.5, "蒸馏不能挡在生成线程里"
    deadline = time.time() + 2.0
    while "thread" not in seen and time.time() < deadline:
        time.sleep(0.01)
    assert seen.get("thread", "").startswith("entertainment-distill")
    gate.set()


def test_entertainment_done_does_not_repeat_spoken_summary(monkeypatch):
    """收尾已随语音逐字显示时，done 不再补一个重复文本气泡。"""
    app = QApplication.instance() or QApplication([])  # noqa: F841
    import entertainment_room_ui as room

    monkeypatch.setattr(room, "load_agent_config",
                        lambda: {"entertainment": {}, "skus": {}})
    monkeypatch.setattr(room, "build_pool", lambda *a, **k: [])
    monkeypatch.setattr(room, "load_relations", lambda *a, **k: {})
    monkeypatch.setattr(room, "save_session", lambda *a, **k: None)
    dlg = room.EntertainmentRoomDialog()
    try:
        calls = []
        monkeypatch.setattr(dlg, "_chat_bubble",
                            lambda *a, **k: calls.append(a))
        monkeypatch.setattr(dlg, "_finish_live_bubble",
                            lambda *a, **k: True)
        dlg._seats = [{"name": "蜜蜜"}]
        dlg._on_done({"rounds": [], "stopped": False, "errors": 0,
                      "host_summary": "收尾。", "host_summary_spoken": True},
                     "话题", [], True)
        assert calls == []                    # 已显示过，不再补气泡
        assert "已结束" in dlg.chat.toPlainText()
    finally:
        dlg.close()
