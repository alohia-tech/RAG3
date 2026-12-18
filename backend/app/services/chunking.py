"""Recursive text splitter: prefers paragraph, then line, then sentence, then word boundaries."""

SEPARATORS = ["\n\n", "\n", ". ", " "]


def _split(text: str, size: int, seps: list[str]) -> list[str]:
    if len(text) <= size:
        return [text]
    if not seps:  # no boundary left: hard cut
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = seps[0], seps[1:]
    pieces = text.split(sep)
    out: list[str] = []
    current = ""
    for i, piece in enumerate(pieces):
        piece = piece + (sep if i < len(pieces) - 1 else "")
        if len(piece) > size:  # piece itself too big: recurse with finer separators
            if current:
                out.append(current)
                current = ""
            out.extend(_split(piece, size, rest))
        elif len(current) + len(piece) <= size:
            current += piece
        else:
            out.append(current)
            current = piece
    if current:
        out.append(current)
    return out


def chunk_text(text: str, size: int = 1000, overlap: int = 200) -> list[str]:
    """Split text into chunks of at most `size` chars; consecutive chunks share ~`overlap` chars."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    text = text.strip()
    if not text:
        return []
    # Leave room so that prepending the overlap never exceeds `size`
    base = _split(text, size - overlap, SEPARATORS) if overlap else _split(text, size, SEPARATORS)
    chunks: list[str] = []
    for i, piece in enumerate(base):
        if i and overlap:
            tail = base[i - 1][-overlap:]
            cut = tail.find(" ")  # start the overlap on a word boundary, not mid-word
            if 0 <= cut < len(tail) - 1 and not base[i - 1][-overlap - 1 : -overlap].isspace():
                tail = tail[cut + 1 :]
            piece = tail + piece
        piece = piece.strip()
        if piece:
            chunks.append(piece)
    return chunks
