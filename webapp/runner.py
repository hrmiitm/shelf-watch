"""Run every configured model on one reference frame + scenario frame, all at once, and record each outcome.

Models get exactly what the CLI sends: the two images and the zone ids/polygons from data/<camera>/zones.json.
Camera and scenario names stay in the saved results only (CaseResult.case_id); they never reach a model.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Any

from core.config import AppConfig, Secrets
from core.factory import build_engine, resolve_choice
from core.images import load_image
from core.output import new_run_id, write_case
from core.pipeline import Engine
from core.schema import CaseResult, RunSettings
from core.zones import Zone
from webapp.store import Store

# Short names for the UI, in display order. Any other model in config.yaml is shown under its own name.
LABELS = {
    "cloudflare/clef": ("clef", "Clef"),
    "typesafe/jev-1.14": ("jev", "Jev"),
    "qwen/qwen3-vl-235b-a22b-instruct": ("qwen", "Qwen"),
    "google/gemini-3.8-flash": ("gemini", "Gemini"),
}
# Upper bound used by the spend cap before a run (whole mode measured at ~$0.007 for all four; images vary).
ESTIMATE_PER_ANALYSIS_USD = 0.02

type EngineFactory = Callable[[AppConfig, Secrets, str, RunSettings], Engine]

# Analyses still talking to the models; the live app waits for them before it writes the static site.
RUNNING: set[threading.Thread] = set()


def model_list(cfg: AppConfig) -> list[dict[str, str]]:
    """The web app's models (`webapp_models` in config.yaml, else all), in a fixed order."""
    names = [n for n in cfg.models if cfg.webapp_models is None or n in cfg.webapp_models]
    known = [n for n in LABELS if n in names]
    others = [n for n in names if n not in LABELS]
    out = []
    for name in known + others:
        key, label = LABELS.get(name, (name.split("/")[-1], name.split("/")[-1]))
        out.append({"key": key, "label": label, "model": name, "engine": cfg.models[name].engine})
    return out


def default_engine_factory(cfg: AppConfig, secrets: Secrets, model: str, settings: RunSettings) -> Engine:
    return build_engine(cfg, secrets, resolve_choice(cfg, cfg.models[model].engine, model), settings)


def summarize(result: CaseResult) -> dict[str, Any]:
    """What the UI needs from one model's CaseResult."""
    return {
        "run_id": result.run_id,
        "alert": result.alert,
        "flagged": [z.zone_id for z in result.zones if z.foreign_item],
        "zones": [
            {
                "zone_id": z.zone_id,
                "foreign_item": z.foreign_item,
                "score": z.score,
                "score_type": z.score_type,
                "box": list(z.box_xyxy_px) if z.box_xyxy_px else None,
                "reason": z.reason,
                "error": z.error,
            }
            for z in result.zones
        ],
        "cost_usd": result.totals.cost_usd,
        "cost_estimated": result.totals.estimated,
        "latency_ms": result.totals.latency_ms,
        "warnings": result.warnings,
        "errors": sum(1 for z in result.zones if z.error),
    }


def start_analysis(
    store: Store,
    cfg: AppConfig,
    secrets: Secrets,
    settings: RunSettings,
    camera: str,
    scenario: str,
    factory: EngineFactory = default_engine_factory,
    wait: bool = False,
    keys: list[str] | None = None,
    zone_id: str | None = None,
) -> dict[str, Any]:
    """Create the analysis record and run the models (all, or only `keys`) in a background thread,
    or inline with wait=True."""
    models = [m for m in model_list(cfg) if keys is None or m["key"] in keys]
    if not models:
        raise ValueError(f"no known model among {keys}")
    zones = store.zones(camera, scenario)
    selected = zones if zone_id is None else [zone for zone in zones if zone.zone_id == zone_id]
    if not selected:
        raise ValueError("Select a zone that exists on this scenario")
    record = store.new_analysis(
        camera,
        scenario,
        models,
        {"mode": settings.mode, "threshold": settings.threshold, "dry_run": settings.dry_run},
        zones,
        zone_id,
    )

    def run() -> None:
        try:
            asyncio.run(_run_all(store, cfg, secrets, settings, record, factory, selected))
        finally:
            RUNNING.discard(thread)

    thread = threading.Thread(target=run, daemon=True)
    RUNNING.add(thread)
    thread.start()
    if wait:
        thread.join()
        return store.analysis(record["id"])
    return record


async def _run_all(
    store: Store,
    cfg: AppConfig,
    secrets: Secrets,
    s: RunSettings,
    record: dict[str, Any],
    factory: EngineFactory,
    zones: list[Zone],
) -> None:
    camera, scenario, aid = record["camera"], record["scenario"], record["id"]
    baseline = load_image(store.camera_dir(camera) / "baseline.png")
    current = load_image(store.scenario_path(camera, scenario))

    async def one(m: dict[str, Any]) -> None:
        store.update_model(aid, m["key"], status="running")
        try:
            engine = factory(cfg, secrets, m["model"], s)
            run_id = new_run_id(f"{camera}-{scenario}-{m['key']}-")
            result = await engine.analyze(baseline, current, zones, s, run_id=run_id, case_id=f"{camera}-{scenario}")
            write_case(result, store.runs_dir / run_id)
            store.update_model(aid, m["key"], status="done", **summarize(result))
        except Exception as e:  # one model failing must not stop the others
            store.update_model(aid, m["key"], status="error", error=f"{type(e).__name__}: {e}")

    await asyncio.gather(*(one(m) for m in record["models"]))
