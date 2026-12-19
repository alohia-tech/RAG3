"""Extract text from uploaded files."""
from pathlib import Path


def extract_text(filename: str, data: bytes) -> str:
    """Extract text from TXT or MD files. PDF/DOCX/HTML not supported due to memory constraints."""
    ext = Path(filename).suffix.lower()

    if ext in (".txt", ".md"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("File is not valid UTF-8 text")

    if ext in (".pdf", ".docx", ".html", ".htm"):
        raise ValueError(
            f"Format {ext.upper()} not supported. Please use .txt or .md files."
        )

    raise ValueError(f"Unsupported file type: {ext}")
