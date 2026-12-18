"""Text-to-SQL tool: execute user-scoped SELECT queries against the documents table."""
import json
import re

from supabase import Client

# Schema description fed to the LLM so it can write valid SQL
SCHEMA_HINT = """
Table: public.documents (read-only, automatically filtered to the current user's rows)
Columns:
  id              uuid
  filename        text          -- original upload filename
  status          text          -- 'pending' | 'processing' | 'completed' | 'failed'
  chunk_count     integer       -- number of text chunks extracted
  size_bytes      bigint
  document_type   text          -- e.g. 'resume', 'report', 'contract', 'article', 'notes', 'other'
  topics          text[]        -- array of topic tags extracted by LLM
  doc_date        date          -- document date extracted by LLM (may be null)
  language        text          -- 2-letter language code (may be null)
  metadata_status text          -- 'pending' | 'extracted' | 'failed'
  created_at      timestamptz
  updated_at      timestamptz

Only use standard PostgreSQL. No subqueries on other tables. The user_id filter is applied automatically.
""".strip()

_DISALLOWED = re.compile(
    r"\b(insert|update|delete|drop|truncate|alter|create|grant|revoke|execute|copy)\b",
    re.IGNORECASE,
)


def _validate(sql: str) -> None:
    normalised = sql.strip().lower()
    if not normalised.startswith("select"):
        raise ValueError("Only SELECT statements are allowed")
    if _DISALLOWED.search(sql):
        raise ValueError("Disallowed keyword in query")


def run_query(db: Client, sql: str) -> str:
    """Validate and run a SELECT query via the run_user_query RPC. Returns JSON string."""
    try:
        _validate(sql)
    except ValueError as exc:
        return f"Query rejected: {exc}"
    try:
        res = db.rpc("run_user_query", {"sql": sql}).execute()
        rows = res.data or []
        if not rows:
            return "No results found."
        return json.dumps(rows, default=str)
    except Exception as exc:
        return f"Query failed: {exc}"
