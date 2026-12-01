"""文档抽取：纯文本 / .docx、截断、错误分支与会议接线（全部 Qt-free）。"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "desktop_pet") not in sys.path:
    sys.path.insert(0, str(ROOT / "desktop_pet"))

import doc_reader as dr  # noqa: E402


def test_text_decode_utf8_and_gbk(tmp_path):
    utf8 = tmp_path / "a.md"
    utf8.write_bytes("# 标题\n正文".encode("utf-8"))
    got = dr.read_document(utf8)
    assert got["text"] == "# 标题\n正文"
    assert got["chars"] == len(got["text"]) and got["truncated"] is False

    gbk = tmp_path / "b.txt"
    gbk.write_bytes("中文编码".encode("gb18030"))
    assert dr.read_document(gbk)["text"] == "中文编码"


def test_docx_reads_paragraphs(tmp_path):
    path = tmp_path / "c.docx"
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
           'openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           '<w:p><w:r><w:t>第一段</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>第二</w:t></w:r><w:r><w:t>段</w:t></w:r></w:p>'
           '</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)
    got = dr.read_document(path)
    assert got["text"] == "第一段\n第二段"


def test_truncates_with_total(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("一二三四五六七八九十", encoding="utf-8")
    got = dr.read_document(path, limit=4)
    assert got["text"] == "一二三四"
    assert got["chars"] == 4 and got["total"] == 10
    assert got["truncated"] is True


def test_markdown_uses_expanded_default_limits(tmp_path):
    path = tmp_path / "long.markdown"
    path.write_bytes(b"x" * (6 * 1024 * 1024))
    got = dr.read_document(path)
    assert got["chars"] == 12_000
    assert got["truncated"] is True

    with path.open("wb") as stream:
        stream.truncate(10 * 1024 * 1024 + 1)
    with pytest.raises(dr.DocError, match="超过 10 MB"):
        dr.read_document(path)


def test_cleans_control_chars(tmp_path):
    path = tmp_path / "x.txt"
    path.write_bytes(b"a\x00b\r\nc\r\n\r\n\r\nd")
    assert dr.read_document(path)["text"] == "ab\nc\n\nd"


def test_errors_are_generic(tmp_path):
    with pytest.raises(dr.DocError):
        dr.read_document(tmp_path / "missing.txt")
    empty = tmp_path / "e.txt"
    empty.write_text("   \n", encoding="utf-8")
    with pytest.raises(dr.DocError):
        dr.read_document(empty)
    pdf = tmp_path / "p.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with pytest.raises(dr.DocError) as err:
        dr.read_document(pdf)
    assert "PDF" in str(err.value)
    doc = tmp_path / "o.doc"
    doc.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(dr.DocError):
        dr.read_document(doc)
    other = tmp_path / "z.zip"
    other.write_bytes(b"PK")
    with pytest.raises(dr.DocError):
        dr.read_document(other)
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(dr.DocError):
        dr.read_document(bad)


def test_size_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(dr, "MAX_BYTES", 4)
    path = tmp_path / "big.txt"
    path.write_text("12345", encoding="utf-8")
    with pytest.raises(dr.DocError):
        dr.read_document(path)


def test_reader_is_read_only_and_offline():
    source = (ROOT / "desktop_pet" / "doc_reader.py").read_text(
        encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "write_text",
                   "write_bytes", "open("):
        assert banned not in source


def test_excerpt_ranks_markdown_headings_and_keeps_source_order():
    text = ("## 会场安排\n签到后入座。\n\n"
            "## 预算审批\n财务周五确认。\n\n"
            "## 审批门槛\n超过五万元须会签。")
    got, matched = dr.select_document_excerpt(
        {"name": "a.md", "text": text}, "预算审批门槛是什么？")
    assert matched
    assert "会场安排" not in got
    assert got.index("财务周五确认。") < got.index("超过五万元须会签。")


def test_markdown_setext_and_fenced_code():
    text = "Intro\n```sh\n# Deployment\n```\n\nDeployment\n----------\nUse blue-green rollout."
    got, matched = dr.select_document_excerpt(
        {"name": "a.markdown", "text": text}, "deployment")
    assert matched
    assert got.split(dr._EXCERPT_SEPARATOR) == [
        "Intro\n```sh\n# Deployment\n```",
        "Deployment\n----------\nUse blue-green rollout.",
    ]


def test_excerpt_keeps_budget_and_can_find_text_late_in_long_section():
    sections = [f"## Rollout {i}\n" + "x" * 1_900 + "\nrollout detail"
                for i in range(4)]
    doc = {"name": "a.md", "text": "\n\n".join(sections)}
    got, matched = dr.select_document_excerpt(doc, "How does rollout work?")
    assert matched and "rollout detail" in got
    assert got.count(dr._EXCERPT_SEPARATOR) == 2
    assert len(got) <= dr.EXCERPT_LIMIT < len(doc["text"])


def test_excerpt_plain_text_and_no_match_fallback():
    doc = {"name": "a.txt", "text": "开头\n" + "x" * 1_600 + "\n缓存策略：先读内存。"}
    got, matched = dr.select_document_excerpt(doc, "缓存策略怎么定？")
    assert matched and "先读内存" in got and "开头" not in got
    got, matched = dr.select_document_excerpt(doc, "请问有什么？")
    assert not matched and got.startswith("开头") and "先读内存" not in got
    assert len(got) <= dr.EXCERPT_LIMIT


def test_meeting_room_wires_document_into_question():
    src = (ROOT / "desktop_pet" / "meeting_room_ui.py").read_text(
        encoding="utf-8")
    assert '"资料…"' in src
    assert "read_document(path)" in src
    assert "def _question_with_doc" in src
    assert "prompt_question = self._question_with_doc(question)" in src
    assert "agents, prompt_question" in src
    assert 'QCheckBox("发送全部已读取正文")' in src
    assert "select_document_excerpt(doc, question)" in src
    assert "search_query=question" in src
    # 历史 / 界面仍只存原始问题，不把整篇正文写进会议记录
    assert "self._last_question = question" in src
