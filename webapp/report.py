"""Saved results shared by the live app and the static site: the "Original results" page and the relative cost.

Everything here is read from stored runs of the showcase cameras and the reference labels in data/labels.json;
nothing is estimated or made up. The live server builds it on request (/api/report) and the static export writes
the same dict to snapshot/report.json.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from core.config import ROOT, AppConfig
from core.zones import load_zones_file
from webapp.runner import model_list
from webapp.store import Store, file_sha, zone_geometry

# The static site in the repository; GitHub Pages deploys this folder.
PUBLIC = ROOT / "public"


def relative_cost(cfg: AppConfig) -> dict[str, Any] | None:
    """Cost of each model per frame relative to the cheapest, from the cost study on the showcase cameras
    (python -m webapp.cost_study). The study's benchmark comparison stays on disk and is not shown."""
    path = ROOT / cfg.results_dir / "cost_study" / "summary.json"
    if not path.is_file():
        return None
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary.pop("benchmark", None)
    keys = {m["key"] for m in model_list(cfg)}  # only the web app's models
    summary["models"] = {k: v for k, v in summary["models"].items() if k in keys}
    return summary


def usable(run: dict[str, Any]) -> bool:
    """A finished, real, whole-frame run made on the image that is on disk now."""
    return (
        run["status"] == "done"
        and not (run.get("settings") or {}).get("dry_run")
        and not run.get("image_changed")
        and not run.get("zone_id")
    )


def labels(store: Store) -> dict[str, Any]:
    """Reference answers in data/labels.json, keyed "camera/scenario". Used only here, to score saved verdicts;
    the runner never reads this file, so no model sees it."""
    path = store.data_dir / "labels.json"
    return json.loads(path.read_text(encoding="utf-8")).get("scenarios", {}) if path.is_file() else {}


def labelled_zones(store: Store, camera: str) -> list[dict[str, Any]]:
    """The zones the labels were judged on: the camera's original zones.json (not any later edit)."""
    return zone_geometry(load_zones_file(store.camera_dir(camera) / "zones.json"))


def reference(store: Store) -> dict[str, dict[str, Any]]:
    """The reference answer per "camera/scenario" (its foreign zones and the zones they were judged on), for labels
    made on the image now on disk. The console grades a run against it only when the run used those same zones, to
    point out false alarms and misses; never sent to a model."""
    out = {}
    for key, mark in labels(store).items():
        camera, scenario = key.split("/")
        try:
            if file_sha(store.scenario_path(camera, scenario)) == mark["image_sha"]:
                out[key] = {"foreign": sorted(mark["foreign_zones"]), "zones": labelled_zones(store, camera)}
        except KeyError:
            continue
    return out


def accuracy(store: Store, cfg: AppConfig, study: dict[str, Any] | None) -> dict[str, Any] | None:
    """Share of labelled frames each model got exactly right (same set of flagged zones as the label), scored on
    the runs the cost study measured: the first complete run per frame between its "since" and "generated" times.
    A label is skipped when its image no longer matches the file on disk."""
    marks = labels(store)
    if not marks or not study or not study.get("since"):
        return None
    t0, t1 = datetime.fromisoformat(study["since"]), datetime.fromisoformat(study["generated"])
    keys = [m["key"] for m in model_list(cfg)]
    right = dict.fromkeys(keys, 0)
    scored: list[str] = []
    for key, mark in marks.items():
        camera, scenario = key.split("/")
        try:
            if file_sha(store.scenario_path(camera, scenario)) != mark["image_sha"]:
                continue
        except KeyError:
            continue
        zones = labelled_zones(store, camera)
        runs = [
            run
            for run in store.history(camera, scenario)
            if usable(run)
            and t0 <= datetime.fromisoformat(run["created"]) <= t1
            and run.get("zones", zones) == zones  # judged on the labelled zones only
        ]
        run = next((r for r in reversed(runs) if all(m["status"] == "done" for m in r["models"])), None)
        if not run:
            continue
        scored.append(key)
        want = sorted(mark["foreign_zones"])
        for m in run["models"]:
            if m["key"] in right and sorted(m.get("flagged") or []) == want:
                right[m["key"]] += 1
    if not scored:
        return None
    return {
        "frames": len(scored),
        "reviewed": sum(bool(marks[k].get("reviewed")) for k in scored),
        "uncertain": sum(marks[k].get("confidence") == "low" and not marks[k].get("reviewed") for k in scored),
        "models": {k: {"correct": right[k], "pct": round(100 * right[k] / len(scored), 1)} for k in keys},
    }


def build_report(store: Store, cfg: AppConfig) -> dict[str, Any]:
    return {
        "models": [{"key": m["key"], "label": m["label"]} for m in model_list(cfg)],
        "accuracy": accuracy(store, cfg, relative_cost(cfg)),
    }
