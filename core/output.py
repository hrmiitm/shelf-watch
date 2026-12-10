"""Write results: <out>/raw/<case_id>.json plus <out>/raw/<case_id>/ (images sent, requests, responses)."""

from __future__ import annotations

import secrets
from datetime import datetime
from pathlib import Path

from core.schema import CaseResult


def new_run_id(prefix: str = "") -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}{stamp}-{secrets.token_hex(2)}"


def case_json_path(run_dir: Path, case_id: str) -> Path:
    return run_dir / "raw" / f"{case_id}.json"


def write_case(result: CaseResult, run_dir: Path) -> Path:
    path = case_json_path(run_dir, result.case_id)
    art_dir = path.with_suffix("")
    art_dir.mkdir(parents=True, exist_ok=True)
    for name, data in result.artifacts.items():
        (art_dir / name).write_bytes(data)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return path


def read_case(path: Path) -> CaseResult:
    return CaseResult.model_validate_json(path.read_text(encoding="utf-8"))
