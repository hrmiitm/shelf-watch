"""Dry run on one real dataset case: no network, no keys, nothing sensitive in requests."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core.config import ROOT, load_config
from core.dataset import load_cases

DATA = Path(load_config().dataset_dir)
pytestmark = pytest.mark.skipif(not DATA.is_dir(), reason="dataset not available")


@pytest.mark.parametrize(("engine", "mode"), [("decision", "whole"), ("vlm", "pairs")])
def test_dry_run_case_10(tmp_path, engine, mode):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}  # no secrets in the environment
    out = subprocess.run(
        [sys.executable, "run_case.py", "--engine", engine, "--mode", mode, "--case", "10", "--dry-run",
         "--out", str(tmp_path), "--run-id", "t"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    result = json.loads((tmp_path / "t" / "raw" / "10.json").read_text())
    assert result["totals"]["estimated"] is True and result["totals"]["input_tokens"] > 0
    assert result["settings"]["zone_names"] is False and result["settings"]["dry_run"] is True
    art = tmp_path / "t" / "raw" / "10"
    assert (art / "annotated.png").exists()
    requests = "".join(p.read_text() for p in art.glob("request_*.json"))
    assert requests

    case = load_cases(DATA)["10"]
    zones_doc = json.loads((DATA / "retail_shelf_purchase_zones.json").read_text())
    raw_zones = next(c for c in zones_doc["cases"] if c["case_id"] == "10")["zones"]
    forbidden = [z["label"] for z in raw_zones] + [z["expected_contents"] for z in raw_zones]
    forbidden += [case.baseline_path.stem, case.current_path.stem, case.baseline_path.name]
    for text in forbidden:
        assert text not in requests, f"{text!r} leaked into a model request"
    # display names still appear in the output JSON, for humans
    assert {z["display_name"] for z in result["zones"]} == {z["label"] for z in raw_zones}
