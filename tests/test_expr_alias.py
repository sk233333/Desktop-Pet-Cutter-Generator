"""AUTH-03：表情别名表只做映射，不新增 STATES。

全部 Qt-free；只 import 纯 Python 模块。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import ai_motion_contract as amc                            # noqa: E402
import expr_alias                                           # noqa: E402
from expr_state import STATES                               # noqa: E402

SAMPLE = {"happy": "joy", "tired": "sleepy", "mad": "angry",
          "blue": "sad", "bashful": "shy"}


# ---------------------------------------------------------------- 映射
def test_alias_table_maps_to_existing_targets():
    table = expr_alias.dump_table()
    assert table == SAMPLE
    allowed_targets = set(STATES) | set(amc.EXPRESSION_STATES)
    assert set(table.values()) <= allowed_targets


def test_alias_names_collide_with_nothing():
    names = set(expr_alias.known_aliases())
    assert names.isdisjoint(set(STATES))
    assert names.isdisjoint(set(amc.EXPRESSION_STATES))


def test_alias_table_is_read_only():
    import pytest
    with pytest.raises(TypeError):
        expr_alias.ALIASES["happy"] = "sad"       # type: ignore[index]


# ---------------------------------------------------------------- normalize
def test_normalize_strips_and_lowercases():
    assert expr_alias.normalize("  Happy ") == "joy"
    assert expr_alias.normalize("BASHFUL") == "shy"
    assert expr_alias.normalize("mad") == "angry"


def test_normalize_unknown_returns_none():
    assert expr_alias.normalize("joy") is None          # 目标名不是别名
    assert expr_alias.normalize("normal") is None
    assert expr_alias.normalize("wink_l") is None
    assert expr_alias.normalize("") is None


def test_normalize_rejects_non_string():
    for bad in (None, 1, ["happy"], {"happy": "joy"}):
        assert expr_alias.normalize(bad) is None


# ---------------------------------------------------------------- helpers
def test_known_aliases_sorted_and_stable():
    got = expr_alias.known_aliases()
    assert got == tuple(sorted(got))
    assert got == expr_alias.known_aliases()
    assert set(got) == set(SAMPLE)


def test_resolve_respects_allowed():
    assert expr_alias.resolve("happy", {"joy", "sad"}) == "joy"
    assert expr_alias.resolve("Happy", ("joy",)) == "joy"
    assert expr_alias.resolve("happy", {"sad"}) is None


def test_resolve_empty_or_invalid_allowed_returns_none():
    assert expr_alias.resolve("happy", ()) is None
    assert expr_alias.resolve("happy", None) is None
    assert expr_alias.resolve("happy", "joy") is None


def test_resolve_unknown_or_non_string_returns_none():
    assert expr_alias.resolve("joy", {"joy"}) is None
    assert expr_alias.resolve(None, {"joy"}) is None


def test_dump_table_is_a_copy():
    first = expr_alias.dump_table()
    first["happy"] = "sad"
    assert expr_alias.dump_table()["happy"] == "joy"
    assert expr_alias.dump_table() is not expr_alias.dump_table()


# ---------------------------------------------------------------- 源码守卫
def test_module_source_does_not_register_states():
    src = (ROOT / "desktop_pet" / "expr_alias.py").read_text(encoding="utf-8")
    assert "STATES =" not in src
    assert "STATES=" not in src
