"""Zones: normalized polygons and the pure geometry built on them."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

type BoxPx = tuple[int, int, int, int]  # x1, y1, x2, y2 in pixels, x2/y2 exclusive

_ZONE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


class Zone(BaseModel):
    """A shelf zone. Models only ever see `zone_id`; `display_name` is for humans."""

    zone_id: str
    display_name: str = ""
    polygon: list[tuple[float, float]] = Field(min_length=3)  # normalized (x, y), top-left origin

    @field_validator("zone_id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        if not _ZONE_ID.match(v):
            raise ValueError(f"zone_id {v!r} must be 1-40 chars of letters, digits, '_', '.', '-'")
        return v

    @field_validator("polygon")
    @classmethod
    def _check_polygon(cls, v: list[tuple[float, float]]) -> list[tuple[float, float]]:
        for x, y in v:
            if not (-0.01 <= x <= 1.01 and -0.01 <= y <= 1.01):
                raise ValueError(f"polygon point {(x, y)} is not normalized to 0..1")
        return [(min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)) for x, y in v]


def zone_from_dict(d: dict[str, Any]) -> Zone:
    """Accept the dataset format (`label`) and the generic format (`display_name`).

    Any other key (e.g. `expected_contents`) is dropped here so it can never reach a model.
    """
    name = d.get("display_name") or d.get("label") or ""
    return Zone(zone_id=d["zone_id"], display_name=name, polygon=d["polygon"])


def load_zones_file(path: Path) -> list[Zone]:
    """Load a generic zones file: {"zones": [{"zone_id", "display_name"?, "polygon"}]}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    zones = [zone_from_dict(z) for z in data["zones"]]
    check_unique(zones)
    return zones


def check_unique(zones: list[Zone]) -> None:
    ids = [z.zone_id for z in zones]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate zone ids: {sorted(dupes)}")


def polygon_px(zone: Zone, width: int, height: int) -> list[tuple[float, float]]:
    return [(x * width, y * height) for x, y in zone.polygon]


def polygon_bbox_px(zone: Zone, width: int, height: int) -> BoxPx:
    """Tight integer bbox of the zone polygon, clamped to the image."""
    pts = polygon_px(zone, width, height)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x1, y1 = max(0, int(min(xs))), max(0, int(min(ys)))
    x2, y2 = min(width, round(max(xs))), min(height, round(max(ys)))
    return x1, y1, max(x2, x1 + 1), max(y2, y1 + 1)


def expand_box(box: BoxPx, margin: float, width: int, height: int) -> BoxPx:
    """Grow a box by `margin` x its own width/height on each side, clamped to the image."""
    x1, y1, x2, y2 = box
    mx, my = round((x2 - x1) * margin), round((y2 - y1) * margin)
    return max(0, x1 - mx), max(0, y1 - my), min(width, x2 + mx), min(height, y2 + my)


def crop_box(zone: Zone, margin: float, width: int, height: int) -> BoxPx:
    """Crop rectangle for a zone in pairs mode: polygon bbox + margin, clamped."""
    return expand_box(polygon_bbox_px(zone, width, height), margin, width, height)
