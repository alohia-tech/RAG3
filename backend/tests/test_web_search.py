"""Module 7: Tavily web search wrapper (no network)."""
from types import SimpleNamespace

from app.services import web_search


def test_no_key_returns_empty(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("must not call the network without a key")
    monkeypatch.setattr(web_search.httpx, "post", boom)
    assert web_search.search_web("q", SimpleNamespace(tavily_api_key="")) == []


def test_maps_results(monkeypatch):
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"title": "T", "url": "https://example.org/a", "content": "C", "score": 0.9}]}

    def fake_post(url, json, timeout):
        sent.update(json)
        return Resp()

    monkeypatch.setattr(web_search.httpx, "post", fake_post)
    out = web_search.search_web("capital of Peru", SimpleNamespace(tavily_api_key="k"))
    assert out == [{"title": "T", "url": "https://example.org/a", "content": "C"}]
    assert sent["query"] == "capital of Peru" and sent["max_results"] == 5


def test_error_returns_empty(monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(web_search.httpx, "post", fail)
    assert web_search.search_web("q", SimpleNamespace(tavily_api_key="k")) == []
    assert web_search.format_results([]) == "No web results found."
