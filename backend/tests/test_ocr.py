"""Plan 9 unit tests: OCR for scanned PDF pages (no DB, no network)."""
import io

import pypdf
import pytest

from app.services import extract as extract_mod
from app.services.extract import extract_text, ocr_lines_from_boxes

BODY = "This page has a real text layer with plenty of characters."


class _FakePage:
    def __init__(self, text):
        self._text = text

    def extract_text(self):
        return self._text


def _fake_reader(page_texts):
    class _Reader:
        def __init__(self, _stream):
            self.pages = [_FakePage(t) for t in page_texts]
    return _Reader


@pytest.fixture
def ocr_calls(monkeypatch):
    calls = []

    def fake_ocr(data, index):
        calls.append(index)
        return f"OCR text for scanned page {index + 1}"

    monkeypatch.setattr(extract_mod, "_ocr_pdf_page", fake_ocr)
    return calls


def test_text_pages_skip_ocr(monkeypatch, ocr_calls):
    monkeypatch.setattr(pypdf, "PdfReader", _fake_reader([BODY, BODY]))
    assert BODY in extract_text("a.pdf", b"%PDF")
    assert ocr_calls == []


def test_scanned_page_uses_ocr_and_keeps_order(monkeypatch, ocr_calls):
    monkeypatch.setattr(pypdf, "PdfReader", _fake_reader([BODY + " one", "", BODY + " three"]))
    text = extract_text("a.pdf", b"%PDF")
    assert ocr_calls == [1]
    assert text.index("one") < text.index("OCR text for scanned page 2") < text.index("three")


def test_ocr_disabled_raises_for_scans(monkeypatch, ocr_calls):
    monkeypatch.setattr(pypdf, "PdfReader", _fake_reader(["", "  "]))
    with pytest.raises(ValueError, match="OCR is disabled"):
        extract_text("a.pdf", b"%PDF", ocr=False)
    assert ocr_calls == []


def test_ocr_page_limit(monkeypatch, ocr_calls):
    monkeypatch.setattr(pypdf, "PdfReader", _fake_reader(["", "", ""]))
    text = extract_text("a.pdf", b"%PDF", ocr_max_pages=1)
    assert ocr_calls == [0]
    assert "page 1" in text and "page 2" not in text


def test_ocr_finding_nothing_raises(monkeypatch):
    monkeypatch.setattr(pypdf, "PdfReader", _fake_reader([""]))
    monkeypatch.setattr(extract_mod, "_ocr_pdf_page", lambda data, i: "")
    with pytest.raises(ValueError, match="OCR found no text"):
        extract_text("a.pdf", b"%PDF")


def test_line_building_from_boxes():
    def box(x, y, w=50, h=20):
        return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]

    boxes = [box(200, 102), box(10, 100), box(10, 200)]
    txts = ["due:", "Total", "Next line"]
    assert ocr_lines_from_boxes(boxes, txts) == "Total due:\nNext line"
    assert ocr_lines_from_boxes([], []) == ""


def test_real_ocr_on_generated_scan():
    pytest.importorskip("onnxruntime")
    pytest.importorskip("rapidocr")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1240, 500), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 44)
    except OSError:
        pytest.skip("arial.ttf not available")
    for i, line in enumerate(["INVOICE 4471 Scanned copy", "Amount 980 EUR"]):
        draw.text((60, 80 + i * 140), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "PDF", resolution=150)

    text = extract_text("scan.pdf", buf.getvalue())
    assert "INVOICE" in text and "4471" in text and "980" in text
