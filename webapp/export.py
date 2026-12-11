"""Build the static Shelf Watch site: a read-only copy of what the live app holds.

    uv run python -m webapp static                  # writes public/ (the live app also does this when it stops)
    uv run python -m webapp static --serve          # ... and serves it at http://127.0.0.1:8771 to check it

GitHub Pages deploys public/ on every push to main (.github/workflows/pages.yml).

The site has the same cameras, zones and saved model results as the live app (results/webapp/), and the same
"Original results" page. Only finished, real runs made on the current image are copied; dry runs and runs on an older
version of an image are left out. Frames are written as WebP display copies at full size; the models saw the PNGs.
No raw requests or responses, no settings files and no secrets are copied. The same saved data gives the same
files, so a rebuild with nothing new leaves git with nothing to commit.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import shutil
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PIL import Image

from core.config import ROOT, load_config, load_secrets
from core.factory import make_settings
from webapp.report import PUBLIC, build_report, reference, relative_cost, usable
from webapp.runner import model_list
from webapp.store import Store

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = ("app.css", "app.js", "tour.js", "image-viewer.js", "shelf-library.js", "run-report.js", "favicon.svg")
# the guided tours: voice-over (webapp.tour_audio), cloned voices (webapp.tour_voices), presenters
# (webapp.tour_avatar); the one-minute tour has the same files under quick/
_TOUR = (
    "narration.json",
    "clips.json",
    "audio/*.mp3",
    "voices.json",
    "voices/*/clips.json",
    "voices/*/audio/*.mp3",
    "avatars.json",
    "avatars/*/*.mp4",
)
TOUR = ("tours.json", *_TOUR, *(f"{d}/{p}" for d in ("quick", "client", "brief") for p in _TOUR))
OWNED = ("index.html", ".nojekyll", "static", "snapshot")  # the only paths the export replaces in --out
PREFS = (
    "camera_order",
    "scenario_order",
    "camera",
    "model",
    "models_shown",
    "show_zones",
    "cameras_open",
    "view",
    "runs",
)


def export(store: Store, out: Path, cfg: Any, settings: Any, secrets: Any = None) -> dict[str, int]:
    """Write the site to out. Returns counts for the summary line."""
    out = out.resolve()
    _check_destination(out)
    for name in OWNED:
        target = out / name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
    snap = out / "snapshot"
    (snap / "img").mkdir(parents=True)

    cameras = store.cameras()
    for cam in cameras:
        folder = snap / "img" / cam["id"]
        folder.mkdir()
        cam["baseline"]["url"] = _frame(store.camera_dir(cam["id"]) / "baseline.png", folder / "baseline.webp", out)
        cam["thumbnail"] = _frame(store.camera_dir(cam["id"]) / "baseline.png", folder / "thumb.webp", out, 240)
        for s in cam["scenarios"]:
            s["url"] = _frame(store.scenario_path(cam["id"], s["id"]), folder / f"{s['id']}.webp", out)
    history = [run for run in store.history() if usable(run)]
    kept = {run["id"] for run in history}
    prefs = {k: v for k, v in store.prefs().items() if k in PREFS}
    prefs["runs"] = {k: v for k, v in prefs.get("runs", {}).items() if v in kept}
    config = {
        "static": True,
        "exported": max((run["created"] for run in history), default=None),  # newest saved result
        "models": model_list(cfg),
        "mode": settings.mode,
        "threshold": settings.threshold,
        "dry_run": False,
        "relative_cost": relative_cost(cfg),
        "reference": reference(store),
    }
    for name, value in (("config", config), ("cameras", cameras), ("history", history), ("prefs", prefs),
                        ("report", build_report(store, cfg))):  # fmt: skip
        (snap / f"{name}.json").write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")

    (out / "static").mkdir()
    for name in ASSETS:
        shutil.copyfile(STATIC / name, out / "static" / name)
    for pattern in TOUR:
        for f in (STATIC / "tour").glob(pattern):
            (out / "static" / "tour" / f.relative_to(STATIC / "tour")).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, out / "static" / "tour" / f.relative_to(STATIC / "tour"))
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace('<html lang="en">', '<html lang="en" data-app-mode="static">', 1)
    for name in ASSETS:  # cache-busting: a changed file gets a new URL
        version = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"static/{name}"', f'"static/{name}?v={version}"')
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / ".nojekyll").touch()
    _check_no_secrets(out, secrets, store.dir)
    return {"cameras": len(cameras), "scenarios": sum(len(c["scenarios"]) for c in cameras), "runs": len(history)}


def _frame(src: Path, dst: Path, out: Path, width: int | None = None) -> str:
    """A WebP display copy at full size (or a thumbnail); returns its URL relative to the site root."""
    with Image.open(src) as im:
        im = im.convert("RGB")
        if width and im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)
        im.save(dst, "WEBP", quality=90 if not width else 80, method=6)
    return dst.relative_to(out).as_posix() + "?v=" + hashlib.sha256(dst.read_bytes()).hexdigest()[:12]


def _check_destination(out: Path) -> None:
    """Write only into a new or empty folder, or one that holds an earlier site (a Pages checkout may add these)."""
    allowed = {*OWNED, ".git", ".github", "README.md", "CNAME", "LICENSE"}
    if out.exists() and not out.is_dir():
        raise SystemExit(f"refusing to write the site to {out}: it is a file")
    extra = sorted(p.name for p in out.iterdir() if p.name not in allowed) if out.is_dir() else []
    if extra:
        raise SystemExit(f"refusing to write the site into {out}: it holds other files ({', '.join(extra[:5])})")


def _check_no_secrets(out: Path, secrets: Any, store_dir: Path | None = None) -> None:
    """Fail if a gateway token, a gateway address or a local path ended up in the site's text files, or in the
    saved results that are committed with it (results/webapp without the raw runs)."""
    needles = {str(ROOT.resolve()), str(Path.home())}
    if secrets is not None:
        for name in ("LLMFOUNDRY_TOKEN", "LLMFOUNDRY_BASE_URL"):
            value = getattr(secrets, name, None)
            value = value.get_secret_value() if hasattr(value, "get_secret_value") else value
            if value and len(value) > 6:
                needles.add(re.sub(r"^https?://", "", value).rstrip("/"))
    saved = [p for p in store_dir.rglob("*.json") if "runs" not in p.relative_to(store_dir).parts] if store_dir else []
    for path in [*out.rglob("*"), *saved]:
        if path.suffix in {".json", ".html", ".js", ".css", ".svg"} and ".git" not in path.parts:
            text = path.read_text(encoding="utf-8")
            if any(n in text for n in needles):
                shutil.rmtree(out / "snapshot", ignore_errors=True)
                raise SystemExit(f"refusing to publish: {path} contains a secret or a local path")


def serve(out: Path, port: int) -> None:
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(out))
    print(f"open http://127.0.0.1:{port}  (static site in {out}; Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m webapp static", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--out", type=Path, default=PUBLIC, help="destination folder (default public/)")
    p.add_argument("--data", type=Path, default=ROOT / "data", help="folder of camera folders (pair-NN)")
    p.add_argument("--store", type=Path, help="the live app's store (default results/webapp)")
    p.add_argument("--serve", action="store_true", help="serve the built site to check it")
    p.add_argument("--port", type=int, default=8771)
    a = p.parse_args(argv)
    cfg = load_config()
    store = Store(a.data.resolve(), (a.store or ROOT / cfg.results_dir / "webapp").resolve())
    counts = export(store, a.out, cfg, make_settings(cfg), load_secrets())
    print(f"static site: {counts['cameras']} cameras, {counts['scenarios']} scenarios, {counts['runs']} saved runs "
          f"-> {a.out.resolve()}")  # fmt: skip
    if a.serve:
        serve(a.out.resolve(), a.port)


if __name__ == "__main__":
    main()
