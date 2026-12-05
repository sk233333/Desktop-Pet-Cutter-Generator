"""v0.5.2 B4：记忆印象层（四档表达 / GHOST / 语义去重 / 语义召回）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import memory_writer as mw                                  # noqa: E402

CFG = {"memory_autowrite": {"enabled": True}}


def _entry(text, **extra):
    item = {"text": text, "at": "2026-12-05T10:00:00",
            "importance": 4, "source": "observed"}
    item.update(extra)
    return item


def test_b4_trust_table_has_four_code_tiers():
    assert mw.TRUST_TIERS == ("exact", "fuzzy", "ghost", "none")
    exact = mw.trust_line("exact", "主人喜欢猫")
    fuzzy = mw.trust_line("fuzzy", "主人喜欢猫")
    ghost = mw.trust_line("ghost", "主人喜欢猫")
    none = mw.trust_line("none")
    assert "主人喜欢猫" in exact and "对方提过" in exact
    assert "好像聊过" in fuzzy and "记不太清" in fuzzy
    assert "印象里" in ghost and "主人喜欢猫" not in ghost
    assert "没记着" in none
    assert len({exact, fuzzy, ghost, none}) == 4
    assert mw.trust_line("unknown") == ""


def test_b4_exact_block_uses_trust_line_and_source_code(tmp_path):
    mw.save_episodes("pet", "", "owner", "",
                     [_entry("主人喜欢猫", source="user_explicit")], tmp_path)
    block = mw.recall_block(CFG, "pet", "", "主人喜欢什么", root=tmp_path)
    assert "tier: exact" in block
    assert "source: code" in block
    assert "对方提过：主人喜欢猫" in block


def test_b4_fuzzy_block_hides_detail_words(tmp_path):
    mw.save_episodes("pet", "", "owner", "",
                     [_entry("主人喜欢猫", epoch=0)], tmp_path)
    block = mw.recall_block(CFG, "pet", "", "主人喜欢什么", root=tmp_path)
    assert "tier: fuzzy" in block
    assert "好像聊过：主人喜欢猫" in block
    assert "具体细节记不太清了" in block
    assert "source: code" in block


def test_b4_ghost_does_not_leak_superseded_text(tmp_path):
    mw.save_episodes("pet", "", "owner", "",
                     [_entry("主人养过一只叫团子的猫", active=False,
                             superseded_by="主人现在不养猫了")], tmp_path)
    block = mw.recall_block(CFG, "pet", "", "主人养过的团子", root=tmp_path)
    assert "tier: ghost" in block
    assert "印象里确实有过这回事" in block
    assert "raw: none" in block
    assert "团子" not in block


def test_b4_none_only_on_memory_question(tmp_path):
    block = mw.recall_block(CFG, "pet", "", "你还记得我的生日吗", root=tmp_path)
    assert "tier: none" in block and "这事我没记着" in block
    assert mw.recall_block(CFG, "pet", "", "今天天气不错", root=tmp_path) == ""


def test_b4_semantic_similarity_handles_synonyms_but_keeps_negation():
    assert mw.similarity("我喜欢猫", "我喜爱猫咪") >= 0.92
    assert mw.similarity("我讨厌下雨", "我反感下雨") >= 0.92
    assert mw.similarity("我喜欢猫", "我不喜欢猫") < 0.92


def test_b4_semantic_dedup_replaces_bigram_only_match():
    entries = mw.merge_entries([], [_entry("主人喜欢猫")])
    merged = mw.merge_entries(entries, [_entry("主人喜爱猫咪")])
    assert len(merged) == 1


def test_b4_semantic_recall_finds_paraphrase(tmp_path):
    mw.save_episodes("pet", "", "owner", "",
                     [_entry("主人喜欢猫", source="user_explicit")], tmp_path)
    picked = mw.recall(mw.load_episodes("pet", "", "owner", "", tmp_path),
                       "主人喜爱猫咪", 1)
    assert picked and picked[0]["text"] == "主人喜欢猫"


def test_b4_episodes_recall_reaches_prompt_block(tmp_path):
    mw.save_episodes("pet", "", "owner", "",
                     [_entry("主人喜欢猫", source="user_explicit")], tmp_path)
    block = mw.recall_block(CFG, "pet", "", "主人喜爱猫咪", root=tmp_path)
    assert "主人喜欢猫" in block and "对方提过" in block


def test_b4_no_new_dependency_or_remote_embedding():
    src = (ROOT / "desktop_pet" / "memory_writer.py").read_text(encoding="utf-8")
    for banned in ("sentence_transformers", "openai.embeddings", "faiss",
                   "numpy", "requests"):
        assert banned not in src