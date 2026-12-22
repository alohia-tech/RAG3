"""Split Markdown text into overlapping chunks without destroying its structure (Module 5).

Text is split into blocks on blank lines (a Markdown table is always one block). Whole
blocks are packed into chunks of up to ``chunk_size`` words, joined with blank lines, and
trailing blocks up to ``overlap`` words are carried into the next chunk. Blocks larger
than ``chunk_size`` are split by sentence (prose) or by row with the header repeated (tables).
"""
import re


def _words(text: str) -> int:
    return len(text.split())


def _is_table_line(line: str) -> bool:
    return line.lstrip().startswith("|")


def _blocks(text: str) -> list[str]:
    """Paragraph blocks split on blank lines; consecutive table lines stay together."""
    blocks: list[str] = []
    for para in re.split(r"\n\s*\n", text.strip()):
        lines = [l.rstrip() for l in para.splitlines() if l.strip()]
        cur: list[str] = []
        cur_is_table: bool | None = None
        for line in lines:
            is_table = _is_table_line(line)
            if cur and is_table != cur_is_table:
                blocks.append("\n".join(cur))
                cur = []
            cur.append(line)
            cur_is_table = is_table
        if cur:
            blocks.append("\n".join(cur))
    return blocks


def _split_sentences(block: str, chunk_size: int, overlap: int) -> list[str]:
    """Previous sentence-based splitter, used only for oversized prose blocks."""
    sentences = re.split(r"(?<=[.!?])\s+", block.strip())
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for sentence in sentences:
        n = _words(sentence)
        if n > chunk_size:
            if current:
                chunks.append(" ".join(current))
            words = sentence.split()
            step = max(1, chunk_size - overlap)
            chunks.extend(" ".join(words[i:i + chunk_size]) for i in range(0, len(words), step))
            current, size = [], 0
        elif size + n > chunk_size:
            if current:
                chunks.append(" ".join(current))
            carry: list[str] = []
            carried = 0
            for s in reversed(current):
                if carried + _words(s) > overlap:
                    break
                carry.insert(0, s)
                carried += _words(s)
            current = carry + [sentence]
            size = sum(_words(s) for s in current)
        else:
            current.append(sentence)
            size += n
    if current:
        chunks.append(" ".join(current))
    return chunks


def _split_table(block: str, chunk_size: int) -> list[str]:
    """Split an oversized table by rows, repeating the header (and separator) in each piece."""
    lines = block.splitlines()
    has_sep = len(lines) > 1 and re.fullmatch(r"\|[\s:|-]+\|?", lines[1].strip()) is not None
    header = lines[:2] if has_sep else lines[:1]
    body = lines[len(header):]
    header_words = sum(_words(l) for l in header)
    pieces: list[str] = []
    cur: list[str] = []
    size = header_words
    for row in body:
        n = _words(row)
        if cur and size + n > chunk_size:
            pieces.append("\n".join(header + cur))
            cur, size = [], header_words
        cur.append(row)
        size += n
    if cur or not pieces:
        pieces.append("\n".join(header + cur))
    return pieces


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 100) -> list[str]:
    """Split Markdown text into overlapping chunks (sizes in words, approximate tokens)."""
    if not text or not text.strip():
        return []

    units: list[str] = []
    for block in _blocks(text):
        if _words(block) <= chunk_size:
            units.append(block)
        elif _is_table_line(block.splitlines()[0]):
            units.extend(_split_table(block, chunk_size))
        else:
            units.extend(_split_sentences(block, chunk_size, overlap))

    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for unit in units:
        n = _words(unit)
        if current and size + n > chunk_size:
            chunks.append("\n\n".join(current))
            carry: list[str] = []
            carried = 0
            for prev in reversed(current):
                if carried + _words(prev) > overlap:
                    break
                carry.insert(0, prev)
                carried += _words(prev)
            # never let the carried overlap push the next chunk over the limit
            while carry and carried + n > chunk_size:
                carried -= _words(carry.pop(0))
            current, size = carry, carried
        current.append(unit)
        size += n
    if current:
        chunks.append("\n\n".join(current))
    return chunks
