"""Argument handling shared by run_case.py and run_bench.py."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.config import ROOT, AppConfig, ConfigError, Secrets, load_config, load_secrets
from core.factory import Choice, make_settings, resolve_choice
from core.schema import CaseResult, RunSettings


def add_engine_args(p: argparse.ArgumentParser, engine_required: bool = True) -> None:
    p.add_argument("--engine", choices=["decision", "vlm"], required=engine_required)
    p.add_argument("--mode", choices=["whole", "pairs"], help="default from config.yaml (whole)")
    p.add_argument("--model", help="a model listed in config.yaml `models`; default from config.yaml `defaults`")
    p.add_argument("--threshold", type=float, help="decision engine probability threshold (0.5)")
    p.add_argument("--zone-names", choices=["on", "off"], help="send/draw zone display names (off)")
    p.add_argument("--align", action=argparse.BooleanOptionalAction, default=None, help="align current to baseline")
    p.add_argument("--margin", type=float, help="pairs crop margin as a fraction of zone size (0.12)")
    p.add_argument("--concurrency", type=int, help="parallel calls in pairs mode")
    p.add_argument("--reasoning-effort", help="vlm: reasoning_effort for thinking models (default: model's own)")
    p.add_argument("--dry-run", action="store_true", help="no network: build and save requests, estimate cost")
    p.add_argument("--data", help="dataset folder (default: SHELF_DATA or config.yaml dataset_dir)")
    p.add_argument("--out", help="results folder (default: config.yaml results_dir)")


def settings_from_args(cfg: AppConfig, a: argparse.Namespace) -> RunSettings:
    return make_settings(
        cfg,
        mode=a.mode,
        threshold=a.threshold,
        zone_names=None if a.zone_names is None else a.zone_names == "on",
        align=a.align,
        margin=a.margin,
        concurrency=a.concurrency,
        vlm_reasoning_effort=a.reasoning_effort,
        dry_run=a.dry_run or None,
    )


def choice_from_args(cfg: AppConfig, a: argparse.Namespace) -> Choice:
    return resolve_choice(cfg, a.engine, a.model)


def results_root(cfg: AppConfig, a: argparse.Namespace) -> Path:
    root = Path(a.out or cfg.results_dir)
    return root if root.is_absolute() else ROOT / root


def load_env() -> tuple[AppConfig, Secrets]:
    return load_config(), load_secrets()


def run_cli(main: Callable[[], Any]) -> None:
    """Turn config errors into one clear line and exit code 2."""
    try:
        main()
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        sys.exit(2)
    except (ValueError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


def format_case(result: CaseResult) -> str:
    """Short human summary of one case result."""
    t = result.totals
    lines = []
    for z in result.zones:
        score = "  -  " if z.score is None else f"{z.score:.3f}"
        flag = {True: "FOREIGN", False: "ok", None: "-"}[z.foreign_item]
        extra = f"  error: {z.error}" if z.error else (f"  {z.reason}" if z.reason else "")
        box = f"  box={list(z.box_xyxy_px)}" if z.box_xyxy_px else ""
        lines.append(f"  {z.zone_id:<6} {flag:<8} {score}{box}{extra}")
    cost = "n/a" if t.cost_usd is None else f"${t.cost_usd:.5f}"
    est = " (estimated)" if t.estimated else ""
    lines.append(
        f"  tokens{est}: {t.input_tokens} in / {t.output_tokens} out, cost{est}: {cost}, latency: {t.latency_ms} ms"
    )
    lines += [f"  warning: {w}" for w in result.warnings]
    return "\n".join(lines)
