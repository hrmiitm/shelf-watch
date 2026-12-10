"""Cost study: run every model once on every scenario in data/ (real calls) and derive relative costs.

    uv run python -m webapp.cost_study --budget-usd 0.25     # real calls; resumable, stops before the cap
    uv run python -m webapp.cost_study --summary-only        # recompute summary.json from what is stored
    uv run python -m webapp.cost_study --store results/webapp --rerun --budget-usd 0.40
                                     # every model again on every frame, in the app's own store; the console then
                                     # shows these runs, and summary.json is computed from them alone

Everything stays in results/cost_study/ (analyses/ and runs/, as in the web app). summary.json holds, per model:
the cost relative to the cheapest model, its spread across frames and across the two halves of the frames, a check of
the provider-reported cost against tokens x the configured price, and the same ratio measured on the earlier 30-case
benchmark runs (results/*/raw/*.json, whole mode). The web app shows the relative numbers.

One run per frame: LLM Foundry answers a repeated identical request from its cache (same generation id, same usage),
so repeats measure nothing. Runs whose responses all repeat earlier generation ids are counted as cached replays and
left out. The price check is a plain tokens x price, so it shows gaps where OpenRouter bills otherwise: Clef is served
by several providers at different rates, and Qwen bills cached prompt tokens at a lower rate. The reported cost is
what is billed.
"""

from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any

from core.config import ROOT, AppConfig, load_config, load_secrets
from core.factory import make_settings
from core.gateway import resolve_endpoint
from webapp.runner import ESTIMATE_PER_ANALYSIS_USD, model_list, start_analysis
from webapp.store import Store, now_iso


def run_study(store: Store, cfg: AppConfig, budget_usd: float, since: str | None = None) -> None:
    """One complete analysis per frame (all models, one new call each). Frames that already have a complete analysis
    (made at or after `since`, when given) are skipped, so a stopped study resumes. Each new analysis becomes the
    frame's selected run in the store's prefs, which is what the console shows."""
    secrets = load_secrets()
    settings = make_settings(cfg)
    resolve_endpoint(cfg, secrets, strict=True)
    keys = [m["key"] for m in model_list(cfg)]
    start = store.spent_usd()
    for cam in store.cameras():
        for s in cam["scenarios"]:
            if any(_complete(a, keys) for a in _since(store.history(cam["id"], s["id"]), since)):
                continue
            spent = store.spent_usd() - start
            if spent + ESTIMATE_PER_ANALYSIS_USD > budget_usd:
                print(f"stop: ${spent:.4f} spent, cap ${budget_usd:.2f}")
                return
            rec = start_analysis(store, cfg, secrets, settings, cam["id"], s["id"], wait=True)
            store.update_prefs({"runs": {**store.prefs().get("runs", {}), f"{cam['id']}/{s['id']}": rec["id"]}})
            costs = " ".join(f"{m['key']}=${m.get('cost_usd') or 0:.5f}" for m in rec["models"])
            errors = [f"{m['key']}: {m['error']}" for m in rec["models"] if m["status"] == "error"]
            print(f"{cam['id']}/{s['id']}: {costs}" + (f"  ERRORS {errors}" if errors else ""))
    print(f"done: ${store.spent_usd() - start:.4f} spent in this study")


def _since(history: list[dict[str, Any]], since: str | None) -> list[dict[str, Any]]:
    if not since:
        return history
    t0 = datetime.fromisoformat(since)
    return [a for a in history if datetime.fromisoformat(a["created"]) >= t0]


def _complete(a: dict[str, Any], keys: list[str]) -> bool:
    by = {m["key"]: m for m in a["models"]}
    return all(k in by and by[k]["status"] == "done" and not by[k].get("cost_estimated") for k in keys)


def _generation_ids(store: Store, a: dict[str, Any]) -> set[str]:
    """The provider's generation ids in an analysis's saved responses (empty when none were saved)."""
    ids: set[str] = set()
    for m in a["models"]:
        for path in (store.runs_dir / m["run_id"] / "raw").glob("*/response_*.json"):
            body = json.loads(path.read_text(encoding="utf-8"))
            ids |= {
                r["id"] for r in (body if isinstance(body, list) else [body]) if isinstance(r, dict) and r.get("id")
            }
    return ids


def _ratio_stats(per_frame: list[dict[str, float]], key: str, base: str) -> dict[str, float]:
    ratios = [f[key] / f[base] for f in per_frame if f[base] > 0]
    return {"median": statistics.median(ratios), "min": min(ratios), "max": max(ratios)}


def summarize(store: Store, cfg: AppConfig, since: str | None = None) -> dict[str, Any]:
    models = model_list(cfg)
    keys = [m["key"] for m in models]
    key_of = {m["model"]: m["key"] for m in models}
    frames: list[dict[str, float]] = []  # one per scenario: the mean over its fresh runs
    seen: set[str] = set()
    replays = 0
    fresh_runs: set[str] = set()
    for cam in store.cameras():
        for s in cam["scenarios"]:
            fresh = []
            for a in reversed(_since(store.history(cam["id"], s["id"]), since)):  # oldest first
                if not _complete(a, keys):
                    continue
                ids = _generation_ids(store, a)
                if ids and ids <= seen:
                    replays += 1
                    continue
                seen |= ids
                fresh.append({m["key"]: m["cost_usd"] for m in a["models"]})
                fresh_runs |= {m["run_id"] for m in a["models"]}
            if fresh:
                frames.append({k: statistics.fmean(r[k] for r in fresh) for k in keys})
    if not frames:
        raise SystemExit("no complete frames yet: run the study first")

    total = {k: sum(f[k] for f in frames) for k in keys}
    base = min(keys, key=lambda k: total[k])
    half = len(frames) // 2
    halves = [frames[:half], frames[half:]] if half else [frames]
    out: dict[str, Any] = {
        "generated": now_iso(),
        "base": base,
        "frames": len(frames),
        "since": since,
        "cached_replays": replays,
        "models": {},
    }
    for k in keys:
        out["models"][k] = {
            "relative": round(total[k] / total[base], 2),
            "per_frame_usd": round(total[k] / len(frames), 6),
            "per_frame_ratio": {n: round(v, 2) for n, v in _ratio_stats(frames, k, base).items()},
            "halves": [round(sum(f[k] for f in h) / sum(f[base] for f in h), 2) for h in halves],
        }

    # reported cost vs tokens x configured price, per model (study runs)
    paths = [p for r in sorted(fresh_runs) for p in (store.runs_dir / r / "raw").glob("*.json")]
    for k, dev in _price_check(paths, cfg, key_of).items():
        out["models"][k]["price_check"] = dev

    # the same ratio on the earlier benchmark runs (whole mode, real, reported cost)
    bench: dict[str, list[float]] = {}
    for path in (ROOT / cfg.results_dir).glob("*/raw/*.json"):
        if "cost_study" in path.parts or "webapp" in path.parts:
            continue
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("mode") != "whole" or d["settings"].get("dry_run") or d["totals"].get("cost_source") != "reported":
            continue
        if d["model"] in key_of and d["settings"].get("zone_names") in (None, "off", False):
            bench.setdefault(key_of[d["model"]], []).append(d["totals"]["cost_usd"])
    if all(bench.get(k) for k in keys):
        mean = {k: statistics.fmean(bench[k]) for k in keys}
        out["benchmark"] = {
            "runs": {k: len(bench[k]) for k in keys},
            "relative": {k: round(mean[k] / mean[base], 2) for k in keys},
        }
    return out


def _price_check(paths: Any, cfg: AppConfig, key_of: dict[str, str]) -> dict[str, dict[str, float]]:
    """Largest gap between the reported cost and input/output tokens x the price in config.yaml."""
    gaps: dict[str, list[float]] = {}
    for path in paths:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        t, price = d["totals"], cfg.models[d["model"]].price
        if t.get("cost_source") != "reported" or not t.get("cost_usd"):
            continue
        expected = (t["input_tokens"] * price.input + (t.get("output_tokens") or 0) * price.output) / 1e6
        gaps.setdefault(key_of[d["model"]], []).append(abs(t["cost_usd"] - expected) / t["cost_usd"])
    return {k: {"runs": len(v), "max_gap_pct": round(100 * max(v), 2)} for k, v in gaps.items()}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--budget-usd", type=float, default=0.25, help="stop before the study's spend passes this")
    p.add_argument("--summary-only", action="store_true", help="no calls: recompute summary.json")
    p.add_argument("--store", type=Path, help="store to run in and summarize (default results/cost_study)")
    p.add_argument("--rerun", action="store_true", help="analyse every frame again; prints the --since to resume")
    p.add_argument("--since", help="count only analyses made at or after this ISO time")
    a = p.parse_args()
    cfg = load_config()
    out_dir = ROOT / cfg.results_dir / "cost_study"
    store = Store(ROOT / "data", (a.store or out_dir).resolve())
    since = a.since or (now_iso() if a.rerun else None)
    if a.rerun and not a.since:
        print(f"rerun from {since} (resume with --since {since})")
    if not a.summary_only:
        run_study(store, cfg, a.budget_usd, since)
    summary = summarize(store, cfg, since)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
