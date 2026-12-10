"""Web app state on disk: imported cameras, analysis history, preferences and spend.

Layout under the store folder (default results/webapp/, git-ignored):
  analyses/<analysis_id>.json   one per Analyze click: the four model outcomes, summarized for the UI
  runs/<run_id>/raw/...          the full CaseResult of each model call (same format as run_case.py)
  zones/<camera>/<scenario>.json scenario-specific edits to the camera's zone boundaries
  cameras/<shelf>/                imported baselines and their initial scenario
  scenarios/<camera>/             additional frames for either imported or showcase cameras
  prefs.json                     remembered UI choices (order, selected camera/model/run, ...)
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import threading
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image, ImageOps

from core.output import new_run_id
from core.zones import Zone, check_unique, load_zones_file

CAMERA = re.compile(r"(?P<kind>pair|shelf)-(?P<number>\d{2,})")
SCENARIO = re.compile(r"current(?:_(\d+))?")
ANALYSIS_ID = re.compile(r"a-\d{8}-\d{6}-[0-9a-f]{4}")
PREF_KEYS = {
    "camera_order", "scenario_order", "camera", "model", "runs", "show_zones", "page", "view",
    "theme", "models_shown", "cameras_open", "report_camera",
}  # fmt: skip


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, data_dir: Path, store_dir: Path) -> None:
        self.data_dir, self.dir = data_dir, store_dir
        self.analyses_dir, self.runs_dir = store_dir / "analyses", store_dir / "runs"
        self.analyses_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._mark_interrupted()

    # ---------- cameras and photos ----------

    def camera_dir(self, camera: str) -> Path:
        match = CAMERA.fullmatch(camera)
        if match is None:
            raise KeyError(f"unknown camera {camera!r}")
        root = self.data_dir if match["kind"] == "pair" else self.dir / "cameras"
        d = root / camera
        if not (d / "baseline.png").is_file() or not (d / "zones.json").is_file():
            raise KeyError(f"unknown camera {camera!r}")
        return d

    def scenario_path(self, camera: str, scenario: str) -> Path:
        source = self.camera_dir(camera)
        if SCENARIO.fullmatch(scenario):
            for folder in (source, self.dir / "scenarios" / camera):
                path = folder / f"{scenario}.png"
                if path.is_file():
                    return path
        raise KeyError(f"unknown scenario {scenario!r} for {camera}")

    def create_camera(self, name: Any, baseline: Any, later: Any = None) -> dict[str, Any]:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 70 or any(not c.isprintable() for c in name):
            raise ValueError("Enter a shelf name between 1 and 70 characters")
        baseline_image = _uploaded_image(baseline)
        later_image = _uploaded_image(later) if later is not None else None
        parent = self.dir / "cameras"
        parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=parent) as tmp:
            pending = Path(tmp) / "camera"
            pending.mkdir()
            baseline_image.save(pending / "baseline.png")
            if later_image is not None:
                later_image.save(pending / "current.png")
            _write_json(pending / "camera.json", {"name": name.strip()})
            _write_json(pending / "zones.json", {"zones": [{
                "zone_id": "Z01", "polygon": [[0.08, 0.08], [0.92, 0.08], [0.92, 0.92], [0.08, 0.92]],
            }]})  # fmt: skip
            with self.lock:
                index = max((int(m["number"]) for p in parent.iterdir() if (m := CAMERA.fullmatch(p.name))), default=0)
                camera = f"shelf-{index + 1:02d}"
                pending.rename(parent / camera)
        return self.camera(camera)

    def add_scenario(self, camera: str, frame: Any) -> dict[str, Any]:
        self.camera_dir(camera)
        image = _uploaded_image(frame)
        destination = self.dir / "scenarios" / camera
        destination.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination) as tmp:
            pending = Path(tmp) / "frame.png"
            image.save(pending)
            with self.lock:
                index = max(map(_scenario_num, self._scenario_ids(camera)), default=0) + 1
                scenario = "current" if index == 1 else f"current_{index}"
                pending.rename(destination / f"{scenario}.png")
        return self._scenario(camera, scenario)

    def zones(self, camera: str, scenario: str | None = None) -> list[Zone]:
        original = self.camera_dir(camera) / "zones.json"
        overrides = self.dir / "zones" / camera
        if scenario is not None:
            self.scenario_path(camera, scenario)
            edited = overrides / f"{scenario}.json"
            if edited.is_file():
                return load_zones_file(edited)
        baseline = overrides / "baseline.json"
        return load_zones_file(baseline if baseline.is_file() else original)

    def set_zones(self, camera: str, scenario: str | None, payload: Any) -> list[dict[str, Any]]:
        existing = {z.zone_id for z in self.zones(camera, scenario)}
        if not isinstance(payload, list) or not 1 <= len(payload) <= 64:
            raise ValueError("Keep between 1 and 64 zones")
        zones = [Zone.model_validate(z) for z in payload]
        check_unique(zones)
        for zone in zones:
            points = zone.polygon
            if zone.zone_id not in existing and not re.fullmatch(r"Z\d{2,3}", zone.zone_id):
                raise ValueError("New zones must use IDs such as Z01")
            if len(points) > 64:
                raise ValueError("A zone can have up to 64 points")
            edges = zip(points, points[1:] + points[:1], strict=True)
            area = abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in edges)) / 2
            if len(set(points)) != len(points) or area < 0.000001:
                raise ValueError(f"{zone.zone_id} must outline an area without overlapping points")
        public = zone_geometry(zones)
        path = self.dir / "zones" / camera / f"{scenario or 'baseline'}.json"
        with self.lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(path, {"zones": public})
        return public

    def cameras(self) -> list[dict[str, Any]]:
        """Every camera folder with its reference frame, zones and scenario frames, in the remembered order."""
        out = []
        folders = [*self.data_dir.glob("pair-*"), *(self.dir / "cameras").glob("shelf-*")]
        for d in sorted(folders, key=lambda folder: folder.name):
            try:
                out.append(self.camera(d.name))
            except (KeyError, ValueError, OSError):
                continue
        return _ordered(out, self.prefs().get("camera_order", []))

    def camera(self, camera: str) -> dict[str, Any]:
        folder = self.camera_dir(camera)
        metadata = folder / "camera.json"
        name = (
            json.loads(metadata.read_text(encoding="utf-8"))["name"] if metadata.is_file() else f"Camera {camera[5:]}"
        )
        scenarios = [self._scenario(camera, frame) for frame in self._scenario_ids(camera)]
        override = self.dir / "zones" / camera / "baseline.json"
        item = {
            "id": camera,
            "name": name,
            "baseline": _image(folder / "baseline.png", f"/img/{camera}/baseline"),
            "zones": zone_geometry(self.zones(camera)),
            "scenarios": _ordered(scenarios, self.prefs().get("scenario_order", {}).get(camera, [])),
        }
        if override.is_file():
            item["original_zones"] = zone_geometry(load_zones_file(folder / "zones.json"))
        return item

    def _scenario_ids(self, camera: str) -> list[str]:
        paths = (self.camera_dir(camera), self.dir / "scenarios" / camera)
        ids = {p.stem for d in paths for p in d.glob("current*.png") if SCENARIO.fullmatch(p.stem)}
        return sorted(ids, key=lambda name: (_scenario_num(name), name))

    def _scenario(self, camera: str, scenario: str) -> dict[str, Any]:
        item = {"id": scenario, **_image(self.scenario_path(camera, scenario), f"/img/{camera}/{scenario}")}
        edited = self.dir / "zones" / camera / f"{scenario}.json"
        if edited.is_file():
            item["zones"] = zone_geometry(load_zones_file(edited))
        return item

    # ---------- analyses ----------

    def new_analysis(
        self,
        camera: str,
        scenario: str,
        models: list[dict[str, str]],
        settings: dict[str, Any],
        zones: list[Zone] | None = None,
        zone_id: str | None = None,
    ) -> dict:
        record = {
            "id": new_run_id("a-"),
            "camera": camera,
            "scenario": scenario,
            "image_sha": file_sha(self.scenario_path(camera, scenario)),
            "baseline_sha": file_sha(self.camera_dir(camera) / "baseline.png"),
            "created": now_iso(),
            "finished": None,
            "status": "running",
            "settings": settings,
            "zones": zone_geometry(zones if zones is not None else self.zones(camera, scenario)),
            "zone_id": zone_id,
            "models": [{**m, "status": "pending"} for m in models],
        }
        while (self.analyses_dir / f"{record['id']}.json").exists():  # same second and same random suffix
            record["id"] = new_run_id("a-")
        self.save_analysis(record)
        return record

    def save_analysis(self, record: dict[str, Any]) -> None:
        with self.lock:
            _write_json(self.analyses_dir / f"{record['id']}.json", record)

    def update_model(self, analysis_id: str, key: str, **fields: Any) -> dict[str, Any]:
        """Merge fields into one model's entry; close the analysis when every model has finished."""
        with self.lock:
            rec = self.analysis(analysis_id)
            for m in rec["models"]:
                if m["key"] == key:
                    m.update(fields)
            if all(m["status"] in ("done", "error") for m in rec["models"]):
                rec["status"], rec["finished"] = "done", now_iso()
            self.save_analysis(rec)
            return rec

    def analysis(self, analysis_id: str) -> dict[str, Any]:
        if not ANALYSIS_ID.fullmatch(analysis_id):
            raise KeyError(f"unknown analysis {analysis_id!r}")
        path = self.analyses_dir / f"{analysis_id}.json"
        if not path.is_file():
            raise KeyError(f"unknown analysis {analysis_id!r}")
        return json.loads(path.read_text(encoding="utf-8"))

    def history(self, camera: str | None = None, scenario: str | None = None) -> list[dict[str, Any]]:
        """Analyses newest first, optionally for one camera / scenario. Flags runs on an older image version."""
        out = []
        for path in sorted(self.analyses_dir.glob("a-*.json"), reverse=True):
            rec = json.loads(path.read_text(encoding="utf-8"))
            if (camera and rec["camera"] != camera) or (scenario and rec["scenario"] != scenario):
                continue
            try:
                rec["image_changed"] = file_sha(self.scenario_path(rec["camera"], rec["scenario"])) != rec["image_sha"]
            except KeyError:
                rec["image_changed"] = True
            out.append(rec)
        return out

    def spent_usd(self) -> float:
        """Money spent on real calls; dry runs only estimate a cost and are left out."""
        total = 0.0
        for path in self.analyses_dir.glob("a-*.json"):
            rec = json.loads(path.read_text(encoding="utf-8"))
            if (rec.get("settings") or {}).get("dry_run"):
                continue
            total += sum(m.get("cost_usd") or 0.0 for m in rec["models"])
        return round(total, 6)

    def _mark_interrupted(self) -> None:
        """An analysis still 'running' at start-up was cut off by a restart."""
        for path in self.analyses_dir.glob("a-*.json"):
            rec = json.loads(path.read_text(encoding="utf-8"))
            if rec["status"] == "running":
                for m in rec["models"]:
                    if m["status"] in ("pending", "running"):
                        m.update(status="error", error="interrupted: the server stopped during this analysis")
                rec["status"], rec["finished"] = "done", now_iso()
                self.save_analysis(rec)

    # ---------- preferences ----------

    def prefs(self) -> dict[str, Any]:
        path = self.dir / "prefs.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def update_prefs(self, patch: Any) -> dict[str, Any]:
        """Merge a validated patch: unknown keys and wrong types are refused."""
        if not isinstance(patch, dict) or not set(patch) <= PREF_KEYS:
            raise ValueError(f"prefs: allowed keys are {sorted(PREF_KEYS)}")
        checks = {
            "camera_order": lambda v: _str_list(v),
            "scenario_order": lambda v: isinstance(v, dict) and all(_str_list(x) for x in v.values()),
            "camera": lambda v: isinstance(v, str) and len(v) < 40,
            "model": lambda v: isinstance(v, str) and len(v) < 40,
            "runs": lambda v: isinstance(v, dict) and all(isinstance(x, str) and len(x) < 40 for x in v.values()),
            "show_zones": lambda v: isinstance(v, bool),
            "page": lambda v: v in ("overview", "console", "original-results"),
            "view": lambda v: isinstance(v, dict) and all(isinstance(x, str) and len(x) < 40 for x in v.values()),
            "theme": lambda v: v in ("light", "dark", "system"),
            "models_shown": lambda v: _str_list(v) and 0 < len(v) <= 20,
            "cameras_open": lambda v: isinstance(v, bool),
            "report_camera": lambda v: isinstance(v, str) and (v == "all" or bool(CAMERA.fullmatch(v))),
        }
        for k, v in patch.items():
            if not checks[k](v):
                raise ValueError(f"prefs: bad value for {k!r}")
        with self.lock:
            prefs = self.prefs() | patch
            _write_json(self.dir / "prefs.json", prefs)
            return prefs


def _write_json(path: Path, value: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    tmp.replace(path)


def _uploaded_image(payload: Any) -> Image.Image:
    if not isinstance(payload, str) or not payload:
        raise ValueError("Choose an image to upload")
    try:
        with Image.open(BytesIO(base64.b64decode(payload, validate=True))) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"} or max(source.size) > 4096:
                raise ValueError("Use a PNG, JPEG or WebP image up to 4096 pixels on either side")
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.info.clear()
            return image
    except (binascii.Error, OSError, Image.DecompressionBombError) as e:
        raise ValueError("Could not read the uploaded image") from e


def _image(path: Path, url: str) -> dict[str, Any]:
    sha = file_sha(path)
    with Image.open(path) as im:  # reads the header only
        w, h = im.size
    return {"url": f"{url}?v={sha}", "sha": sha, "w": w, "h": h}


def zone_geometry(zones: list[Zone]) -> list[dict[str, Any]]:
    return [z.model_dump(mode="json", include={"zone_id", "polygon"}) for z in zones]


def _scenario_num(stem: str) -> int:
    m = SCENARIO.fullmatch(stem)
    return int(m[1]) if m and m[1] else 1


def _str_list(v: Any) -> bool:
    return isinstance(v, list) and len(v) < 500 and all(isinstance(x, str) and len(x) < 40 for x in v)


def _ordered(items: list[dict[str, Any]], order: list[str]) -> list[dict[str, Any]]:
    """Items in the remembered order; items not in it keep their natural order at the end."""
    rank = {k: i for i, k in enumerate(order)}
    return sorted(items, key=lambda it: (rank.get(it["id"], len(rank)), items.index(it)))
