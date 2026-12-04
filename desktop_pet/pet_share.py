#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌宠分享包：把一只桌宠的素材（可选记忆 / 好感）打包成 zip，或从 zip 导入。

分享包结构（zip）：:

    desktop_pet_share.json     元信息：spec / version / sku / stem / label / 包含项
    assets/manifest.json       只含这一只桌宠的 manifest
    assets/<stem>.png ...      这一只的全部素材文件（webp / _preview / _eyes 等）
    memory/<sku>.json          长期记忆            ┐
    memory/<sku>__<stem>__*.json  对话片段 / 会议   ├ 仅勾选「记忆」时
    chat_history/<sku>--<stem>.json 聊天记录       ┘
    relations/<sku>__<stem>.json  好感 / 熟悉度     ← 仅勾选「好感」时

导入时如果同 SKU 已存在，会自动改成 ``<sku>_imported``、``_imported2`` …，
并把记忆 / 关系文件里的 sku、scope、目标键一起改写，保证 ``load_relations``
仍然能读到。
"""

from __future__ import annotations

import json
import re
import time
import zipfile
from pathlib import Path, PurePosixPath

SPEC = "desktop_pet_share"
VERSION = 1
META_NAME = "desktop_pet_share.json"

SKU_RE = re.compile(r"^[A-Za-z0-9_-]+$")
MAX_TOTAL = 512 * 1024 * 1024      # 解压后总大小上限，避免 zip 炸弹
MAX_FILES = 400

try:
    from . import user_data
except ImportError:
    import user_data

DEFAULT_OUT = user_data.assets_root()


def config_root() -> Path:
    return user_data.config_root()


def _valid(name) -> bool:
    return isinstance(name, str) and bool(SKU_RE.fullmatch(name))


def _scope(sku: str, stem: str) -> str:
    return f"{sku}__{stem}"


def _pet_key(sku: str, stem: str) -> str:
    return f"{sku}--{stem}"


def _asset_files(out_dir: Path, stem: str) -> list[Path]:
    """``<stem>.png`` / ``<stem>.webp`` / ``<stem>_preview.png`` / ``<stem>_eyes*.png``。"""
    files = []
    for p in sorted(out_dir.iterdir()):
        if not p.is_file() or p.name == "manifest.json":
            continue
        if p.name == f"{stem}.png" or p.name.startswith(f"{stem}.") or \
                p.name.startswith(f"{stem}_"):
            files.append(p)
    return files


def _pet_manifest(out_dir: Path, stem: str) -> tuple[dict, dict]:
    raw = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    items = [it for it in (raw.get("items") or [])
             if isinstance(it, dict) and str(it.get("stem") or "") == stem]
    if not items:
        raise ValueError(f"manifest 里找不到素材 {stem!r}")
    data = {k: v for k, v in raw.items() if k != "items"}
    data["items"] = items
    return data, items[0]


def _memory_files(sku: str, stem: str, root: Path) -> dict[str, Path]:
    """记忆部分：长期记忆 + 对话片段 + 聊天记录。"""
    out: dict[str, Path] = {}
    mem = root / "memory"
    p = mem / f"{sku}.json"
    if p.exists():
        out[f"memory/{p.name}"] = p
    for p in sorted(mem.glob(f"{_scope(sku, stem)}__*.json")):
        out[f"memory/{p.name}"] = p
    p = root / "chat_history" / f"{_pet_key(sku, stem)}.json"
    if p.exists():
        out[f"chat_history/{p.name}"] = p
    return out


def _relation_files(sku: str, stem: str, root: Path) -> dict[str, Path]:
    p = root / "relations" / f"{_scope(sku, stem)}.json"
    return {f"relations/{p.name}": p} if p.exists() else {}


def export_pet(out_dir, item: dict, dest, include_memory: bool = False,
               include_relation: bool = False, root=None) -> dict:
    """把一只桌宠写进 ``dest``（.zip）。返回摘要，失败抛 ValueError/OSError。"""
    out_dir = Path(out_dir)
    stem = str((item or {}).get("stem") or "")
    sku = out_dir.name
    if not _valid(sku) or not _valid(stem):
        raise ValueError("SKU / stem 不合法，无法分享")
    manifest, real_item = _pet_manifest(out_dir, stem)
    label = str(real_item.get("label") or stem)

    root = Path(root) if root else config_root()
    payload: dict[str, Path] = {}
    if include_memory:
        payload.update(_memory_files(sku, stem, root))
    if include_relation:
        payload.update(_relation_files(sku, stem, root))

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "spec": SPEC,
        "version": VERSION,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "sku": sku,
        "stem": stem,
        "label": label,
        "include_memory": bool(include_memory),
        "include_relation": bool(include_relation),
    }
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(META_NAME, json.dumps(meta, ensure_ascii=False, indent=2))
        z.writestr("assets/manifest.json",
                   json.dumps(manifest, ensure_ascii=False, indent=2))
        for p in _asset_files(out_dir, stem):
            z.write(p, f"assets/{p.name}")
        for arc, p in payload.items():
            z.write(p, arc)
    return {"path": dest, "name": label, "sku": sku, "stem": stem,
            "files": len(_asset_files(out_dir, stem)) + len(payload) + 2,
            "memory": bool(include_memory), "relation": bool(include_relation),
            "bytes": dest.stat().st_size}


def _safe_member(name: str) -> bool:
    p = PurePosixPath(name)
    if p.is_absolute() or "\\" in name:
        return False
    if any(part in ("", ".", "..") for part in p.parts):
        return False
    return p.parts[0] in ("assets", "memory", "chat_history", "relations")


def _unique_sku(root: Path, wanted: str) -> str:
    if not (root / wanted).exists():
        return wanted
    base = f"{wanted}_imported"
    cand, i = base, 2
    while (root / cand).exists():
        cand = f"{base}{i}"
        i += 1
    return cand


def _rewrite(data, old_sku: str, new_sku: str, stem: str):
    """改写字记忆 / 关系文件里的 sku / scope / 目标键。"""
    if not isinstance(data, dict):
        return data
    old_scope, new_scope = _scope(old_sku, stem), _scope(new_sku, stem)
    old_key, new_key = _pet_key(old_sku, stem), _pet_key(new_sku, stem)
    old_target, new_target = f"{old_sku}::{stem}", f"{new_sku}::{stem}"
    sku = data.get("sku")
    if sku == old_key:
        data["sku"] = new_key
    elif sku == old_scope:
        data["sku"] = new_scope
    elif sku == old_sku:
        data["sku"] = new_sku
    if "stem" in data:
        data["stem"] = stem
    if "scope" in data:
        data["scope"] = new_scope
    for key in ("hearts", "familiarity", "affinity", "cooldown",
                "last_event_at", "sources"):
        block = data.get(key)
        if isinstance(block, dict):
            data[key] = {(new_target if k == old_target else k): v
                         for k, v in block.items()}
    return data


def import_pet(src_zip, out_root=None, root=None) -> tuple[Path, dict, dict]:
    """把分享包解到 ``assets/<sku>``，返回 (目录, manifest item, 摘要)。"""
    src = Path(src_zip)
    out_root = Path(out_root) if out_root else DEFAULT_OUT
    root = Path(root) if root else config_root()
    try:
        zf = zipfile.ZipFile(src)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"不是有效的分享包：{exc}") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES:
            raise ValueError("分享包文件过多，已拒绝")
        if sum(i.file_size for i in infos) > MAX_TOTAL:
            raise ValueError("分享包解压后过大，已拒绝")
        try:
            meta = json.loads(zf.read(META_NAME).decode("utf-8"))
        except (KeyError, ValueError, UnicodeDecodeError) as exc:
            raise ValueError("分享包缺少有效的元信息") from exc
        if not isinstance(meta, dict) or meta.get("spec") != SPEC:
            raise ValueError("不是本应用的桌宠分享包")
        old_sku = str(meta.get("sku") or "")
        stem = str(meta.get("stem") or "")
        if not _valid(old_sku) or not _valid(stem):
            raise ValueError("分享包里的 SKU / stem 不合法")
        for info in infos:
            if info.filename != META_NAME and not _safe_member(info.filename):
                raise ValueError(f"分享包含有非法路径：{info.filename}")

        new_sku = _unique_sku(out_root, old_sku)
        out_dir = out_root / new_sku
        out_dir.mkdir(parents=True, exist_ok=False)
        try:
            for info in infos:
                name = info.filename
                if name == META_NAME or info.is_dir():
                    continue
                if name == "assets/manifest.json":
                    data = json.loads(zf.read(info).decode("utf-8"))
                    # 目录名可能因重名改成了 <sku>_imported，manifest 里的 sku
                    # 必须跟着改，否则体检会报「目录名 / sku 不一致」
                    data["sku"] = new_sku
                    (out_dir / "manifest.json").write_text(
                        json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
                elif name.startswith("assets/"):
                    target = out_dir / PurePosixPath(name).name
                    target.write_bytes(zf.read(info))
                else:
                    raw = json.loads(zf.read(info).decode("utf-8"))
                    data = _rewrite(raw, old_sku, new_sku, stem)
                    if name == f"memory/{old_sku}.json":
                        rename = f"memory/{new_sku}.json"
                    else:
                        rename = (name.replace(f"{_pet_key(old_sku, stem)}",
                                               _pet_key(new_sku, stem))
                                      .replace(_scope(old_sku, stem),
                                               _scope(new_sku, stem)))
                    target = root / PurePosixPath(rename)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
                    try:
                        target.chmod(0o600)
                    except OSError:
                        pass
        except Exception:
            # 导入失败不留下半个目录
            for p in sorted(out_dir.rglob("*"), reverse=True):
                try:
                    p.unlink() if p.is_file() else p.rmdir()
                except OSError:
                    pass
            try:
                out_dir.rmdir()
            except OSError:
                pass
            raise

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    items = [it for it in (manifest.get("items") or [])
             if isinstance(it, dict) and str(it.get("stem") or "") == stem]
    if not items:
        raise ValueError("分享包里缺少这只桌宠的 manifest 条目")
    item = items[0]
    info = {"sku": new_sku, "stem": stem,
            "name": str(item.get("label") or stem),
            "memory": bool(meta.get("include_memory")),
            "relation": bool(meta.get("include_relation"))}
    return out_dir, item, info
