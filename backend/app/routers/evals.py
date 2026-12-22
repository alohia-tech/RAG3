"""Eval page API (plan 13): question sets, runs, one-question-at-a-time execution, export.

The browser drives a run by calling POST /runs/{id}/cases/{index} once per question with a fresh
token, so long runs never outlive a JWT and no background worker is needed. Every query is scoped
to the logged-in user (RLS plus explicit user_id filters).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response
from openai import AsyncOpenAI
from pydantic import BaseModel
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.deps import get_db
from app.routers.chat import get_openai
from app.services.chat_context import build_turn_tools
from evals import store
from evals.runner import EvalContext, run_case
from evals.schema import CASES_PATH, EvalCase, load_cases, parse_csv_cases

router = APIRouter(prefix="/api/evals", tags=["evals"])

MAX_CSV_BYTES = 1024 * 1024
TEMPLATE_PATH = CASES_PATH.with_name("cases_template.csv")
RUN_LIST_COLS = "id, name, status, total, summary, options, created_at, finished_at"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cases_or_400(raw: list) -> list[EvalCase]:
    try:
        return store.validate_cases(raw)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _dump(cases: list[EvalCase]) -> list[dict]:
    return [c.model_dump() for c in cases]


def _get_run(db: Client, user_id: str, run_id: str) -> dict:
    rows = db.table("eval_runs").select("*").eq("id", run_id).eq("user_id", user_id).execute().data
    if not rows:
        raise HTTPException(404, "Run not found")
    return rows[0]


def _result_rows(db: Client, user_id: str, run_id: str) -> list[dict]:
    return (db.table("eval_results").select("case_index, passed, result")
            .eq("run_id", run_id).eq("user_id", user_id).order("case_index").execute().data or [])


def _summary(run: dict, rows: list[dict]) -> dict:
    cases = [EvalCase.model_validate(c) for c in run["cases"]]
    judged = bool((run.get("options") or {}).get("judge", True))
    return store.summary_from_rows(run["id"], cases, rows, judged).model_dump()


# ---------- questions ----------

@router.get("/sample")
def sample_cases(user: CurrentUser = Depends(get_current_user)) -> dict:
    return {"cases": _dump(load_cases())}


@router.get("/template.csv")
def template_csv(user: CurrentUser = Depends(get_current_user)) -> Response:
    return Response(TEMPLATE_PATH.read_bytes(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="eval_questions_template.csv"'})


@router.post("/import")
async def import_csv(file: UploadFile = File(...), user: CurrentUser = Depends(get_current_user)) -> dict:
    """Parse an uploaded CSV of questions. Nothing is saved; the page shows the rows for editing."""
    data = await file.read()
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(413, "CSV too large (max 1 MB)")
    try:
        cases = parse_csv_cases(data, file.filename or "upload.csv")
        cases = store.validate_cases(_dump(cases))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"cases": _dump(cases)}


class SetBody(BaseModel):
    name: str
    cases: list


@router.get("/sets")
def list_sets(user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> list[dict]:
    rows = (db.table("eval_sets").select("id, name, cases, updated_at").eq("user_id", user.id)
            .order("updated_at", desc=True).execute().data or [])
    return rows


@router.post("/sets")
def create_set(body: SetBody, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> dict:
    cases = _cases_or_400(body.cases)
    row = {"user_id": user.id, "name": store.validate_name(body.name, "My questions"), "cases": _dump(cases)}
    return db.table("eval_sets").insert(row).execute().data[0]


@router.put("/sets/{set_id}")
def update_set(set_id: str, body: SetBody, user: CurrentUser = Depends(get_current_user),
               db: Client = Depends(get_db)) -> dict:
    cases = _cases_or_400(body.cases)
    rows = (db.table("eval_sets")
            .update({"name": store.validate_name(body.name, "My questions"), "cases": _dump(cases),
                     "updated_at": _now()})
            .eq("id", set_id).eq("user_id", user.id).execute().data)
    if not rows:
        raise HTTPException(404, "Question set not found")
    return rows[0]


@router.delete("/sets/{set_id}", status_code=204)
def delete_set(set_id: str, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)):
    db.table("eval_sets").delete().eq("id", set_id).eq("user_id", user.id).execute()


# ---------- runs ----------

class RunBody(BaseModel):
    name: str | None = None
    set_id: str | None = None
    cases: list
    judge: bool = True
    web: bool = True


@router.post("/runs")
def create_run(body: RunBody, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> dict:
    cases = _cases_or_400(body.cases)
    row = {
        "user_id": user.id,
        "set_id": body.set_id or None,
        "name": store.validate_name(body.name, "Eval " + datetime.now().strftime("%d %b %H:%M")),
        "cases": _dump(cases),
        "options": {"judge": body.judge, "web": body.web},
        "status": "running",
        "total": len(cases),
    }
    return db.table("eval_runs").insert(row).execute().data[0]


@router.get("/runs")
def list_runs(user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> list[dict]:
    runs = (db.table("eval_runs").select(RUN_LIST_COLS).eq("user_id", user.id)
            .order("created_at", desc=True).limit(50).execute().data or [])
    if runs:
        done = (db.table("eval_results").select("run_id").eq("user_id", user.id)
                .in_("run_id", [r["id"] for r in runs]).execute().data or [])
        counts: dict[str, int] = {}
        for d in done:
            counts[d["run_id"]] = counts.get(d["run_id"], 0) + 1
        for r in runs:
            r["done"] = counts.get(r["id"], 0)
    return runs


@router.get("/runs/{run_id}")
def get_run(run_id: str, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> dict:
    run = _get_run(db, user.id, run_id)
    rows = _result_rows(db, user.id, run_id)
    run["results"] = rows
    run["next_index"] = store.next_index(run["total"], [r["case_index"] for r in rows])
    if run.get("summary") is None and rows:
        run["summary"] = _summary(run, rows)
    return run


@router.post("/runs/{run_id}/cases/{index}")
async def run_one_case(
    run_id: str,
    index: int,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client: AsyncOpenAI = Depends(get_openai),
) -> dict:
    """Run one question of a run and store its result."""
    run = _get_run(db, user.id, run_id)
    if run["status"] != "running":
        raise HTTPException(409, f"Run is {run['status']}")
    if not 0 <= index < run["total"]:
        raise HTTPException(400, "Question index out of range")
    existing = (db.table("eval_results").select("case_index").eq("run_id", run_id)
                .eq("user_id", user.id).eq("case_index", index).execute().data)
    if existing:
        raise HTTPException(409, "Question already answered in this run")

    case = EvalCase.model_validate(run["cases"][index])
    options = run.get("options") or {}
    ctx = EvalContext(
        client=client, settings=settings, user_id=user.id, db=db,
        tools=build_turn_tools(db, settings, user.id, web=options.get("web", True)),
        run_id=run_id,
        judge_model=(settings.eval_judge_model or settings.llm_model) if options.get("judge", True) else None,
    )
    result = await run_case(case, ctx, langsmith_extra={
        "metadata": {"eval_run": run_id, "case_id": case.id, "category": case.category},
        "tags": ["eval", "eval_ui"]})
    row = {"run_id": run_id, "user_id": user.id, "case_index": index, "passed": result.correct,
           "result": store.trim_result(result)}
    try:
        db.table("eval_results").insert(row).execute()
    except Exception as exc:  # unique(run_id, case_index): a parallel request got there first
        if "duplicate" in str(exc).lower() or "23505" in str(exc):
            raise HTTPException(409, "Question already answered in this run")
        raise

    rows = _result_rows(db, user.id, run_id)
    nxt = store.next_index(run["total"], [r["case_index"] for r in rows])
    summary = None
    if nxt is None:
        summary = _summary(run, rows)
        db.table("eval_runs").update({"status": "completed", "summary": summary, "finished_at": _now()}) \
            .eq("id", run_id).eq("user_id", user.id).execute()
    return {"index": index, "passed": result.correct, "result": row["result"], "next_index": nxt,
            "done": nxt is None, "summary": summary}


@router.post("/runs/{run_id}/stop")
def stop_run(run_id: str, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> dict:
    run = _get_run(db, user.id, run_id)
    if run["status"] != "running":
        return run
    rows = _result_rows(db, user.id, run_id)
    update = {"status": "stopped", "summary": _summary(run, rows) if rows else None, "finished_at": _now()}
    db.table("eval_runs").update(update).eq("id", run_id).eq("user_id", user.id).execute()
    return {**run, **update}


@router.post("/runs/{run_id}/resume")
def resume_run(run_id: str, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)) -> dict:
    run = _get_run(db, user.id, run_id)
    if run["status"] == "completed":
        raise HTTPException(409, "Run is already completed")
    rows = _result_rows(db, user.id, run_id)
    nxt = store.next_index(run["total"], [r["case_index"] for r in rows])
    if run["status"] == "stopped":
        db.table("eval_runs").update({"status": "running", "finished_at": None, "summary": None}) \
            .eq("id", run_id).eq("user_id", user.id).execute()
    return {"id": run_id, "status": "running", "next_index": nxt}


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: str, user: CurrentUser = Depends(get_current_user), db: Client = Depends(get_db)):
    db.table("eval_runs").delete().eq("id", run_id).eq("user_id", user.id).execute()


@router.get("/runs/{run_id}/export.csv")
def export_run(run_id: str, user: CurrentUser = Depends(get_current_user),
               db: Client = Depends(get_db)) -> PlainTextResponse:
    run = _get_run(db, user.id, run_id)
    cases = [EvalCase.model_validate(c) for c in run["cases"]]
    body = store.results_to_csv(cases, _result_rows(db, user.id, run_id))
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in run["name"])[:60] or "eval"
    return PlainTextResponse("\ufeff" + body, media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})
