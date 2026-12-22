"""Module 6 unit tests: hybrid search params, reranking, sub-agent merge (no DB, no network)."""
import asyncio
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.services import retrieval, subagents
from app.services.retrieval import SearchFilters


def make_settings(**kw) -> Settings:
    base = dict(supabase_url="http://x", retrieval_top_k=5, retrieval_candidates=20,
                retrieval_min_similarity=0.3, reranker_enabled=False, reranker_api_key="k",
                reranker_model="rerank-v3.5", reranker_top_n=5, reranker_min_score=0.0)
    base.update(kw)
    return Settings(**base)


class FakeDB:
    """Records rpc calls; returns canned rows (or rows built from the params)."""

    def __init__(self, rows=None, fn=None):
        self.calls: list[tuple[str, dict]] = []
        self._rows = rows or []
        self._fn = fn

    def rpc(self, name, params):
        self.calls.append((name, params))
        data = self._fn(params) if self._fn else self._rows
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))


def rows(n, prefix="c"):
    return [{"id": f"{prefix}{i}", "filename": "f.pdf", "content": f"text {prefix}{i}",
             "similarity": 0.9 - i * 0.01, "rrf_score": 0.03 - i * 0.001} for i in range(n)]


# ---------- params ----------

def test_params_map_filters_and_floor():
    s = make_settings()
    f = SearchFilters(document_type="policy", topics=["Tax"], date_from="2024-05",
                      date_to="2024", filename="acme")
    p = retrieval.rpc_params(s, "q", [0.1], f)
    assert p["filter_document_type"] == "policy"
    assert p["filter_topics"] == ["tax"]
    assert p["filter_date_from"] == "2024-05-01"
    assert p["filter_date_to"] == "2024-01-01"
    assert p["filter_filename"] == "acme"
    assert p["min_similarity"] == 0.3
    assert p["query_text"] == "q" and p["query_embedding"] == [0.1]


def test_params_empty_filters_and_default_arms_add_no_keys():
    p = retrieval.rpc_params(make_settings(), "q", [0.1], SearchFilters())
    assert not any(k.startswith("filter_") for k in p)
    assert "use_vector" not in p and "use_keyword" not in p  # compatible with the 0006 RPC


def test_params_pool_follows_reranker_flag():
    assert retrieval.rpc_params(make_settings(), "q", [0.1])["match_count"] == 5
    assert retrieval.rpc_params(make_settings(reranker_enabled=True), "q", [0.1])["match_count"] == 20


def test_params_arm_switches_sent_when_an_arm_is_off():
    p = retrieval.rpc_params(make_settings(), "q", [0.1], use_vector=False)
    assert p["use_vector"] is False and p["use_keyword"] is True


def test_filter_validators():
    assert SearchFilters(document_type="not-a-type").document_type is None
    assert SearchFilters(date_from="May 2024").date_from is None
    assert SearchFilters(topics=["  ", ""]).topics is None


# ---------- search ----------

def test_blank_query_makes_no_calls(monkeypatch):
    called = []
    monkeypatch.setattr(retrieval, "embed_texts", lambda *a: called.append(a) or [[0.0]])
    db = FakeDB()
    assert retrieval.search(db, make_settings(), "   ") == []
    assert called == [] and db.calls == []


def test_search_without_reranker_cuts_to_top_k(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_texts", lambda s, q: [[0.5]])
    db = FakeDB(rows(8))
    out = retrieval.search(db, make_settings(), "  hello ")
    assert [c["id"] for c in out] == ["c0", "c1", "c2", "c3", "c4"]
    name, params = db.calls[0]
    assert name == "hybrid_search_chunks" and params["query_text"] == "hello"


# ---------- reranker ----------

class FakeCohere:
    instances = 0

    class ClientV2:
        def __init__(self, api_key, **kwargs):
            FakeCohere.instances += 1
            self.fail = api_key == "bad"

        def rerank(self, model, query, documents, top_n):
            if self.fail:
                raise RuntimeError("boom")
            # reverse the order, descending scores
            order = list(reversed(range(len(documents))))[:top_n]
            return SimpleNamespace(results=[
                SimpleNamespace(index=i, relevance_score=1.0 - n * 0.2) for n, i in enumerate(order)
            ])


@pytest.fixture
def fake_cohere(monkeypatch):
    FakeCohere.instances = 0
    monkeypatch.setattr(retrieval, "cohere", FakeCohere)
    retrieval._cohere_client.cache_clear()
    yield FakeCohere
    retrieval._cohere_client.cache_clear()


def test_rerank_reorders_and_scores(fake_cohere):
    out = retrieval._rerank(rows(6), "q", make_settings(reranker_enabled=True))
    assert [c["id"] for c in out] == ["c5", "c4", "c3", "c2", "c1"]
    assert out[0]["rerank_score"] == 1.0


def test_rerank_min_score_drops_weak_hits(fake_cohere):
    out = retrieval._rerank(rows(6), "q", make_settings(reranker_min_score=0.5))
    assert [round(c["rerank_score"], 2) for c in out] == [1.0, 0.8, 0.6]


def test_rerank_failure_returns_rrf_order(fake_cohere):
    out = retrieval._rerank(rows(8), "q", make_settings(reranker_api_key="bad"))
    assert [c["id"] for c in out] == ["c0", "c1", "c2", "c3", "c4"]


def test_rerank_without_cohere_installed(monkeypatch):
    monkeypatch.setattr(retrieval, "cohere", None)
    out = retrieval._rerank(rows(8), "q", make_settings())
    assert len(out) == 5 and out[0]["id"] == "c0"


def test_cohere_client_is_cached(fake_cohere):
    s = make_settings()
    retrieval._rerank(rows(3), "q", s)
    retrieval._rerank(rows(3), "q", s)
    assert fake_cohere.instances == 1


def test_search_with_reranker_fetches_pool(monkeypatch, fake_cohere):
    db = FakeDB(rows(20))
    out = retrieval.search_with_vector(db, make_settings(reranker_enabled=True), "q", [0.1])
    assert db.calls[0][1]["match_count"] == 20
    assert out[0]["id"] == "c19" and len(out) == 5


# ---------- sub-agent merge ----------

def test_merge_prefers_chunks_found_by_several_subqueries():
    a = {"id": "a", "similarity": 0.9}
    b = {"id": "b", "similarity": 0.5}
    x = {"id": "x", "similarity": 0.95}
    y = {"id": "y", "similarity": 0.95}
    # b is 2nd in two lists; a, x, y are 1st in one list each
    merged = subagents.merge_results([[a, b], [x, b], [y]], top_k=5)
    assert merged[0]["id"] == "b"


def test_merge_ignores_raw_similarity_scale():
    kw_only = {"id": "kw", "similarity": 0.2, "rrf_score": 0.033}
    vec = {"id": "v", "similarity": 0.8, "rrf_score": 0.016}
    merged = subagents.merge_results([[kw_only, vec]], top_k=5)
    assert [c["id"] for c in merged] == ["kw", "v"]


def test_merge_keeps_best_copy_and_appends_idless():
    weak = {"id": "a", "rerank_score": 0.1}
    strong = {"id": "a", "rerank_score": 0.9}
    merged = subagents.merge_results([[weak], [strong], [{"content": "no id"}]], top_k=5)
    assert merged[0]["rerank_score"] == 0.9
    assert merged[-1] == {"content": "no id"}
    assert len(merged) == 2


def test_merge_cuts_to_top_k():
    assert len(subagents.merge_results([rows(4, "a"), rows(4, "b")], top_k=5)) == 5


def test_parallel_search_uses_shared_path(monkeypatch):
    monkeypatch.setattr(subagents, "embed_texts", lambda s, qs: [[float(i)] for i in range(len(qs))])
    db = FakeDB(fn=lambda p: rows(3, prefix=p["query_text"]))
    out = asyncio.run(subagents.parallel_search(db, make_settings(), ["q1", "q2"],
                                                SearchFilters(document_type="policy")))
    assert len(db.calls) == 2
    assert all(p["filter_document_type"] == "policy" and p["min_similarity"] == 0.3
               for _, p in db.calls)
    assert {c["id"] for c in out} == {"q10", "q11", "q12", "q20", "q21"}


def test_parallel_search_embeds_all_subqueries_in_one_call(monkeypatch):
    # Plan 8: one batch embedding call for N sub-queries (rate-limit friendly), not N calls.
    embed_calls = []

    def fake_embed(s, qs):
        embed_calls.append(list(qs))
        return [[float(i)] for i in range(len(qs))]

    monkeypatch.setattr(subagents, "embed_texts", fake_embed)
    db = FakeDB(fn=lambda p: rows(1, prefix=p["query_text"]))
    asyncio.run(subagents.parallel_search(db, make_settings(), ["a", "b", "c"]))
    assert embed_calls == [["a", "b", "c"]]
    # each sub-query's search gets its own vector (calls may finish in any order)
    assert {p["query_text"]: p["query_embedding"] for _, p in db.calls} == {
        "a": [0.0], "b": [1.0], "c": [2.0]}


def test_parallel_search_runs_lookups_concurrently(monkeypatch):
    # Plan 8: N DB lookups run at the same time, so 3 x 0.3 s lookups take ~0.3 s, not ~0.9 s.
    import time
    monkeypatch.setattr(subagents, "embed_texts", lambda s, qs: [[0.0] for _ in qs])

    def slow(p):
        time.sleep(0.3)
        return rows(1, prefix=p["query_text"])

    t0 = time.perf_counter()
    out = asyncio.run(subagents.parallel_search(FakeDB(fn=slow), make_settings(), ["a", "b", "c"]))
    elapsed = time.perf_counter() - t0
    assert len(out) == 3
    assert elapsed < 0.75, f"lookups ran one after another ({elapsed:.2f} s)"


def test_parallel_search_survives_one_failing_subquery(monkeypatch):
    monkeypatch.setattr(subagents, "embed_texts", lambda s, qs: [[0.0] for _ in qs])

    def fn(p):
        if p["query_text"] == "bad":
            raise RuntimeError("db down")
        return rows(2, prefix="ok")

    out = asyncio.run(subagents.parallel_search(FakeDB(fn=fn), make_settings(), ["bad", "good"]))
    assert [c["id"] for c in out] == ["ok0", "ok1"]


# ---------- retrieval_check helpers ----------

def test_answer_rank_needs_every_group():
    from evals.retrieval_check import answer_rank
    chunks = [{"content": "Staff accrue 24 days."}, {"content": "Carry over five days until 31 March."}]
    assert answer_rank(chunks, [["24"]]) == 1
    assert answer_rank(chunks, [["5", "five"], ["31 march"]]) == 2
    assert answer_rank(chunks, [["24"], ["31 march"]]) is None
    assert answer_rank(chunks, [["240"]]) is None


def test_score_mode_and_floor():
    from evals.retrieval_check import score_mode, suggest_floor
    s = score_mode([{"source_hit": True, "answer_rank": 1}, {"source_hit": False, "answer_rank": None},
                    {"source_hit": True, "answer_rank": 2}, {"source_hit": True, "answer_rank": 4}])
    assert s["source_hit"] == 0.75 and s["answer_hit"] == 0.75
    assert s["mrr"] == pytest.approx((1 + 0.5 + 0.25) / 4)
    f = suggest_floor([0.71, 0.65, 0.80], [0.55, 0.62, 0.70])
    assert f["floor"] == 0.63 and f["abstain_cases_emptied"] == 2
    assert suggest_floor([], [0.5])["floor"] == 0.0


def test_parallel_search_reranks_once_with_original_query(monkeypatch):
    calls = []

    class OneCallCohere:
        class ClientV2:
            def __init__(self, api_key, **kwargs):
                pass

            def rerank(self, model, query, documents, top_n):
                calls.append((query, len(documents)))
                return SimpleNamespace(results=[SimpleNamespace(index=i, relevance_score=0.9 - i * 0.1)
                                                for i in range(top_n)])

    monkeypatch.setattr(retrieval, "cohere", OneCallCohere)
    retrieval._cohere_client.cache_clear()
    monkeypatch.setattr(subagents, "embed_texts", lambda s, qs: [[0.0] for _ in qs])
    db = FakeDB(fn=lambda p: rows(p["match_count"], prefix=p["query_text"]))
    s = make_settings(reranker_enabled=True)
    out = asyncio.run(subagents.parallel_search(db, s, ["a", "b", "c"], rerank_query="original"))
    retrieval._cohere_client.cache_clear()
    assert all(p["match_count"] == 20 for _, p in db.calls)     # each sub-query fetches the pool
    assert calls == [("original", 20)]                          # one rerank, merged pool cut to 20
    assert len(out) == 5 and "rerank_score" in out[0]


def test_search_with_vector_limit_without_rerank():
    db = FakeDB(fn=lambda p: rows(p["match_count"]))
    out = retrieval.search_with_vector(db, make_settings(), "q", [0.1], rerank=False, limit=12)
    assert db.calls[0][1]["match_count"] == 12 and len(out) == 12


def test_filename_filter_ignores_separators():
    p = retrieval.rpc_params(make_settings(), "q", [0.1], SearchFilters(filename=" Alice in  Wonderland "))
    assert p["filter_filename"] == "Alice%in%Wonderland"
    p = retrieval.rpc_params(make_settings(), "q", [0.1], SearchFilters(filename="brightwater_employee-handbook.pdf"))
    assert p["filter_filename"] == "brightwater%employee%handbook.pdf"


def test_parallel_search_retries_a_dropped_connection(monkeypatch):
    monkeypatch.setattr(subagents, "embed_texts", lambda s, qs: [[0.0] for _ in qs])
    attempts = {"n": 0}

    def fn(p):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("Server disconnected")
        return rows(2)

    out = asyncio.run(subagents.parallel_search(FakeDB(fn=fn), make_settings(), ["q"]))
    assert attempts["n"] == 2 and [c["id"] for c in out] == ["c0", "c1"]


def test_empty_search_tells_model_to_answer():
    from app.services.llm import format_results
    msg = format_results([])
    assert "do not contain" in msg and "query_data" in msg
