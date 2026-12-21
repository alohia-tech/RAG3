"""Extract text from uploaded files.

Uses lightweight parsers (pypdf, python-docx, BeautifulSoup) rather than Docling
to keep memory usage low during synchronous ingestion.
"""
import io
from pathlib import Path


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    text = "\n\n".join(p for p in pages if p)
    if not text.strip():
        raise ValueError("No extractable text in PDF (it may be scanned images)")
    return text


def _extract_docx(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _extract_html(data: bytes) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


def extract_text(filename: str, data: bytes) -> str:
    """Extract plain text from TXT, MD, PDF, DOCX or HTML files."""
    ext = Path(filename).suffix.lower()

    if ext in (".txt", ".md"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("File is not valid UTF-8 text")

    if ext == ".pdf":
        return _extract_pdf(data)
    if ext == ".docx":
        return _extract_docx(data)
    if ext in (".html", ".htm"):
        return _extract_html(data)

    raise ValueError(f"Unsupported file type: {ext}")
