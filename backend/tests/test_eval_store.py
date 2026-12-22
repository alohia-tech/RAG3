"""Plan 13: eval page helpers and API router (fake in-memory Supabase, fake run_case; no network)."""
import csv
import io
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from evals import store
from evals.schema import CaseResult, EvalCase, JudgeVerdict, RuleResult


def _raw(i, **kw):
    return {"id": kw.pop("id", f"c{i}"), "category": kw.pop("category", "answerable"),
            "question": kw.pop("question", f"Question {i}?"),
            "expect": {"reference": kw.pop("reference", f"Answer {i}"), **kw}}


# ---------- pure helpers ----------

def test_validate_cases_limits_and_ids():
    cases = store.validate_cases([_raw(1, id=""), _raw(2, id="dup"), _raw(3, id="dup"),
                                  _raw(4, should_abstain=True, must_contain=[["x"]])])
    assert [c.id for c in cases] == ["q1", "dup", "dup-2", "c4"]
    assert cases[3].expect.must_contain == []
    for bad, msg in [([], "at least one"), ([_raw(i) for i in range(101)], "At most 100"),
                     ([_raw(1, question="x" * 1001)], "longer than"),
                     ([_raw(1, category="weird")], "Question 1"),
                     ([_raw(1, question="  ")], "required")]:
        with pytest.raises(ValueError, match=msg):
            store.validate_cases(bad)


def test_next_index():
    assert store.next_index(5, [0, 1, 3]) == 2
    assert store.next_index(2, {0, 1}) is None


def _res(cid, passed, answer="a", context_len=0):
    return CaseResult(case_id=cid, category="answerable", question="q", answer=answer, latency_s=1.0,
                      sources=["s.pdf"], context=[{"tool": "search_documents", "text": "x" * context_len}],
                      rules=RuleResult(passed=passed), judge=JudgeVerdict(correct=passed, faithful=True,
                                                                          reason="because, \"quoted\""))


def test_trim_result_caps_context_and_roundtrips():
    data = store.trim_result(_res("a", True, context_len=50_000))
    assert sum(len(c["text"]) for c in data["context"]) == store.MAX_STORED_CONTEXT_CHARS
    assert CaseResult.model_validate(data).correct


def test_summary_from_rows_matches_summarize():
    from evals.runner import summarize
    cases = [EvalCase.model_validate(_raw(i)) for i in range(3)]
    results = [_res("c0", True), _res("c1", False), _res("c2", True)]
    rows = [{"case_index": i, "result": store.trim_result(r)} for i, r in reversed(list(enumerate(results)))]
    assert store.summary_from_rows("r", cases, rows, True) == summarize("r", cases, results, True)


def test_results_to_csv():
    cases = [EvalCase.model_validate(_raw(i, question=f'Q{i}, "with" comma')) for i in range(3)]
    rows = [{"case_index": 0, "result": store.trim_result(_res("c0", True, answer="24 days"))},
            {"case_index": 2, "result": store.trim_result(_res("c2", False))}]
    parsed = list(csv.reader(io.StringIO(store.results_to_csv(cases, rows))))
    assert parsed[0][:4] == ["#", "question", "expected_answer", "result"]
    assert parsed[1][1] == 'Q0, "with" comma' and parsed[1][3] == "pass" and parsed[1][4] == "24 days"
    assert parsed[2][3] == "not run" and parsed[3][3] == "fail"
    assert parsed[1][7] == 'because, "quoted"'


# ---------- fake Supabase ----------

class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.filters = db, table, []
        self.op, self.payload, self._order, self._limit = "select", None, None, None

    def select(self, *_):
        self.op = "select"
        return self

    def insert(self, row):
        self.op, self.payload = "insert", row
        return self

    def update(self, row):
        self.op, self.payload = "update", row
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, col, val):
        self.filters.append(lambda r: str(r.get(col)) == str(val))
        return self

    def in_(self, col, vals):
        vals = {str(v) for v in vals}
        self.filters.append(lambda r: str(r.get(col)) in vals)
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _match(self):
        return [r for r in self.db.tables[self.table] if all(f(r) for f in self.filters)]

    def execute(self):
        rows = self.db.tables[self.table]
        if self.op == "insert":
            row = {"id": str(uuid.uuid4()), "created_at": f"t{len(rows)}", **self.payload}
            if self.table == "eval_results" and any(
                    r["run_id"] == row["run_id"] and r["case_index"] == row["case_index"] for r in rows):
                raise Exception("duplicate key value violates unique constraint (23505)")
            rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self.op == "update":
            hit = self._match()
            for r in hit:
                r.update(self.payload)
            return SimpleNamespace(data=[dict(r) for r in hit])
        if self.op == "delete":
            hit = self._match()
            self.db.tables[self.table] = [r for r in rows if r not in hit]
            if self.table == "eval_runs":   # on delete cascade
                ids = {r["id"] for r in hit}
                self.db.tables["eval_results"] = [r for r in self.db.tables["eval_results"]
                                                  if r["run_id"] not in ids]
            return SimpleNamespace(data=hit)
        out = [dict(r) for r in self._match()]
        if self._order:
            out.sort(key=lambda r: r.get(self._order[0]), reverse=self._order[1])
        return SimpleNamespace(data=out[: self._limit] if self._limit else out)


class FakeDB:
    def __init__(self):
        self.tables = {"eval_sets": [], "eval_runs": [], "eval_results": [], "documents": []}

    def table(self, name):
        return FakeQuery(self, name)


@pytest.fixture
def api(monkeypatch):
    from app.auth import CurrentUser, get_current_user
    from app.config import get_settings
    from app.deps import get_db
    from app.main import app
    from app.routers import evals as router
    from app.routers.chat import get_openai

    db = FakeDB()
    user = {"id": "user-a"}
    calls = []

    async def fake_run_case(case, ctx, langsmith_extra=None):
        calls.append((case.id, ctx.judge_model, ctx.tools.web_search is not None))
        return _res(case.id, passed=case.id != "c1", answer=f"answer to {case.id}")

    monkeypatch.setattr(router, "run_case", fake_run_case)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=user["id"], token="t")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_openai] = lambda: None
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(eval_judge_model="", llm_model="m")
    try:
        yield SimpleNamespace(client=TestClient(app), db=db, user=user, calls=calls)
    finally:
        app.dependency_overrides.clear()


def _start(api, n=3, **opts):
    r = api.client.post("/api/evals/runs", json={"name": "Test", "cases": [_raw(i) for i in range(n)], **opts})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_run_completes_and_stores_summary(api):
    run_id = _start(api, judge=False, web=False)
    for i in range(3):
        body = api.client.post(f"/api/evals/runs/{run_id}/cases/{i}").json()
        assert body["index"] == i and body["done"] == (i == 2)
    assert body["summary"]["accuracy"] == pytest.approx(0.667, abs=0.001)
    assert api.calls[0] == ("c0", None, False)        # judge off, web off passed through
    run = api.client.get(f"/api/evals/runs/{run_id}").json()
    assert run["status"] == "completed" and run["next_index"] is None and len(run["results"]) == 3
    listed = api.client.get("/api/evals/runs").json()
    assert listed[0]["done"] == 3
    export = api.client.get(f"/api/evals/runs/{run_id}/export.csv")
    assert export.status_code == 200 and "answer to c0" in export.text


def test_same_question_twice_conflicts(api):
    run_id = _start(api)
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/0").status_code == 200
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/0").status_code == 409
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/9").status_code == 400


def test_stop_and_resume(api):
    run_id = _start(api)
    api.client.post(f"/api/evals/runs/{run_id}/cases/0")
    stopped = api.client.post(f"/api/evals/runs/{run_id}/stop").json()
    assert stopped["status"] == "stopped" and stopped["summary"]["cases"] == 1
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/1").status_code == 409
    resumed = api.client.post(f"/api/evals/runs/{run_id}/resume").json()
    assert resumed["next_index"] == 1
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/1").status_code == 200


def test_other_users_run_is_not_found(api):
    run_id = _start(api)
    api.user["id"] = "user-b"
    assert api.client.get(f"/api/evals/runs/{run_id}").status_code == 404
    assert api.client.post(f"/api/evals/runs/{run_id}/cases/0").status_code == 404
    assert api.client.get("/api/evals/runs").json() == []


def test_delete_run_removes_results(api):
    run_id = _start(api)
    api.client.post(f"/api/evals/runs/{run_id}/cases/0")
    assert api.client.delete(f"/api/evals/runs/{run_id}").status_code == 204
    assert api.db.tables["eval_runs"] == [] and api.db.tables["eval_results"] == []


def test_sets_crud(api):
    created = api.client.post("/api/evals/sets", json={"name": " Mine ", "cases": [_raw(1)]}).json()
    assert created["name"] == "Mine"
    upd = api.client.put(f"/api/evals/sets/{created['id']}", json={"name": "Renamed", "cases": [_raw(1), _raw(2)]})
    assert upd.status_code == 200 and len(upd.json()["cases"]) == 2
    assert api.client.get("/api/evals/sets").json()[0]["name"] == "Renamed"
    assert api.client.post("/api/evals/sets", json={"name": "x", "cases": []}).status_code == 400
    assert api.client.delete(f"/api/evals/sets/{created['id']}").status_code == 204
    assert api.client.get("/api/evals/sets").json() == []


def test_import_csv_and_sample_and_template(api):
    ok = api.client.post("/api/evals/import",
                         files={"file": ("mine.csv", b"question,expected_answer,not_in_docs\nQ?,A,yes\n", "text/csv")})
    assert ok.status_code == 200 and ok.json()["cases"][0]["expect"]["should_abstain"] is True
    bad = api.client.post("/api/evals/import",
                          files={"file": ("bad.csv", b"question,expected_answer\nQ?,\n", "text/csv")})
    assert bad.status_code == 400 and "row 2" in bad.json()["detail"]
    assert len(api.client.get("/api/evals/sample").json()["cases"]) == 29  # 26 + 3 plan-15 cases
    assert api.client.get("/api/evals/template.csv").text.startswith("question,expected_answer")


def test_missing_table_returns_readable_503(api, monkeypatch):
    from postgrest.exceptions import APIError

    def boom(*a, **k):
        raise APIError({"message": "Could not find the table 'public.eval_sets' in the schema cache",
                        "code": "PGRST205", "hint": None, "details": None})

    monkeypatch.setattr(api.db, "table", boom)
    r = api.client.get("/api/evals/sets")
    assert r.status_code == 503 and "0008_evals.sql" in r.json()["detail"]
