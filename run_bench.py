"""Run many dataset cases, then score them.

Writes results/<run_id>/{run.json, raw/*.json, summary.csv, summary.md}.
Resumable: rerun with the same --run-id; finished cases are skipped and the run's
saved engine/settings are reused.

Examples:
  uv run python run_bench.py --engine decision --dry-run
  uv run python run_bench.py --engine vlm --mode pairs --cases 01,07,10
  uv run python run_bench.py --run-id <id>            # resume
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from core.cli import add_engine_args, choice_from_args, load_env, results_root, run_cli, settings_from_args
from core.config import ConfigError, dataset_dir
from core.dataset import load_cases, select_cases
from core.factory import Choice, build_engine
from core.images import load_image
from core.output import case_json_path, new_run_id, read_case, write_case
from core.pipeline import Engine
from core.prompts import PROMPTS_DIR
from core.schema import RunSettings
from core.scoring import score_case, summarize, to_csv, to_markdown


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", help="comma-separated case ids, e.g. 01,07,10 (default: all)")
    p.add_argument("--run-id", help="resume this run, or name a new one")
    p.add_argument("--redo-errors", action="store_true", help="rerun finished cases that have zone errors")
    p.add_argument("--budget-usd", type=float, help="stop starting new cases once this run's cost reaches this")
    add_engine_args(p, engine_required=False)
    return p.parse_args()


def _prompt_sha(choice: Choice, s: RunSettings) -> str:
    return hashlib.sha256((PROMPTS_DIR / f"{choice.engine}_{s.mode}.md").read_bytes()).hexdigest()


def load_or_create_run(a: argparse.Namespace, run_dir: Path, choice: Choice | None, s: RunSettings | None):
    """Return (choice, settings) for the run, saving them on first use and reusing them on resume."""
    meta = run_dir / "run.json"
    if meta.exists():
        saved = json.loads(meta.read_text(encoding="utf-8"))
        choice = Choice(saved["choice"]["engine"], saved["choice"]["model"])  # old runs also saved provider/route
        s = RunSettings.model_validate(saved["settings"])
        if saved["prompt_sha256"] != _prompt_sha(choice, s):
            raise ConfigError(f"prompt file changed since run {run_dir.name} started; use a new --run-id")
        print(f"resuming run {run_dir.name} with its saved settings")
        return choice, s
    if choice is None or s is None:
        raise ConfigError("--engine is required for a new run")
    run_dir.mkdir(parents=True, exist_ok=True)
    meta.write_text(
        json.dumps(
            {"choice": vars(choice), "settings": s.model_dump(), "prompt_sha256": _prompt_sha(choice, s)},
            indent=2,
        ),
        encoding="utf-8",
    )
    return choice, s


def run_cost(run_dir: Path) -> float:
    """Cost so far of every finished case in the run (cases without a price count as 0)."""
    return sum(read_case(p).totals.cost_usd or 0 for p in (run_dir / "raw").glob("*.json"))


async def run_cases(
    engine: Engine, cases, s: RunSettings, run_dir: Path, redo_errors: bool, budget_usd: float | None = None
) -> None:
    for i, case in enumerate(cases, 1):
        if budget_usd is not None and not s.dry_run and (spent := run_cost(run_dir)) >= budget_usd:
            print(f"budget reached: ${spent:.4f} >= ${budget_usd:.4f}; stopping before case {case.case_id}")
            return
        path = case_json_path(run_dir, case.case_id)
        if path.exists() and not (redo_errors and read_case(path).has_errors):
            print(f"[{i}/{len(cases)}] case {case.case_id}: done, skipped")
            continue
        t0 = time.perf_counter()
        try:
            result = await engine.analyze(
                load_image(case.baseline_path),
                load_image(case.current_path),
                case.zones,
                s,
                run_id=run_dir.name,
                case_id=case.case_id,
            )
        except Exception as e:  # keep going; the case stays unfinished and reruns on resume
            print(f"[{i}/{len(cases)}] case {case.case_id}: FAILED {type(e).__name__}: {e}")
            continue
        write_case(result, run_dir)
        flagged = " ".join(z.zone_id for z in result.zones if z.foreign_item) or "-"
        errors = sum(1 for z in result.zones if z.error)
        cost = "n/a" if result.totals.cost_usd is None else f"${result.totals.cost_usd:.5f}"
        print(
            f"[{i}/{len(cases)}] case {case.case_id}: flagged {flagged}"
            f"{f', {errors} zone errors' if errors else ''} ({time.perf_counter() - t0:.1f}s, {cost})"
        )


def main() -> None:
    a = parse_args()
    cfg, secrets = load_env()
    run_id = a.run_id
    run_dir = results_root(cfg, a) / run_id if run_id else None
    resuming = run_dir is not None and (run_dir / "run.json").exists()
    choice = settings = None
    if not resuming:
        if not a.engine:
            raise ConfigError("--engine is required for a new run")
        settings = settings_from_args(cfg, a)
        choice = choice_from_args(cfg, a)
        run_id = run_id or new_run_id(f"bench-{choice.engine}-{settings.mode}-")
        run_dir = results_root(cfg, a) / run_id
    assert run_dir is not None
    choice, settings = load_or_create_run(a, run_dir, choice, settings)
    engine = build_engine(cfg, secrets, choice, settings)  # fails fast before any case runs

    all_cases = load_cases(dataset_dir(cfg, secrets, a.data))
    cases = select_cases(all_cases, a.cases)
    via = f"{cfg.gateway.provider}/{cfg.gateway.route}"
    print(f"run {run_dir.name}: {choice.engine} {settings.mode} via {via} model={choice.model}")
    asyncio.run(run_cases(engine, cases, settings, run_dir, a.redo_errors, a.budget_usd))

    paths = {c.case_id: case_json_path(run_dir, c.case_id) for c in cases}
    scores = [score_case(c, read_case(paths[c.case_id])) for c in cases if paths[c.case_id].exists()]
    summary = summarize(scores, estimated=settings.dry_run)
    header = {
        "run_id": run_dir.name,
        "engine": choice.engine,
        "provider": via,
        "model": choice.model,
        "mode": settings.mode,
        "threshold": str(settings.threshold),
        "cases scored": f"{len(scores)} of {len(cases)} selected",
    }
    (run_dir / "summary.csv").write_text(to_csv(scores), encoding="utf-8")
    (run_dir / "summary.md").write_text(to_markdown(summary, scores, header), encoding="utf-8")
    s = summary
    print(
        f"caught {s.tp}/{s.alert_cases} foreign cases, {s.fp}/{s.no_alert_cases} false alerts, "
        f"primary zone {s.primary_zone_hits}/{s.alert_cases}, {s.cases_with_errors} cases with errors"
    )
    cost = "n/a" if s.cost_usd is None else f"${s.cost_usd:.4f}"
    print(f"tokens {s.input_tokens} in / {s.output_tokens} out, cost {cost}{' (estimated)' if s.estimated else ''}")
    print(f"wrote {run_dir / 'summary.md'}")


if __name__ == "__main__":
    run_cli(main)
