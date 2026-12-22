"""Module 7: Text-to-SQL validation (mirrors the run_user_query RPC checks in migration 0011)."""
import json

import pytest

from app.services import sql_tool

ALLOWED = [
    "select count(*) from documents",
    "SELECT document_type, count(*) AS n FROM documents GROUP BY document_type ORDER BY n DESC;",
    "select filename from documents where doc_date >= '2024-01-01' and status = 'completed'",
    "select filename from documents where 'hr' = any(topics)",
    "with recent as (select filename, created_at from documents order by created_at desc limit 5) "
    "select filename from recent",
    "select filename, extract(year from created_at) as y from documents",
    "select d.filename from documents d where lower(d.filename) like '%resume%'",
    "select filename from documents where filename ilike '%update%'",  # keyword inside a string
    "select unnest(topics) as t, count(*) from documents group by t",
]

REJECTED = [
    ("select * from chunks", "documents table"),
    ("select * from public.documents", "Schema-qualified"),
    ("select email from auth.users", "Schema-qualified"),
    ("select d.filename from documents d join messages m on m.user_id = d.id", "documents table"),
    ("select filename from documents where id in (select document_id from threads)", "documents table"),
    ("select filename from documents, chunks", "documents table"),
    ("select pg_sleep(10)", "Disallowed function"),
    ("select set_config('role', 'service_role', true)", "Disallowed function"),
    ("select current_setting('request.jwt.claims')", "Disallowed function"),
    ("select 1; delete from documents", "one statement"),
    ("delete from documents", "Only SELECT"),
    ("with x as (delete from documents returning *) select * from x", "Disallowed keyword"),
    ("select * into copy_docs from documents", "Disallowed keyword"),
    ('select * from "chunks"', "quoted identifiers"),
    ("select * from documents -- comment", "Comments"),
    ("select md5(filename) from documents", "Function not allowed"),
    ("", "Empty"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_validate_allows_documents_queries(sql):
    assert sql_tool.validate(sql)


@pytest.mark.parametrize("sql,reason", REJECTED)
def test_validate_rejects(sql, reason):
    with pytest.raises(ValueError, match=reason):
        sql_tool.validate(sql)


class FakeDB:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def rpc(self, name, params):
        self.calls.append((name, params))
        rows = self.rows
        return type("Q", (), {"execute": lambda self_: type("R", (), {"data": rows})()})()


def test_run_query_rejected_never_reaches_db():
    db = FakeDB([])
    out = sql_tool.run_query(db, "select * from chunks")
    assert out.startswith("Query rejected") and db.calls == []


def test_run_query_runs_and_caps_rows():
    db = FakeDB([{"n": i} for i in range(80)])
    out = sql_tool.run_query(db, "select id as n from documents;")
    assert db.calls == [("run_user_query", {"sql": "select id as n from documents"})]
    assert len(json.loads(out)) == sql_tool.MAX_ROWS


def test_run_query_reports_db_error():
    class Boom(FakeDB):
        def rpc(self, name, params):
            raise RuntimeError("Only the documents table can be queried (found chunks)")
    assert sql_tool.run_query(Boom([]), "select 1 from documents").startswith("Query failed: Only the documents")
