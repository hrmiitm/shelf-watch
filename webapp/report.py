"""Saved results shared by the live app and the static site: the "Original results" page and the relative cost.

Everything here is read from stored runs; nothing is estimated or made up. The live server builds it on request
(/api/report) and the static export writes the same dict to snapshot/report.json.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import mean
from typing import Any

from core.config import ROOT, AppConfig
from webapp.runner import model_list
from webapp.store import Store

# The final 30-case benchmark runs (run_bench.py --run-id ...), one per model and mode.
BENCHMARK_RUNS = {"clef": "final-clef", "jev": "final-jev", "qwen": "final-qwen", "gemini": "final-gemini38"}
# The static site in the repository; GitHub Pages deploys this folder.
PUBLIC = ROOT / "public"


def relative_cost(cfg: AppConfig) -> dict[str, Any] | None:
    """Cost of each model relative to the cheapest, from the cost study (python -m webapp.cost_study)."""
    path = ROOT / cfg.results_dir / "cost_study" / "summary.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def benchmark(results_dir: Path, cfg: AppConfig) -> list[dict[str, Any]]:
    """One row per model and mode, from each final run's summary.csv. Missing runs are left out.

    The per-case CSVs hold the test set's labels and stay out of git. Without them (a fresh clone) the rows already
    published in public/ are kept, so a rebuild never drops the benchmark.
    """
    rows = _benchmark_from_runs(results_dir, cfg)
    published = PUBLIC / "snapshot" / "report.json"
    if not rows and published.is_file():
        rows = json.loads(published.read_text(encoding="utf-8")).get("benchmark", [])
    return rows


def _benchmark_from_runs(results_dir: Path, cfg: AppConfig) -> list[dict[str, Any]]:
    rows_out = []
    for m in model_list(cfg):
        for mode in ("whole", "pairs"):
            path = results_dir / f"{BENCHMARK_RUNS.get(m['key'], m['key'])}-{mode}" / "summary.csv"
            if not path.is_file():
                continue
            with path.open(encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            alerts = [r for r in rows if r["expected_alert"] == "True"]
            rows_out.append({
                "model": m["key"],
                "mode": mode,
                "cases": len(rows),
                "alerts": len(alerts),
                "fully_correct": sum(
                    r["outcome"] == "TN"
                    or (r["outcome"] == "TP" and r["primary_flagged"] == "True" and int(r["other_zones_flagged"]) == 0)
                    for r in rows
                ),
                "detected": sum(r["outcome"] == "TP" for r in rows),
                "right_zone": sum(r["primary_flagged"] == "True" for r in alerts),
                "false_alerts": sum(r["outcome"] == "FP" for r in rows),
                "cost_usd": round(sum(float(r["cost_usd"]) for r in rows), 6),
                "mean_seconds": round(mean(float(r["latency_ms"]) for r in rows) / 1000, 1),
            })  # fmt: skip
    return rows_out


def usable(run: dict[str, Any]) -> bool:
    """A finished, real, whole-frame run made on the image that is on disk now."""
    return (
        run["status"] == "done"
        and not (run.get("settings") or {}).get("dry_run")
        and not run.get("image_changed")
        and not run.get("zone_id")
    )


def showcase(store: Store, cfg: AppConfig) -> list[dict[str, Any]]:
    """The newest usable run per camera and scenario, in the console's order, with each model's verdict."""
    keys = [m["key"] for m in model_list(cfg)]
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for run in store.history():  # newest first
        if usable(run):
            newest.setdefault((run["camera"], run["scenario"]), run)
    out = []
    for cam in store.cameras():
        for i, s in enumerate(cam["scenarios"]):
            run = newest.get((cam["id"], s["id"]))
            if not run:
                continue
            models = {}
            for m in run["models"]:
                if m["key"] not in keys:
                    continue
                answered = m["status"] == "done" and any(z.get("foreign_item") is not None for z in m["zones"])
                models[m["key"]] = {
                    "status": ("flagged" if m.get("alert") else "clear") if answered else "no answer",
                    "zones": m.get("flagged") or [],
                }
            out.append({"camera": cam["id"], "camera_name": cam["name"], "scenario": s["id"],
                        "scenario_name": f"Scenario {i + 1}", "run": run["id"], "created": run["created"],
                        "models": models})  # fmt: skip
    return out


def build_report(store: Store, cfg: AppConfig) -> dict[str, Any]:
    return {
        "models": [{"key": m["key"], "label": m["label"]} for m in model_list(cfg)],
        "benchmark": benchmark(ROOT / cfg.results_dir, cfg),
        "showcase": showcase(store, cfg),
    }
