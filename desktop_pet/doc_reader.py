#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地文档只读抽取：纯文本类 + .docx，供「办公桌开会」当参考资料。

边界：只读用户手动点选的文件；不联网、不写盘、不缓存；正文截断到
``DEFAULT_LIMIT`` 字。.docx 用标准库解包读 ``word/document.xml``，
不引入第三方解析库；PDF / 旧版 .doc 明确报「不支持」。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

DEFAULT_LIMIT = 12000
EXCERPT_LIMIT = 2400
_MAX_EXCERPTS = 3
_EXCERPT_SEPARATOR = "\n\n[另一个摘录]\n\n"
_CHUNK_LIMIT = (EXCERPT_LIMIT - (_MAX_EXCERPTS - 1) * len(_EXCERPT_SEPARATOR)) // _MAX_EXCERPTS
MAX_FILE_MB = 10
MAX_BYTES = MAX_FILE_MB * 1024 * 1024
TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".json", ".csv", ".tsv", ".log",
    ".py", ".js", ".ts", ".html", ".htm", ".xml", ".ini", ".cfg",
    ".yaml", ".yml", ".toml", ".rst",
}
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DocError(Exception):
    """给界面看的通用原因；不含路径与正文。"""


def _decode(raw: bytes) -> str:
    for codec in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            data = zf.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile, OSError):
        raise DocError("不是有效的 .docx 文件")
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise DocError("无法解析 .docx 正文")
    lines = []
    for para in root.iter(f"{_W}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{_W}tab":
                parts.append("\t")
            elif node.tag == f"{_W}br":
                parts.append("\n")
        lines.append("".join(parts))
    return "\n".join(lines)


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text
                   if ch in "\n\t" or ord(ch) >= 32)
    return re.sub(r"\n{3,}", "\n\n", text)


def read_document(path, limit: int = DEFAULT_LIMIT) -> dict:
    """读一个文件并返回 ``{name, text, chars, total, truncated}``。

    失败一律抛 ``DocError``；成功也不返回完整路径，避免把本机目录
    带进界面或日志。
    """
    p = Path(path)
    if not p.is_file():
        raise DocError("文件不存在")
    try:
        if p.stat().st_size > MAX_BYTES:
            raise DocError(f"文件超过 {MAX_FILE_MB} MB，请先裁剪")
    except OSError:
        raise DocError("无法读取文件")
    ext = p.suffix.lower()
    if ext == ".docx":
        text = _docx_text(p)
    elif ext in TEXT_EXTS:
        try:
            text = _decode(p.read_bytes())
        except OSError:
            raise DocError("无法读取文件")
    elif ext == ".pdf":
        raise DocError("PDF 暂不支持（未引入解析依赖），请先转成文本")
    elif ext == ".doc":
        raise DocError("旧版 .doc 不支持，请另存为 .docx")
    else:
        raise DocError(f"不支持的格式：{ext or '无扩展名'}")
    text = _clean(text).strip()
    if not text:
        raise DocError("没有可读文本")
    total = len(text)
    truncated = total > limit
    if truncated:
        text = text[:max(1, int(limit))].rstrip()
    return {"name": p.name, "text": text, "chars": len(text),
            "total": total, "truncated": truncated}


_ATX = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+|$)")
_SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_TERMS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
_STOP = set("a an and are about can for how in is of on or the to what which "
            "with 请问 帮我 我们 这个 这些 有什么 怎么 什么 如何 是否 关于 一下 "
            "分析 总结 讨论 资料 文档 内容".split())


def _markdown_sections(text: str):
    lines = text.splitlines(keepends=True)
    start = 0
    title = ""
    fence = ""
    for i, raw in enumerate(lines):
        line = raw.rstrip("\n")
        marker = _FENCE.match(line)
        if fence:
            if (marker and marker[1].startswith(fence)
                    and not marker[2].strip()):
                fence = ""
            continue
        if marker:
            fence = marker[1]
            continue
        heading = _ATX.match(line)
        if heading:
            boundary = i
            new_title = line[heading.end():].strip().rstrip("#").rstrip()
        elif (i > start and _SETEXT.fullmatch(line)
              and lines[i - 1].strip()
              and not (_ATX.match(lines[i - 1]) or _FENCE.match(lines[i - 1]))):
            boundary = i - 1
            new_title = lines[boundary].strip()
        else:
            continue
        if boundary > start:
            yield title, "".join(lines[start:boundary])
        start, title = boundary, new_title
    if lines:
        yield title, "".join(lines[start:])


def _chunks(text: str):
    text = text.strip()
    while len(text) > _CHUNK_LIMIT:
        stop = text.rfind("\n", _CHUNK_LIMIT // 2, _CHUNK_LIMIT + 1)
        stop = stop if stop >= 0 else _CHUNK_LIMIT
        yield text[:stop].rstrip()
        text = text[stop:].lstrip()
    if text:
        yield text


def _terms(text: str) -> set[str]:
    out = set()
    for word in _TERMS.findall(text.casefold()):
        if word.isascii() or len(word) == 1:
            out.add(word)
        else:
            for n in (2, 3):
                out.update(word[i:i + n] for i in range(len(word) - n + 1))
    return out - _STOP


def select_document_excerpt(doc: dict, question: str) -> tuple[str, bool]:
    """从已读取正文选原文。无命中时只给一小段开头，返回 False 标记。"""
    text = doc["text"]
    markdown = Path(doc["name"]).suffix.lower() in {".md", ".markdown"}
    sections = _markdown_sections(text) if markdown else [("", text)]
    query = _terms(question)
    candidates = []
    for title, body in sections:
        title_hits = len(query & _terms(title))
        for i, chunk in enumerate(_chunks(body)):
            body_hits = len(query & _terms(chunk))
            # 标题命中保留段首；长节的后续块须有正文命中才参与排序。
            score = body_hits + (2 * title_hits if i == 0 or body_hits else 0)
            candidates.append((score, chunk))
    if not candidates:
        return "", False
    ranked = sorted(range(len(candidates)), key=lambda i: -candidates[i][0])
    chosen = [i for i in ranked[:_MAX_EXCERPTS] if candidates[i][0]]
    if not chosen:
        return candidates[0][1], False
    # 按原文顺序拼接，并明确标出不连续的摘录。
    blocks = [candidates[i][1] for i in sorted(chosen)]
    return _EXCERPT_SEPARATOR.join(blocks), True
