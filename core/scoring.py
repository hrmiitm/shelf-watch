"""Benchmark scoring against dataset labels (labels never reach a model)."""

from __future__ import annotations

import csv
import io
from dataclasses import asdict, dataclass

from core.dataset import Case
from core.schema import CaseResult


@dataclass
class CaseScore:
    case_id: str
    expected_alert: bool | None
    predicted_alert: bool
    outcome: str  # TP | FP | FN | TN | "" (no label)
    primary_zone_id: str | None
    primary_flagged: bool | None  # alert cases only
    other_zones_flagged: int  # alert cases: flagged zones other than the primary
    flagged_zones: str
    max_score: float | None
    zone_errors: int
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


def score_case(case: Case, result: CaseResult) -> CaseScore:
    flagged = [z.zone_id for z in result.zones if z.foreign_item]
    pred = bool(flagged)
    exp = case.expected_alert
    outcome = (
        "" if exp is None else {(True, True): "TP", (False, True): "FP", (True, False): "FN"}.get((exp, pred), "TN")
    )
    primary_flagged = None
    others = 0
    if exp and case.primary_zone_id:
        primary_flagged = case.primary_zone_id in flagged
        others = len([z for z in flagged if z != case.primary_zone_id])
    scores = [z.score for z in result.zones if z.score is not None]
    return CaseScore(
        case_id=case.case_id,
        expected_alert=exp,
        predicted_alert=pred,
        outcome=outcome,
        primary_zone_id=case.primary_zone_id,
        primary_flagged=primary_flagged,
        other_zones_flagged=others,
        flagged_zones=" ".join(flagged),
        max_score=max(scores) if scores else None,
        zone_errors=sum(1 for z in result.zones if z.error),
        latency_ms=result.totals.latency_ms,
        input_tokens=result.totals.input_tokens,
        output_tokens=result.totals.output_tokens,
        cost_usd=result.totals.cost_usd,
    )


@dataclass
class Summary:
    cases: int
    alert_cases: int
    no_alert_cases: int
    tp: int
    fp: int
    fn: int
    tn: int
    primary_zone_hits: int
    wrong_other_zones: int
    cases_with_errors: int
    mean_latency_ms: float
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    estimated: bool


def summarize(scores: list[CaseScore], estimated: bool) -> Summary:
    n = len(scores) or 1
    costs = [s.cost_usd for s in scores]
    return Summary(
        cases=len(scores),
        alert_cases=sum(1 for s in scores if s.expected_alert),
        no_alert_cases=sum(1 for s in scores if s.expected_alert is False),
        tp=sum(s.outcome == "TP" for s in scores),
        fp=sum(s.outcome == "FP" for s in scores),
        fn=sum(s.outcome == "FN" for s in scores),
        tn=sum(s.outcome == "TN" for s in scores),
        primary_zone_hits=sum(1 for s in scores if s.primary_flagged),
        wrong_other_zones=sum(s.other_zones_flagged for s in scores),
        cases_with_errors=sum(1 for s in scores if s.zone_errors),
        mean_latency_ms=round(sum(s.latency_ms for s in scores) / n, 1),
        input_tokens=sum(s.input_tokens for s in scores),
        output_tokens=sum(s.output_tokens for s in scores),
        cost_usd=None if any(c is None for c in costs) else round(sum(c or 0 for c in costs), 6),
        estimated=estimated,
    )


def to_csv(scores: list[CaseScore]) -> str:
    buf = io.StringIO()
    rows = [asdict(s) for s in scores]
    w = csv.DictWriter(buf, fieldnames=list(rows[0]) if rows else ["case_id"])
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def to_markdown(summary: Summary, scores: list[CaseScore], header: dict[str, str]) -> str:
    s = summary
    est = " (estimated, dry run)" if s.estimated else ""
    cost = "n/a (no price in config.yaml)" if s.cost_usd is None else f"${s.cost_usd:.4f}"
    lines = [f"# Benchmark {header.get('run_id', '')}", ""]
    lines += [f"- {k}: `{v}`" for k, v in header.items() if k != "run_id"]
    if s.estimated:
        lines += [
            "",
            "> Dry run: no model was called, so there are no predictions. Only tokens and cost are meaningful.",
        ]
    lines += [
        "",
        "## Case level",
        "",
        f"- Foreign cases caught: **{s.tp} of {s.alert_cases}**",
        f"- False alerts: **{s.fp} of {s.no_alert_cases}** no-alert cases",
        f"- TP {s.tp} / FP {s.fp} / FN {s.fn} / TN {s.tn}",
        f"- Cases with zone errors: {s.cases_with_errors}",
        "",
        "## Zone level (alert cases)",
        "",
        f"- Primary zone flagged: **{s.primary_zone_hits} of {s.alert_cases}**",
        f"- Other zones wrongly flagged: {s.wrong_other_zones}",
        "",
        "## Cost and speed" + est,
        "",
        f"- Mean latency per case: {s.mean_latency_ms:.0f} ms",
        f"- Tokens: {s.input_tokens} in / {s.output_tokens} out",
        f"- Cost: {cost}" + (f" (~${s.cost_usd / max(s.cases, 1):.5f} per case)" if s.cost_usd else ""),
        "",
        "## Cases",
        "",
        "| case | expected | predicted | outcome | primary | primary flagged | flagged | max score | errors |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in scores:
        ms = "" if c.max_score is None else f"{c.max_score:.2f}"
        lines.append(
            f"| {c.case_id} | {_b(c.expected_alert)} | {_b(c.predicted_alert)} | {c.outcome} | "
            f"{c.primary_zone_id or ''} | {_b(c.primary_flagged)} | {c.flagged_zones} | {ms} "
            f"| {c.zone_errors} |"
        )
    return "\n".join(lines) + "\n"


def _b(v: bool | None) -> str:
    return "" if v is None else ("yes" if v else "no")
