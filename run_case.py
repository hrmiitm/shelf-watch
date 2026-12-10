"""Run one case and write raw JSON + the exact images sent.

Examples:
  uv run python run_case.py --engine decision --case 10 --dry-run
  uv run python run_case.py --engine vlm --mode pairs --case 10
  uv run python run_case.py --engine vlm --baseline a.png --current b.png --zones zones.json
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from core.cli import (
    add_engine_args,
    choice_from_args,
    format_case,
    load_env,
    results_root,
    run_cli,
    settings_from_args,
)
from core.config import dataset_dir
from core.dataset import load_cases, select_cases
from core.factory import build_engine
from core.images import load_image
from core.output import new_run_id, write_case
from core.zones import load_zones_file


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_argument_group("input: --case, or --baseline/--current/--zones")
    src.add_argument("--case", help="dataset case id, e.g. 10")
    src.add_argument("--baseline", type=Path)
    src.add_argument("--current", type=Path)
    src.add_argument("--zones", type=Path, help='{"zones": [{"zone_id", "display_name"?, "polygon"}]}')
    add_engine_args(p)
    p.add_argument("--run-id", help="default: new timestamped id")
    a = p.parse_args()
    files = (a.baseline, a.current, a.zones)
    if a.case and any(files):
        p.error("use either --case or --baseline/--current/--zones, not both")
    if not a.case and not all(files):
        p.error("give --case, or all of --baseline, --current and --zones")
    return a


def main() -> None:
    a = parse_args()
    cfg, secrets = load_env()
    settings = settings_from_args(cfg, a)
    choice = choice_from_args(cfg, a)
    engine = build_engine(cfg, secrets, choice, settings)  # fails fast on config problems

    if a.case:
        case = select_cases(load_cases(dataset_dir(cfg, secrets, a.data)), a.case)[0]
        case_id, base_p, cur_p, zones = case.case_id, case.baseline_path, case.current_path, case.zones
    else:
        case_id, base_p, cur_p, zones = "custom", a.baseline, a.current, load_zones_file(a.zones)

    run_id = a.run_id or new_run_id(f"case{case_id}-{choice.engine}-{settings.mode}-")
    result = asyncio.run(
        engine.analyze(load_image(base_p), load_image(cur_p), zones, settings, run_id=run_id, case_id=case_id)
    )
    path = write_case(result, results_root(cfg, a) / run_id)
    via = f"{cfg.gateway.provider}/{cfg.gateway.route}"
    print(f"case {case_id}: {choice.engine} {settings.mode} via {via} model={choice.model}")
    print(format_case(result))
    print(f"alert: {'YES' if result.alert else 'no'}")
    print(f"wrote {path}")


if __name__ == "__main__":
    run_cli(main)
