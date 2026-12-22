"""decompose_query keeps the user's own question as the first sub-query."""
import asyncio
import json
from types import SimpleNamespace

from app.services import subagents


class FakeClient:
    def __init__(self, content=None, fail=False):
        self.sent = []

        async def create(**kw):
            self.sent.append(kw)
            if fail:
                raise RuntimeError("down")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))


def _run(client, q, n=3):
    return asyncio.run(subagents.decompose_query(client, "m", q, n))


def test_original_query_comes_first_even_when_planner_drifts():
    c = FakeClient(json.dumps({"queries": ["IRS rules on PTO", "industry PTO practice"]}))
    out = _run(c, "What is the deadline for using carried-over PTO?")
    assert out == ["What is the deadline for using carried-over PTO?", "IRS rules on PTO", "industry PTO practice"]
    assert "generate 2 " in c.sent[0]["messages"][0]["content"]  # n-1 asked from the planner


def test_duplicates_dropped_and_capped():
    c = FakeClient(json.dumps({"queries": ["pto deadline", "PTO Deadline", "carry over", "extra", "more"]}))
    assert _run(c, "pto deadline") == ["pto deadline", "carry over", "extra"]


def test_errors_and_n1_fall_back_to_the_query():
    assert _run(FakeClient(fail=True), "q") == ["q"]
    assert _run(FakeClient("not json"), "q") == ["q"]
    assert _run(FakeClient("{}"), "q", n=1) == ["q"]
