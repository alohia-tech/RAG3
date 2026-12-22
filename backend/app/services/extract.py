"""Extract uploaded files as Markdown (Module 5).

Default path uses lightweight parsers (pypdf, python-docx, BeautifulSoup) and keeps
structure as Markdown: headings, list items and tables. Docling is used only when
``use_docling`` is set (``USE_DOCLING=true``); any Docling failure falls back to the
lightweight path. Docling is never imported when the flag is off.
"""
import io
import logging
import re
from collections import Counter
from pathlib import Path

log = logging.getLogger(__name__)

DOCLING_EXTENSIONS = {".pdf", ".docx", ".html", ".htm"}
_converter = None  # cached Docling DocumentConverter (model load is expensive)


# ---------- shared helpers ----------

def _clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().replace("|", "\\|")


def markdown_table(rows: list[list[str]]) -> str:
    """Render rows as a Markdown table; the first row is the header. Ragged rows are padded."""
    rows = [[_clean_cell(c) for c in r] for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def _join_blocks(blocks: list[str]) -> str:
    text = "\n\n".join(b.strip() for b in blocks if b and b.strip())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------- TXT / MD ----------

def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc).replace("\x00", "")
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1").replace("\x00", "")


# ---------- PDF ----------

def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().lower())


def strip_repeated_lines(pages: list[str], min_pages: int = 3, ratio: float = 0.5) -> list[str]:
    """Remove running headers/footers: lines (digits normalised) on >= ratio of pages."""
    if len(pages) < min_pages:
        return pages
    counts = Counter()
    for p in pages:
        counts.update({_line_key(l) for l in p.splitlines() if l.strip()})
    threshold = max(2, int(len(pages) * ratio + 0.999))
    repeated = {k for k, n in counts.items() if n >= threshold}
    return ["\n".join(l for l in p.splitlines() if _line_key(l) not in repeated) for p in pages]


MIN_TEXT_CHARS = 20  # a page with fewer non-space chars is treated as scanned
_ocr_engine = None  # cached RapidOCR instance


def _needs_ocr(text: str) -> bool:
    return len(re.sub(r"\s", "", text or "")) < MIN_TEXT_CHARS


def ocr_lines_from_boxes(boxes, txts) -> str:
    """Group OCR boxes into lines (by vertical centre) and join each line left-to-right."""
    items = []
    for box, txt in zip(boxes, txts):
        if not (txt or "").strip():
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), txt.strip()))
    items.sort(key=lambda i: (i[0], i[2]))
    lines: list[list[tuple]] = []
    for item in items:
        if lines:
            last = lines[-1]
            ref_y = sum(i[0] for i in last) / len(last)
            ref_h = max(i[1] for i in last)
            if abs(item[0] - ref_y) <= max(ref_h, item[1]) / 2:
                last.append(item)
                continue
        lines.append([item])
    return "\n".join(" ".join(i[3] for i in sorted(line, key=lambda i: i[2])) for line in lines)


def _ocr_pdf_page(data: bytes, index: int) -> str:
    """Render one PDF page and OCR it (offline RapidOCR). Returns '' on any failure."""
    global _ocr_engine
    try:
        import pypdfium2 as pdfium
        from rapidocr import RapidOCR

        if _ocr_engine is None:
            _ocr_engine = RapidOCR()
        pdf = pdfium.PdfDocument(data)
        try:
            image = pdf[index].render(scale=2).to_pil()
        finally:
            pdf.close()
        result = _ocr_engine(image)
        if result is None or result.boxes is None or result.txts is None:
            return ""
        return ocr_lines_from_boxes(result.boxes, result.txts)
    except Exception as exc:
        log.warning("OCR failed for page %d: %s", index + 1, exc)
        return ""


def _extract_pdf(data: bytes, ocr: bool = True, ocr_max_pages: int = 50) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    if ocr:
        ocr_done = 0
        for i, text in enumerate(pages):
            if not _needs_ocr(text):
                continue
            if ocr_done >= ocr_max_pages:
                log.warning("OCR page limit (%d) reached; remaining scanned pages skipped", ocr_max_pages)
                break
            pages[i] = _ocr_pdf_page(data, i).strip() or text
            ocr_done += 1
    text = _join_blocks(strip_repeated_lines(pages))
    if not text:
        hint = "OCR found no text either" if ocr else "OCR is disabled"
        raise ValueError(f"No extractable text in PDF (scanned images; {hint})")
    return text


# ---------- DOCX ----------

def _docx_paragraph(p) -> str:
    text = p.text.strip()
    if not text:
        return ""
    style = (p.style.name if p.style is not None else "") or ""
    if style == "Title":
        return f"# {text}"
    m = re.match(r"Heading (\d)", style)
    if m:
        return f"{'#' * min(int(m.group(1)), 6)} {text}"
    if style.startswith("List"):
        return f"- {text}"
    return text


def _extract_docx(data: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    blocks: list[str] = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            blocks.append(_docx_paragraph(Paragraph(child, doc)))
        elif tag == "tbl":
            table = Table(child, doc)
            blocks.append(markdown_table([[c.text for c in row.cells] for row in table.rows]))
    return _join_blocks(blocks)


# ---------- HTML ----------

_HTML_DROP = ["script", "style", "noscript", "nav", "footer", "template", "svg"]
_HTML_BLOCKS = {"p", "div", "section", "article", "main", "header", "aside", "blockquote",
                "pre", "ul", "ol", "dl", "form", "figure", "body", "html"}


def _html_inline(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def _html_walk(el, blocks: list[str], buf: list[str]) -> None:
    from bs4 import NavigableString, Tag

    def flush():
        text = re.sub(r"\s+", " ", " ".join(buf)).strip()
        if text:
            blocks.append(text)
        buf.clear()

    for child in el.children:
        if isinstance(child, NavigableString):
            if child.strip():
                buf.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            flush()
            blocks.append(f"{'#' * int(name[1])} {_html_inline(child)}")
        elif name == "li":
            flush()
            blocks.append(f"- {_html_inline(child)}")
        elif name == "table":
            flush()
            rows = [[_html_inline(c) for c in tr.find_all(["th", "td"])] for tr in child.find_all("tr")]
            blocks.append(markdown_table(rows))
        elif name == "br":
            flush()
        elif name in _HTML_BLOCKS:
            flush()
            _html_walk(child, blocks, buf)
            flush()
        else:
            buf.append(_html_inline(child))
    flush()


def _extract_html(data: bytes) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(_HTML_DROP):
        tag.decompose()
    blocks: list[str] = []
    title = soup.title.get_text(strip=True) if soup.title else ""
    if soup.head:
        soup.head.decompose()
    if title:
        blocks.append(f"# {title}")
    _html_walk(soup.body or soup, blocks, [])
    return _join_blocks(blocks)


# ---------- Docling (opt-in) ----------

def _extract_with_docling(filename: str, data: bytes) -> str:
    global _converter
    from docling.datamodel.base_models import DocumentStream
    from docling.document_converter import DocumentConverter

    if _converter is None:
        _converter = DocumentConverter()
    result = _converter.convert(DocumentStream(name=filename, stream=io.BytesIO(data)))
    return result.document.export_to_markdown().strip()


# ---------- entry point ----------

def extract_text(
    filename: str,
    data: bytes,
    use_docling: bool = False,
    ocr: bool = True,
    ocr_max_pages: int = 50,
) -> str:
    """Extract a TXT, MD, PDF, DOCX or HTML file as Markdown text (scanned PDF pages via OCR)."""
    ext = Path(filename).suffix.lower()

    if ext in (".txt", ".md"):
        return _decode_text(data)

    if use_docling and ext in DOCLING_EXTENSIONS:
        try:
            text = _extract_with_docling(filename, data)
            if text:
                return text
            log.warning("Docling returned no text for %s; using lightweight parser", filename)
        except Exception as exc:
            log.warning("Docling failed for %s (%s); using lightweight parser", filename, exc)

    if ext == ".pdf":
        return _extract_pdf(data, ocr=ocr, ocr_max_pages=ocr_max_pages)
    if ext == ".docx":
        return _extract_docx(data)
    if ext in (".html", ".htm"):
        return _extract_html(data)

    raise ValueError(f"Unsupported file type: {ext}")
