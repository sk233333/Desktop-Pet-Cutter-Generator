#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌宠分享包：导出 / 导入 / 记忆与好感可选 / 重名改名。"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

import pet_share
from relation_store import load_relations


def _make_pet(root: Path, sku="cat", stem="cat_01") -> Path:
    out = root / sku
    out.mkdir(parents=True)
    (out / f"{stem}.png").write_bytes(b"png")
    (out / f"{stem}.webp").write_bytes(b"webp")
    (out / f"{stem}_preview.png").write_bytes(b"preview")
    (out / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "items": [{"stem": stem, "label": "小猫", "group": 1},
                  {"stem": "other", "label": "别的", "group": 1}],
    }, ensure_ascii=False), encoding="utf-8")
    return out


def _make_memory(root: Path, sku="cat", stem="cat_01") -> None:
    scope = f"{sku}__{stem}"
    mem = root / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    (mem / f"{sku}.json").write_text(json.dumps(
        {"sku": sku, "entries": [{"text": "喜欢鱼"}]}, ensure_ascii=False),
        encoding="utf-8")
    (mem / f"{scope}__owner.json").write_text(json.dumps(
        {"scope": scope, "kind": "owner", "records": [{"text": "你好"}]},
        ensure_ascii=False), encoding="utf-8")
    chat = root / "chat_history"
    chat.mkdir(parents=True, exist_ok=True)
    (chat / f"{sku}--{stem}.json").write_text(json.dumps(
        {"sku": f"{sku}--{stem}", "turns": [{"role": "user", "text": "在吗"}]},
        ensure_ascii=False), encoding="utf-8")
    rel = root / "relations"
    rel.mkdir(parents=True, exist_ok=True)
    (rel / f"{scope}.json").write_text(json.dumps({
        "spec": "desktop_pet_relations",
        "sku": sku, "stem": stem,
        "hearts": {"owner": 3, f"{sku}::{stem}": 2},
        "affinity": {"owner": 72}, "familiarity": {"owner": 9},
    }, ensure_ascii=False), encoding="utf-8")


def test_export_import_without_memory(tmp_path):
    assets = tmp_path / "assets"
    out = _make_pet(assets)
    _make_memory(tmp_path / "cfg")
    zip_path = tmp_path / "share.zip"
    info = pet_share.export_pet(out, {"stem": "cat_01"}, zip_path,
                                root=tmp_path / "cfg")
    assert info["memory"] is False and info["relation"] is False

    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
    assert "desktop_pet_share.json" in names
    assert not any(n.startswith(("memory/", "relations/", "chat_history/"))
                   for n in names)

    dest_assets = tmp_path / "imported"
    new_out, item, info2 = pet_share.import_pet(
        zip_path, out_root=dest_assets, root=tmp_path / "cfg2")
    assert new_out.name == "cat"
    assert item["stem"] == "cat_01" and item["label"] == "小猫"
    manifest = json.loads((new_out / "manifest.json").read_text(encoding="utf-8"))
    assert [it["stem"] for it in manifest["items"]] == ["cat_01"]
    assert (new_out / "cat_01.png").read_bytes() == b"png"
    assert not (tmp_path / "cfg2" / "memory" / "cat.json").exists()
    assert info2["name"] == "小猫"


def test_export_import_with_memory_and_relation(tmp_path):
    assets = tmp_path / "assets"
    out = _make_pet(assets)
    cfg = tmp_path / "cfg"
    _make_memory(cfg)
    zip_path = tmp_path / "share.zip"
    pet_share.export_pet(out, {"stem": "cat_01"}, zip_path,
                         include_memory=True, include_relation=True, root=cfg)

    dest = tmp_path / "dest"
    new_cfg = tmp_path / "cfg2"
    new_out, _item, info = pet_share.import_pet(
        zip_path, out_root=dest, root=new_cfg)
    sku, stem = new_out.name, "cat_01"
    assert info["memory"] is True and info["relation"] is True

    mem = json.loads((new_cfg / "memory" / f"{sku}.json").read_text(encoding="utf-8"))
    assert mem["sku"] == sku
    ep = json.loads((new_cfg / "memory" / f"{sku}__{stem}__owner.json")
                    .read_text(encoding="utf-8"))
    assert ep["scope"] == f"{sku}__{stem}"
    chat = json.loads((new_cfg / "chat_history" / f"{sku}--{stem}.json")
                      .read_text(encoding="utf-8"))
    assert chat["sku"] == f"{sku}--{stem}"

    rel = load_relations(sku, stem, root=new_cfg / "relations")
    assert rel["hearts"]["owner"] == 3
    assert rel["affinity"]["owner"] == 72


def test_import_collision_renames_and_remaps(tmp_path):
    assets = tmp_path / "assets"
    out = _make_pet(assets)
    cfg = tmp_path / "cfg"
    _make_memory(cfg)
    zip_path = tmp_path / "share.zip"
    pet_share.export_pet(out, {"stem": "cat_01"}, zip_path,
                         include_memory=True, include_relation=True, root=cfg)

    dest = tmp_path / "dest"
    new_cfg = tmp_path / "cfg2"
    first, _i, _n = pet_share.import_pet(zip_path, out_root=dest, root=new_cfg)
    second, _i2, _n2 = pet_share.import_pet(zip_path, out_root=dest, root=new_cfg)
    assert first.name == "cat"
    assert second.name == "cat_imported"

    rel = load_relations(second.name, "cat_01", root=new_cfg / "relations")
    assert rel["sku"] == second.name
    assert rel["hearts"]["owner"] == 3
    assert rel["hearts"][f"{second.name}::cat_01"] == 2


def test_import_rejects_unsafe_path(tmp_path):
    zip_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("desktop_pet_share.json", json.dumps({
            "spec": pet_share.SPEC, "version": 1,
            "sku": "cat", "stem": "cat_01", "label": "x"}))
        z.writestr("../evil.json", "{}")
    with pytest.raises(ValueError):
        pet_share.import_pet(zip_path, out_root=tmp_path / "a",
                             root=tmp_path / "c")
    assert not (tmp_path / "a").exists()


def test_default_output_follows_user_data_dir():
    import pet_share
    import user_data
    assert pet_share.DEFAULT_OUT == user_data.assets_root()
    assert pet_share.config_root() == user_data.config_root()
