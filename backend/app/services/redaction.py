"""Redaction for chat answers (plan 10).

Pattern-based identifiers (email, phone, card, IBAN, ID numbers, IP addresses) plus
names taken from each document's extracted ``metadata.entities``. Used before any
document data reaches the LLM and as a filter on the streamed answer.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

PLACEHOLDERS = ("[EMAIL]", "[PHONE]", "[CARD]", "[IBAN]", "[ID]", "[IP]", "[NAME]")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b")
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
_IDS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),                    # US SSN
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),                   # India PAN
    re.compile(r"(?<!\d)\d{4}[ -]\d{4}[ -]\d{4}(?!\d)"),     # India Aadhaar
    re.compile(r"\b[A-CEGHJ-PR-TW-Z]{2} ?\d{2} ?\d{2} ?\d{2} ?[A-D]\b"),  # UK NI number
]
_IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d|\.\d)")
_IPV6 = re.compile(
    r"(?<![0-9A-Fa-f:])(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
    r"|(?:[0-9A-Fa-f]{1,4}:){1,6}:(?:[0-9A-Fa-f]{1,4}:){0,5}[0-9A-Fa-f]{1,4})(?![0-9A-Fa-f:])"
)
_PHONE = re.compile(
    r"(?<![\w+])(?:\+\d{1,3}[ .-]?)?(?:\(\d{1,4}\)[ .-]?)?\d{2,5}(?:[ .-]?\d{2,5}){1,4}(?![\w])"
)
_DATE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$|^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}$")
_YEAR_RANGE = re.compile(r"^(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}$")

# Words never treated as names on their own (titles, org suffixes, common words, placeholders)
_STOP = {
    "the", "and", "for", "with", "from", "inc", "ltd", "llc", "plc", "corp", "corporation", "company",
    "co", "group", "labs", "lab", "bank", "university", "college", "school", "institute", "systems",
    "solutions", "services", "technologies", "technology", "global", "international", "national",
    "limited", "private", "pvt", "data", "cloud", "health", "capital", "partners", "holdings", "team",
    "mr", "mrs", "ms", "dr", "prof", "sir", "madam", "miss", "queen", "king", "lady", "lord", "duke",
    "duchess", "white", "black", "red", "blue", "green", "new", "old", "great", "little", "big",
    "north", "south", "east", "west", "city", "state", "street", "road", "email", "phone", "card",
    "iban", "name", "of", "de", "la", "van", "von", "der", "le",
}


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
        alt = not alt
    return total % 10 == 0


def _iban_ok(raw: str) -> bool:
    s = raw.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    rearranged = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in rearranged)
    return int(num) % 97 == 1


def _phone_ok(raw: str) -> bool:
    digits = re.sub(r"\D", "", raw)
    if not 7 <= len(digits) <= 15:
        return False
    s = raw.strip()
    if _DATE.match(s) or _YEAR_RANGE.match(s):
        return False
    has_sep = bool(re.search(r"[ .\-()]", s))
    return s.startswith("+") or "(" in s or (has_sep and len(digits) >= 7) or len(digits) >= 10


def build_name_set(entities: Iterable[str]) -> set[str]:
    """Names to redact: each entity plus the parts of short, all-capitalised (person-like) names."""
    names: set[str] = set()
    for ent in entities:
        ent = re.sub(r"\s+", " ", str(ent or "")).strip()
        if len(ent) < 3 or ent.lower() in _STOP:
            continue
        names.add(ent)
        parts = ent.split(" ")
        if 2 <= len(parts) <= 3 and all(p[:1].isupper() for p in parts):
            for p in parts:
                p = p.strip(".,")
                if len(p) >= 3 and p.isalpha() and p.lower() not in _STOP:
                    names.add(p)
    return names


def _name_pattern(names: set[str]) -> re.Pattern | None:
    """Multi-word names match case-insensitively; single words only Capitalised or UPPER."""
    if not names:
        return None
    alts = []
    for n in sorted(names, key=len, reverse=True):
        if " " in n:
            alts.append(f"(?i:{re.escape(n).replace(chr(92) + ' ', r'[ ]+')})")
        else:
            variants = {n, n[:1].upper() + n[1:], n.upper()}
            alts.extend(re.escape(v) for v in sorted(variants, key=len, reverse=True))
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?![A-Za-z])")


_PATTERN_CACHE: dict[frozenset, re.Pattern | None] = {}


def _compiled_names(names: set[str] | None) -> re.Pattern | None:
    key = frozenset(names or ())
    if key not in _PATTERN_CACHE:
        if len(_PATTERN_CACHE) > 64:
            _PATTERN_CACHE.clear()
        _PATTERN_CACHE[key] = _name_pattern(set(key))
    return _PATTERN_CACHE[key]


def _matches(text: str, names: set[str] | None) -> list[tuple[int, int, str]]:
    """Non-overlapping (start, end, placeholder) spans, earlier/longer matches win."""
    found: list[tuple[int, int, str]] = []
    found += [(m.start(), m.end(), "[EMAIL]") for m in _EMAIL.finditer(text)]
    found += [(m.start(), m.end(), "[IBAN]") for m in _IBAN.finditer(text) if _iban_ok(m.group())]
    found += [(m.start(), m.end(), "[CARD]") for m in _CARD.finditer(text)
              if _luhn_ok(re.sub(r"\D", "", m.group()))]
    for rx in _IDS:
        found += [(m.start(), m.end(), "[ID]") for m in rx.finditer(text)]
    found += [(m.start(), m.end(), "[IP]") for m in _IPV4.finditer(text)]
    found += [(m.start(), m.end(), "[IP]") for m in _IPV6.finditer(text)]
    found += [(m.start(), m.end(), "[PHONE]") for m in _PHONE.finditer(text) if _phone_ok(m.group())]
    rx = _compiled_names(names)
    if rx is not None:
        found += [(m.start(), m.end(), "[NAME]") for m in rx.finditer(text)]

    found.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    spans: list[tuple[int, int, str]] = []
    for s in found:
        if spans and s[0] < spans[-1][1]:
            continue
        spans.append(s)
    return spans


def redact_text(text: str, names: set[str] | None = None) -> str:
    """Replace identifiers and known names with placeholders. Idempotent."""
    if not text:
        return text
    out, last = [], 0
    for start, end, label in _matches(text, names):
        out.append(text[last:start])
        out.append(label)
        last = end
    out.append(text[last:])
    return "".join(out)


class StreamRedactor:
    """Redact a streamed answer without leaking identifiers split across deltas.

    Holds back the last ``hold`` characters and only releases text up to a whitespace
    boundary that is not inside any match, so the concatenated output equals
    ``redact_text(full_text)``.
    """

    def __init__(self, names: set[str] | None = None, hold: int = 64):
        self.names = names
        self.hold = hold
        self.raw = ""
        self.emitted = 0

    def feed(self, delta: str) -> str:
        self.raw += delta or ""
        limit = len(self.raw) - self.hold
        if limit <= self.emitted:
            return ""
        pending = self.raw[self.emitted:]
        window = pending[: limit - self.emitted]
        ws = max(window.rfind(" "), window.rfind("\n"), window.rfind("\t"))
        if ws < 0:
            return ""
        cut = ws + 1
        for start, end, _ in _matches(pending, self.names):
            if start < cut < end:
                cut = start
                break
        if cut <= 0:
            return ""
        segment = pending[:cut]
        self.emitted += cut
        return redact_text(segment, self.names)

    def flush(self) -> str:
        segment = self.raw[self.emitted:]
        self.emitted = len(self.raw)
        return redact_text(segment, self.names)
