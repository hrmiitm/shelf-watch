import json
import subprocess
import sys

import pytest

from core.config import ROOT, ConfigError
from core.prompts import load_prompt, parse_sections
from tests.test_dry_run_e2e import DATA


def test_parse_sections_ignores_preamble():
    assert parse_sections("comment\n## A\nx\n$y\n## b\nz") == {"a": "x\n$y", "b": "z"}


@pytest.mark.parametrize("name", ["vlm_whole", "vlm_pairs", "decision_whole", "decision_pairs"])
def test_all_prompt_files_load_and_render(name):
    engine, mode = name.split("_")
    sections = ("system", "user", "repair") if engine == "vlm" else ("state", "question", "true", "false")
    p = load_prompt(engine, mode, sections)
    values = {"zone_ids": "Z01", "zone_id": "Z01", "zone_area": "the outlined area", "box_format": "[x]", "error": "e"}
    for s in sections:
        assert "$" not in p.render(s, **values)
    assert len(p.sha256) == 64


def test_missing_section_fails_fast(tmp_path):
    (tmp_path / "vlm_whole.md").write_text("## system\nhi")
    with pytest.raises(ConfigError, match="## user"):
        load_prompt("vlm", "whole", ("system", "user"), directory=tmp_path)


def test_unknown_placeholder_fails(tmp_path):
    (tmp_path / "vlm_whole.md").write_text("## user\n$nope")
    with pytest.raises(ConfigError, match="placeholder"):
        load_prompt("vlm", "whole", ("user",), directory=tmp_path).render("user")


@pytest.mark.skipif(not DATA.is_dir(), reason="dataset not available")
def test_bench_dry_run_scores_and_resumes(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}

    def bench(*args):
        cmd = [sys.executable, "run_bench.py", "--out", str(tmp_path), "--run-id", "b", *args]
        return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)

    first = bench("--engine", "decision", "--dry-run", "--cases", "01,04")
    assert first.returncode == 0, first.stderr
    assert (tmp_path / "b" / "summary.md").exists()
    rows = (tmp_path / "b" / "summary.csv").read_text().splitlines()
    assert len(rows) == 3
    again = bench("--cases", "01,04,10")  # resume: reuses saved settings, skips finished cases
    assert again.returncode == 0, again.stderr
    assert again.stdout.count("skipped") == 2 and "resuming" in again.stdout
    saved = json.loads((tmp_path / "b" / "run.json").read_text())
    assert saved["choice"]["engine"] == "decision"
