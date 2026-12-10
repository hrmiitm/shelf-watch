"""Dataset loading. Labels are for scoring only and never reach a model."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from core.zones import Zone, check_unique, zone_from_dict

ZONES_FILE = "retail_shelf_purchase_zones.json"
METADATA_FILE = "retail_shelf_purchase_metadata.csv"


@dataclass(frozen=True)
class Case:
    case_id: str
    baseline_path: Path
    current_path: Path
    zones: list[Zone]
    expected_alert: bool | None = None  # scoring only
    primary_zone_id: str | None = None  # scoring only


def load_cases(data_dir: Path) -> dict[str, Case]:
    """Read zones JSON + metadata CSV (UTF-8 with BOM). Paths are relative to data_dir."""
    zones_doc = json.loads((data_dir / ZONES_FILE).read_text(encoding="utf-8"))
    if zones_doc.get("coordinate_system", "normalized_xy_top_left") != "normalized_xy_top_left":
        raise ValueError(f"unsupported coordinate_system {zones_doc['coordinate_system']!r}")
    zones_by_case = {c["case_id"]: c for c in zones_doc["cases"]}
    cases: dict[str, Case] = {}
    with (data_dir / METADATA_FILE).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            cid = row["case_id"].strip()
            zc = zones_by_case.get(cid)
            if zc is None:
                raise ValueError(f"case {cid} is in the metadata CSV but not in {ZONES_FILE}")
            zones = [zone_from_dict(z) for z in zc["zones"]]
            check_unique(zones)
            alert = row.get("expected_misplacement_alert", "").strip()
            cases[cid] = Case(
                case_id=cid,
                baseline_path=data_dir / row["baseline_path"],
                current_path=data_dir / row["test_path"],
                zones=zones,
                expected_alert=None if alert == "" else alert == "1",
                primary_zone_id=(row.get("primary_zone_id") or "").strip() or None,
            )
    return dict(sorted(cases.items()))


def select_cases(cases: dict[str, Case], ids: str | None) -> list[Case]:
    """`ids` like "01,07,10" (also accepts "1,7,10"); None means all."""
    if not ids:
        return list(cases.values())
    out = []
    for raw in ids.split(","):
        cid = raw.strip()
        if cid not in cases and cid.zfill(2) in cases:
            cid = cid.zfill(2)
        if cid not in cases:
            raise ValueError(f"unknown case id {raw.strip()!r}")
        out.append(cases[cid])
    return out
