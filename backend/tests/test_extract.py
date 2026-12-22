"""Module 5 unit tests: Markdown extraction and structure-preserving chunking (no DB, no network)."""
import io
import sys

import pytest
from docx import Document

from app.services import extract as extract_mod
from app.services.chunking import chunk_text
from app.services.extract import extract_text, markdown_table, strip_repeated_lines


def _docx_bytes() -> bytes:
    d = Document()
    d.add_heading("Skills", 1)
    d.add_paragraph("Intro para.")
    d.add_paragraph("Builds pipelines", style="List Bullet")
    t = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("Skill", "Experience"), ("Python", "5 years"), ("SQL", "8 years")]):
        t.cell(r, 0).text, t.cell(r, 1).text = a, b
    d.add_paragraph("Closing note.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---------- extraction ----------

def test_docx_headings_lists_tables_in_order():
    md = extract_text("cv.docx", _docx_bytes())
    assert md.startswith("# Skills")
    assert "- Builds pipelines" in md
    assert "| Skill | Experience |" in md and "| Python | 5 years |" in md and "| SQL | 8 years |" in md
    assert md.index("Intro para.") < md.index("| Python") < md.index("Closing note.")


def test_html_to_markdown_drops_scripts():
    html = b"""<html><head><title>Team</title><style>p{color:red}</style></head><body>
    <script>var secret = 1;</script><nav>Menu</nav>
    <h2>Members</h2><p>Our <b>data</b> team.</p>
    <ul><li>Alice</li><li>Bob</li></ul>
    <table><tr><th>Name</th><th>Role</th></tr><tr><td>Alice</td><td>Lead | ML</td></tr></table>
    </body></html>"""
    md = extract_text("team.html", html)
    assert md.startswith("# Team")
    assert "## Members" in md and "Our data team." in md
    assert "- Alice" in md and "- Bob" in md
    assert "| Name | Role |" in md and "| Alice | Lead \\| ML |" in md
    assert "secret" not in md and "color" not in md and "Menu" not in md


def test_text_encodings():
    assert extract_text("a.txt", "Café menu".encode("cp1252")) == "Café menu"
    assert extract_text("a.md", "\ufeff# Hi".encode("utf-8")) == "# Hi"
    assert extract_text("a.txt", "naïve".encode("utf-8")) == "naïve"


def test_unsupported_extension():
    with pytest.raises(ValueError):
        extract_text("a.exe", b"x")


def test_strip_repeated_lines_removes_running_headers():
    pages = [f"Alice - Lewis Carroll Page {i}\nBody line {i} unique text {'x' * i}" for i in range(1, 6)]
    cleaned = strip_repeated_lines(pages)
    assert all("Lewis Carroll" not in p for p in cleaned)
    assert all(f"Body line {i}" in p for i, p in enumerate(cleaned, 1))


def test_strip_repeated_lines_leaves_short_docs():
    pages = ["Header\nA", "Header\nB"]
    assert strip_repeated_lines(pages) == pages


def test_markdown_table_escapes_and_pads():
    md = markdown_table([["a", "b|c"], ["1"], ["", ""]])
    assert md.splitlines() == ["| a | b\\|c |", "| --- | --- |", "| 1 |  |"]
    assert markdown_table([]) == ""


# ---------- Docling opt-in ----------

def test_docling_not_imported_when_flag_off(monkeypatch):
    monkeypatch.setitem(sys.modules, "docling", None)  # importing docling would now raise
    monkeypatch.setitem(sys.modules, "docling.document_converter", None)
    md = extract_text("cv.docx", _docx_bytes(), use_docling=False)
    assert "| Python | 5 years |" in md


def test_docling_failure_falls_back(monkeypatch):
    def boom(filename, data):
        raise RuntimeError("model load failed")
    monkeypatch.setattr(extract_mod, "_extract_with_docling", boom)
    md = extract_text("cv.docx", _docx_bytes(), use_docling=True)
    assert "| Python | 5 years |" in md


def test_docling_used_when_flag_on(monkeypatch):
    monkeypatch.setattr(extract_mod, "_extract_with_docling", lambda f, d: "# From Docling")
    assert extract_text("cv.docx", _docx_bytes(), use_docling=True) == "# From Docling"
    # TXT never goes through Docling
    assert extract_text("a.txt", b"plain", use_docling=True) == "plain"


# ---------- chunking ----------

TABLE = "| Skill | Years |\n| --- | --- |\n| Python | 5 |\n| SQL | 8 |"


def test_chunks_preserve_newlines_and_tables():
    text = f"# Title\n\nFirst paragraph here.\n\n{TABLE}\n\nLast words."
    chunks = chunk_text(text, chunk_size=800)
    assert chunks == [text]


def test_table_never_split_mid_row_and_overlap():
    paras = [f"Paragraph {i} " + "word " * 30 for i in range(6)]
    text = "\n\n".join(paras[:3] + [TABLE] + paras[3:])
    chunks = chunk_text(text, chunk_size=80, overlap=40)
    assert len(chunks) > 1
    assert any(TABLE in c for c in chunks)
    for c in chunks:
        for line in c.splitlines():
            if line.startswith("|"):
                assert line.endswith("|")
        assert len(c.split()) <= 80
    # consecutive chunks share an overlapping block
    assert any(set(a.split("\n\n")) & set(b.split("\n\n")) for a, b in zip(chunks, chunks[1:]))


def test_oversized_table_split_with_repeated_header():
    rows = "\n".join(f"| item{i} | value number {i} |" for i in range(60))
    table = "| Name | Value |\n| --- | --- |\n" + rows
    chunks = chunk_text(table, chunk_size=50, overlap=0)
    assert len(chunks) > 1
    assert all(c.startswith("| Name | Value |\n| --- | --- |") for c in chunks)
    body = [l for c in chunks for l in c.splitlines()[2:]]
    assert body == rows.splitlines()


def test_long_prose_still_chunks():
    text = " ".join(f"Sentence number {i} is here." for i in range(400))
    chunks = chunk_text(text, chunk_size=100, overlap=20)
    assert len(chunks) > 5
    assert all(len(c.split()) <= 100 for c in chunks)


def test_empty_text():
    assert chunk_text("") == [] and chunk_text("   \n\n ") == []
