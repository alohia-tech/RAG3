"""Plan 10 unit tests: redaction patterns, names and streaming (no DB, no network)."""
import asyncio
import json
import random
from types import SimpleNamespace

from app.services.redaction import StreamRedactor, build_name_set, redact_text

NAMES = build_name_set(["Marla Voss", "Abhimanyu Lohia", "Brightwater Labs", "Queen of Hearts", "Will"])


# ---------- patterns ----------

def test_email_phone_ip():
    text = "Mail marla.voss@example.co.uk or call +44 20 7946 0958 / 555-0142, server 192.168.1.20."
    out = redact_text(text)
    assert out == "Mail [EMAIL] or call [PHONE] / [PHONE], server [IP]."


def test_cards_need_luhn_and_iban_needs_checksum():
    assert redact_text("Card 4111 1111 1111 1111 ok") == "Card [CARD] ok"
    assert "[CARD]" not in redact_text("Order 4111 1111 1111 1112 ok")
    assert redact_text("IBAN GB82 WEST 1234 5698 7654 32.") == "IBAN [IBAN]."
    assert "[IBAN]" not in redact_text("Ref GB00 WEST 1234 5698 7654 32")


def test_id_numbers():
    assert redact_text("SSN 123-45-6789") == "SSN [ID]"
    assert redact_text("PAN ABCDE1234F") == "PAN [ID]"
    assert redact_text("Aadhaar 1234 5678 9012") == "Aadhaar [ID]"
    assert redact_text("NI AB 12 34 56 C") == "NI [ID]"


def test_no_false_positives_on_dates_years_amounts():
    text = "On 2024-05-17 (and 17/05/2024) during 2019-2023 we paid 980 EUR, v1.2.3, order 4471, 12,500 units."
    assert redact_text(text) == text


# ---------- names ----------

def test_name_set_parts():
    assert {"Marla Voss", "Marla", "Voss", "Abhimanyu", "Lohia", "Brightwater"} <= NAMES
    assert "Labs" not in NAMES and "Queen" not in NAMES and "of" not in NAMES


def test_names_redacted_in_many_forms():
    text = "Marla Voss met MARLA voss; Abhimanyu's file Abhimanyu_202608.pdf mentions Brightwater Labs."
    out = redact_text(text, NAMES)
    assert "Marla" not in out and "Voss" not in out.replace("[NAME]", "")
    assert "Abhimanyu" not in out and "Brightwater" not in out
    assert "[NAME]'s file [NAME]_202608.pdf" in out


def test_single_word_name_not_redacted_when_lowercase_common_word():
    assert redact_text("I will ask Will.", NAMES) == "I will ask [NAME]."
    assert redact_text("Mallory and Vossberg", NAMES) == "Mallory and Vossberg"


def test_idempotent():
    once = redact_text("Marla Voss, marla@x.com, +1 555 010 9999", NAMES)
    assert redact_text(once, NAMES) == once


# ---------- streaming ----------

SAMPLE = (
    "Customer Marla Voss (marla.voss@example.com, +44 20 7946 0958) paid with card "
    "4111 1111 1111 1111. Contact Abhimanyu Lohia at 555-0142 or 10.0.0.7. "
    "The Queen of Hearts shouted at Will. " * 3
)


def _stream(text, sizes, names=NAMES):
    r = StreamRedactor(names)
    out, i = [], 0
    for n in sizes:
        out.append(r.feed(text[i:i + n]))
        i += n
    out.append(r.feed(text[i:]))
    out.append(r.flush())
    return "".join(out)


def test_stream_split_identifiers():
    text = "Write to marla.voss@example.com and ring +44 20 7946 0958 today, Marla Voss said. " * 2
    assert _stream(text, [3, 9, 1, 5, 2, 7, 4, 30]) == redact_text(text, NAMES)


def test_stream_random_splits_match_full_redaction():
    rng = random.Random(42)
    expected = redact_text(SAMPLE, NAMES)
    for _ in range(200):
        sizes, total = [], 0
        while total < len(SAMPLE):
            n = rng.randint(1, 12)
            sizes.append(n)
            total += n
        assert _stream(SAMPLE, sizes) == expected


def test_stream_never_emits_raw_identifier_prefix():
    r = StreamRedactor(NAMES)
    emitted = ""
    for ch in SAMPLE:
        emitted += r.feed(ch)
        assert "marla.voss@" not in emitted and "4111 1111" not in emitted and "Abhimanyu" not in emitted
    emitted += r.flush()
    assert emitted == redact_text(SAMPLE, NAMES)


# ---------- stream_chat integration ----------

def _chunk(text=None, tool_call=None):
    delta = SimpleNamespace(content=text, tool_calls=[tool_call] if tool_call else None)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)], usage=None)


def _tool_call():
    fn = SimpleNamespace(name="search_documents", arguments=json.dumps({"query": "Marla Voss invoice", "filename": "Marla_Voss_invoice.pdf"}))
    return SimpleNamespace(index=0, id="call_1", function=fn, model_extra={})


def _run_chat(monkeypatch, redact_names):
    from app.services import llm, subagents

    rounds = [
        [_chunk(tool_call=_tool_call())],
        [_chunk(t) for t in ["Customer Mar", "la Voss, email marla.v", "oss@example.com, phone +44 20 79",
                             "46 0958. Done."]],
    ]
    seen_messages = []

    async def fake_complete(client, model, messages, tools, **kw):
        seen_messages.append([dict(m) for m in messages])
        for c in rounds.pop(0):
            yield c

    async def fake_decompose(client, model, query, n=3):
        return [query]

    async def fake_parallel(db, settings, queries, filters, **kw):
        return [{"filename": "Marla_Voss_invoice.pdf", "similarity": 0.9,
                 "content": "Customer: Marla Voss, marla.voss@example.com, +44 20 7946 0958"}]

    monkeypatch.setattr(llm, "_complete", fake_complete)
    monkeypatch.setattr(subagents, "decompose_query", fake_decompose)
    monkeypatch.setattr(subagents, "parallel_search", fake_parallel)
    settings = SimpleNamespace(llm_model="m", subagent_model="", subagent_count=1)

    async def go():
        return [ev async for ev in llm.stream_chat(
            None, settings, [], "Who is the customer on the invoice?",
            thread_id="t", user_id="u", db=object(), search=lambda q, f=None: [],
            redact_names=redact_names,
        )]

    events = asyncio.run(go())
    answer = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
    sources = next(e["data"]["sources"] for e in events if e["event"] == "done")
    tool_msg = next(m for m in seen_messages[-1] if m["role"] == "tool")["content"]
    system = seen_messages[0][0]["content"]
    _run_chat.raw_events = json.dumps(events)
    return answer, sources, tool_msg, system


def test_stream_chat_redacts_tool_results_answer_and_sources(monkeypatch):
    answer, sources, tool_msg, system = _run_chat(monkeypatch, build_name_set(["Marla Voss"]))
    for raw in ("Marla", "Voss", "marla.voss@", "7946"):
        assert raw not in answer and raw not in tool_msg and raw not in " ".join(sources)
    assert "[NAME]" in answer and "[EMAIL]" in answer and "[PHONE]" in answer
    assert "placeholders" in system
    # Nothing sent to the browser (tool events, filters, sources) carries the raw values.
    for raw in ("Marla", "Voss", "marla.voss@", "7946"):
        assert raw not in _run_chat.raw_events


def test_stream_chat_unchanged_when_redaction_off(monkeypatch):
    answer, sources, tool_msg, system = _run_chat(monkeypatch, None)
    assert "Marla Voss" in answer and "marla.voss@example.com" in tool_msg
    assert sources == ["Marla_Voss_invoice.pdf"]
    assert "placeholders" not in system
