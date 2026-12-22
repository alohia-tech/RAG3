"""Compare two eval runs question by question (pre/post analysis).

    python -m evals.compare_runs BEFORE AFTER [--out FILE]
    python -m evals.compare_runs 20261221T181632Z 20261222T083624Z

BEFORE / AFTER are run ids or paths to report .json files in evals/reports/.
Writes a Markdown report (default evals/reports/compare-<before>-vs-<after>.md) with:
  - summary metrics side by side with the change
  - every question: verdict before/after (FIXED / REGRESSED / same), both answers,
    tools used, sources, judge verdict and the failure reason
No network calls: it only reads the two report files.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPORTS_DIR = Path(__file__).with_name("reports")
METRICS = [
    ("accuracy", "Accuracy (fact questions)", True),
    ("hallucination_rate", "Hallucination rate", False),
    ("abstention_recall", "Abstention recall", True),
    ("citation_rate", "Citation rate", True),
    ("false_refusals", "False refusals", False),
    ("median_latency_s", "Median latency (s)", False),
]


def load(ref: str) -> tuple[str, dict]:
    p = Path(ref)
    if not p.exists():
        p = REPORTS_DIR / (ref if ref.endswith(".json") else f"{ref}.json")
    if not p.exists():
        raise SystemExit(f"Report not found: {ref} (looked in {REPORTS_DIR})")
    return p.stem, json.loads(p.read_text(encoding="utf-8"))


def passed(r: dict | None) -> bool | None:
    if r is None:
        return None
    rules = r.get("rules") or {}
    return bool(rules.get("passed"))


def reason(r: dict) -> str:
    rules = r.get("rules") or {}
    bits = []
    if not (r.get("answer") or "").strip():
        bits.append("empty answer")
    if rules.get("missing"):
        bits.append("missing " + "; ".join("/".join(g) for g in rules["missing"]))
    if rules.get("forbidden_found"):
        bits.append("said " + ", ".join(rules["forbidden_found"]))
    if rules.get("source_ok") is False:
        bits.append("wrong source")
    judge = r.get("judge") or {}
    if judge and judge.get("faithful") is False:
        bits.append("unsupported: " + "; ".join(judge.get("unsupported_claims") or [])[:200])
    if r.get("routed_to_sql_shortcut"):
        bits.append("SQL shortcut")
    if r.get("error"):
        bits.append(f"error: {str(r['error'])[:120]}")
    return ", ".join(bits) or "-"


def fmt(v, pct: bool) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:.0f}%" if pct else f"{v:g}"


def one_line(text: str, limit: int = 400) -> str:
    t = " ".join((text or "").split()).replace("|", "\\|")
    return (t[: limit - 1] + "…") if len(t) > limit else (t or "*(empty)*")


def build(before_id: str, before: dict, after_id: str, after: dict) -> tuple[str, dict]:
    b = {r["case_id"]: r for r in before["results"]}
    a = {r["case_id"]: r for r in after["results"]}
    ids = list(dict.fromkeys(list(b) + list(a)))
    counts = {"FIXED": 0, "REGRESSED": 0, "still passing": 0, "still failing": 0, "only in one run": 0}

    lines = [f"# Eval comparison: `{before_id}` → `{after_id}`", "", "## Summary", "",
             "| Metric | Before | After | Change |", "|---|---|---|---|"]
    sb, sa = before.get("summary", {}), after.get("summary", {})
    for key, label, higher_is_better in METRICS:
        vb, va = sb.get(key), sa.get(key)
        pct = key not in ("false_refusals", "median_latency_s")
        if vb is None or va is None:
            change = ""
        else:
            d = va - vb
            better = (d > 0) == higher_is_better
            change = "same" if abs(d) < 1e-9 else (
                f"{'+' if d > 0 else ''}{d * 100:.0f} pts" if pct else f"{'+' if d > 0 else ''}{d:g}"
            ) + ("" if abs(d) < 1e-9 else (" ✅" if better else " ⚠️"))
        lines.append(f"| {label} | {fmt(vb, pct)} | {fmt(va, pct)} | {change} |")

    rows = []
    for cid in ids:
        rb, ra = b.get(cid), a.get(cid)
        pb, pa = passed(rb), passed(ra)
        if rb is None or ra is None:
            verdict = "only in one run"
        elif pa and not pb:
            verdict = "FIXED"
        elif pb and not pa:
            verdict = "REGRESSED"
        else:
            verdict = "still passing" if pa else "still failing"
        counts[verdict] += 1
        rows.append((cid, rb, ra, pb, pa, verdict))

    lines += ["", "Questions: " + ", ".join(f"{k} {v}" for k, v in counts.items() if v), "",
              "## Per question", "",
              "| Case | Category | Before | After | Change | Reason after |", "|---|---|---|---|---|---|"]
    order = {"REGRESSED": 0, "FIXED": 1, "still failing": 2, "only in one run": 3, "still passing": 4}
    for cid, rb, ra, pb, pa, verdict in sorted(rows, key=lambda r: order[r[5]]):
        cat = (ra or rb).get("category", "")
        lines.append(f"| {cid} | {cat} | {'PASS' if pb else 'FAIL' if pb is False else '-'} | "
                     f"{'PASS' if pa else 'FAIL' if pa is False else '-'} | "
                     f"{'**' + verdict + '**' if verdict in ('FIXED', 'REGRESSED') else verdict} | "
                     f"{reason(ra) if ra else '-'} |")

    lines += ["", "## Answers side by side", ""]
    for cid, rb, ra, pb, pa, verdict in sorted(rows, key=lambda r: order[r[5]]):
        any_r = ra or rb
        lines += [f"### {cid} — {verdict}", "", f"**Q:** {any_r['question']}", ""]
        for label, r, p in (("Before", rb, pb), ("After", ra, pa)):
            if r is None:
                lines.append(f"- **{label}:** not in this run")
                continue
            judge = r.get("judge") or {}
            jtxt = (f" · judge: {'correct' if judge.get('correct') else 'wrong'}, "
                    f"{'faithful' if judge.get('faithful') else 'NOT faithful'}") if judge else ""
            lines.append(f"- **{label}** ({'PASS' if p else 'FAIL'}; tools: {', '.join(r.get('tools_used') or []) or 'none'}; "
                         f"sources: {', '.join(r.get('sources') or []) or 'none'}{jtxt})  ")
            lines.append(f"  {one_line(r.get('answer', ''))}")
            if not p:
                lines.append(f"  *Why it failed:* {reason(r)}")
        lines.append("")
    return "\n".join(lines) + "\n", counts


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--out")
    args = p.parse_args(argv)
    before_id, before = load(args.before)
    after_id, after = load(args.after)
    md, counts = build(before_id, before, after_id, after)
    out = Path(args.out) if args.out else REPORTS_DIR / f"compare-{before_id}-vs-{after_id}.md"
    out.write_text(md, encoding="utf-8")
    # Console: the summary and per-question table only
    print(md.split("## Answers side by side")[0])
    print(f"Full report with both answers per question: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
