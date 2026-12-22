"""Text-to-SQL tool: read-only queries over the current user's `documents` rows (Module 7).

The checks here mirror the `run_user_query` RPC (migration 0011), which enforces them again in
the database (plus an EXPLAIN check and a per-user CTE). Checking here first gives the model a
clear reason to fix its query without a database round trip.
"""
import json
import re

from supabase import Client

# Schema description fed to the LLM so it can write valid SQL
SCHEMA_HINT = """
Table: documents (read-only, already limited to the current user's rows)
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

Only the documents table, unqualified (no schema prefix), one SELECT statement, at most 50 rows.
""".strip()

MAX_ROWS = 50

_STRING = re.compile(r"'(?:[^']|'')*'")
_WRITE = re.compile(
    r"\b(insert|update|delete|merge|drop|truncate|alter|create|grant|revoke|execute|copy|call|do|into|"
    r"lock|set|reset|listen|notify|vacuum|analyze|comment|prepare|refresh|security)\b"
)
_SCHEMA = re.compile(
    r"\b(public|auth|storage|extensions|pg_catalog|information_schema|realtime|vault|graphql|"
    r"graphql_public|net|cron|pgsodium|supabase_functions|supabase_migrations)\s*\."
)
_BAD_FN = re.compile(r"\bpg_\w*|\b(set_config|current_setting|dblink\w*|lo_\w+|\w*_to_xml\w*|query_to_\w+|txid_\w+|version)\s*\(")
_CTE_NAME = re.compile(r"(?:\bwith|,)\s+([a-z_]\w*)\s+as\s*\(")
_TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-z_]\w*)\b(?!\s*\()")
_CALL = re.compile(r"\b([a-z_]\w*)\s*\(")

ALLOWED_TABLES = {"documents"}
# "from <column>" also appears inside extract(year from created_at) / trim(both from filename)
DOCUMENT_COLUMNS = {"id", "filename", "status", "chunk_count", "size_bytes", "document_type", "topics",
                    "doc_date", "language", "metadata_status", "created_at", "updated_at"}
# Other tables in this database: never queryable, even via comma joins the regex above misses
OTHER_TABLES = {"chunks", "threads", "messages", "users", "eval_sets", "eval_runs", "eval_results",
                "objects", "buckets", "identities", "sessions", "refresh_tokens", "secrets"}

ALLOWED_FUNCTIONS = {
    "count", "sum", "avg", "min", "max", "round", "floor", "ceil", "abs", "lower", "upper", "length",
    "trim", "coalesce", "nullif", "greatest", "least", "concat", "left", "right", "position",
    "substring", "split_part", "date_trunc", "date_part", "extract", "to_char", "now", "current_date",
    "age", "date", "array_length", "cardinality", "unnest", "string_agg", "array_agg",
    "array_to_string", "any", "all", "exists", "cast", "row_number", "rank", "dense_rank",
    "percentile_cont", "bool_or", "bool_and",
}
# Keywords that can be followed by "(" without being a function call
_PAREN_KEYWORDS = {
    "select", "from", "where", "and", "or", "not", "on", "in", "as", "by", "then", "else", "when",
    "case", "using", "having", "values", "with", "lateral", "distinct", "join", "over", "filter",
    "within", "partition", "is", "like", "ilike", "between", "array", "interval", "union", "except",
    "intersect", "limit", "offset", "asc", "desc", "end", "all",
}


def validate(sql: str) -> str:
    """Return the cleaned query, or raise ValueError with a reason the model can act on."""
    q = re.sub(r";\s*$", "", (sql or "").strip())
    scan = _STRING.sub("''", q).lower()
    if not scan:
        raise ValueError("Empty query")
    if ";" in scan:
        raise ValueError("Only one statement is allowed")
    if not re.match(r"(select|with)\b", scan):
        raise ValueError("Only SELECT statements are allowed")
    if "--" in scan or "/*" in scan or '"' in scan:
        raise ValueError("Comments and quoted identifiers are not allowed")
    if m := _WRITE.search(scan):
        raise ValueError(f"Disallowed keyword: {m.group(1)}")
    if _SCHEMA.search(scan):
        raise ValueError("Schema-qualified names are not allowed; query the documents table directly")
    if m := _BAD_FN.search(scan):
        raise ValueError(f"Disallowed function: {m.group(0).rstrip('( ')}")

    ctes = set(_CTE_NAME.findall(scan))
    for name in _TABLE_REF.findall(scan):
        if name not in ALLOWED_TABLES | ctes | DOCUMENT_COLUMNS and name not in _PAREN_KEYWORDS:
            raise ValueError(f"Only the documents table can be queried (found {name})")
    words = set(re.findall(r"[a-z_]\w*", scan))
    if found := words & OTHER_TABLES:
        raise ValueError(f"Only the documents table can be queried (found {sorted(found)[0]})")
    for name in _CALL.findall(scan):
        if name in ALLOWED_FUNCTIONS or name in _PAREN_KEYWORDS or name in ctes:
            continue
        raise ValueError(f"Function not allowed: {name}")
    return q


def run_query(db: Client, sql: str) -> str:
    """Validate and run a SELECT query via the run_user_query RPC. Returns a JSON string, or a
    message starting with "Query rejected" / "Query failed" the model can react to."""
    try:
        q = validate(sql)
    except ValueError as exc:
        return f"Query rejected: {exc}"
    try:
        res = db.rpc("run_user_query", {"sql": q}).execute()
        rows = res.data or []
        if not rows:
            return "No results found."
        return json.dumps(rows[:MAX_ROWS], default=str)
    except Exception as exc:
        msg = getattr(exc, "message", None) or str(exc)
        return f"Query failed: {msg}"[:500]
