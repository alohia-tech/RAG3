"""Turn an uploaded file into plain text via Docling (PDF/DOCX/HTML) or direct decode (TXT/MD)."""
import tempfile
from pathlib import Path

try:
    from docling.document_converter import DocumentConverter
except ImportError:
    DocumentConverter = None  # type: ignore[assignment,misc]


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()

    if ext in (".txt", ".md"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("File is not valid UTF-8 text")

    if ext in (".pdf", ".docx", ".html", ".htm"):
        return _extract_via_docling(filename, data, ext)

    raise ValueError(f"Unsupported file type: {ext}")


def _extract_via_docling(filename: str, data: bytes, ext: str) -> str:
    if DocumentConverter is None:
        raise ValueError("Docling is not installed. Run: pip install docling")

    suffix = ext if ext != ".htm" else ".html"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)

    try:
        converter = DocumentConverter()
        result = converter.convert(str(tmp_path))
        text = result.document.export_to_markdown()
    except Exception as exc:
        raise ValueError(f"Could not parse {ext.lstrip('.')} file ({type(exc).__name__}: {exc})")
    finally:
        tmp_path.unlink(missing_ok=True)

    if not text or not text.strip():
        raise ValueError(
            f"No text found in {ext.lstrip('.')} file (scanned/image-only files are not supported)"
        )
    return text
