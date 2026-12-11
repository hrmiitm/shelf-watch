"""Shelf Watch, the live version: a small local web app over the engines.

    uv run python -m webapp live                        # http://127.0.0.1:8770
    uv run python -m webapp live --budget-usd 1.00      # spend cap for real model calls (default 0.50)
    uv run python -m webapp live --dry-run              # no network: requests are built, nothing is answered

Ctrl+C stops the app and then writes the read-only copy into public/ (webapp/export.py), which GitHub Pages deploys
on the next push. `python -m webapp static` writes the same copy without starting the app.

Cameras are the folders data/pair-NN (baseline.png = reference frame, current*.png = scenario frames, zones.json).
Each Analyze click is a new call to each chosen model with the zones shown at that moment; results and UI choices
are kept under results/webapp/.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import signal
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from core.config import ROOT, AppConfig, Secrets, load_config, load_secrets
from core.factory import make_settings
from core.gateway import resolve_endpoint
from core.schema import RunSettings
from webapp.export import export
from webapp.report import PUBLIC, build_report, reference, relative_cost
from webapp.runner import (
    ESTIMATE_PER_ANALYSIS_USD,
    RUNNING,
    EngineFactory,
    default_engine_factory,
    model_list,
    start_analysis,
)
from webapp.store import Store

STATIC = Path(__file__).resolve().parent / "static"


class App:
    def __init__(
        self,
        store: Store,
        cfg: AppConfig,
        secrets: Secrets,
        settings: RunSettings,
        budget_usd: float,
        factory: EngineFactory = default_engine_factory,
    ) -> None:
        self.store, self.cfg, self.secrets, self.settings = store, cfg, secrets, settings
        self.budget_usd, self.factory = budget_usd, factory
        self.spent_before = store.spent_usd()  # the cap is for what this session spends

    def config(self) -> dict[str, Any]:
        return {
            "models": model_list(self.cfg),
            "mode": self.settings.mode,
            "threshold": self.settings.threshold,
            "dry_run": self.settings.dry_run,
            "gateway": f"{self.cfg.gateway.provider}/{self.cfg.gateway.route}",
            "budget": self.budget(),
            "relative_cost": relative_cost(self.cfg),
            "reference": reference(self.store),
        }

    def budget(self) -> dict[str, float]:
        return {"spent_usd": round(self.store.spent_usd() - self.spent_before, 6), "cap_usd": self.budget_usd}

    def analyze(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("expected {camera, scenario}")
        camera, scenario = str(body.get("camera", "")), str(body.get("scenario", ""))
        self.store.scenario_path(camera, scenario)  # KeyError if unknown
        keys = body.get("models")
        if keys is not None and not (isinstance(keys, list) and keys and all(isinstance(k, str) for k in keys)):
            raise ValueError("models: a non-empty list of model keys")
        zone_id = body.get("zone_id")
        if zone_id is not None and (not isinstance(zone_id, str) or not zone_id):
            raise ValueError("zone_id must identify an existing zone")
        if not self.settings.dry_run:
            b = self.budget()
            if b["spent_usd"] + ESTIMATE_PER_ANALYSIS_USD > b["cap_usd"]:
                raise PermissionError(
                    f"spend cap reached: ${b['spent_usd']:.4f} of ${b['cap_usd']:.2f} used. "
                    "Restart with a higher --budget-usd to continue."
                )
        return start_analysis(
            self.store,
            self.cfg,
            self.secrets,
            self.settings,
            camera,
            scenario,
            self.factory,
            keys=keys,
            zone_id=zone_id,
        )

    def edit_zones(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict):
            raise ValueError("expected camera, scenario and zones")
        camera, scenario = str(body.get("camera", "")), body.get("scenario")
        if scenario is not None and not isinstance(scenario, str):
            raise ValueError("scenario must identify a later frame")
        try:
            return {"zones": self.store.set_zones(camera, scenario, body.get("zones"))}
        except ValidationError as e:
            raise ValueError("Zone points must be normalized coordinates within the image") from e


TOUR_FILE = (  # the three-minute tour, and the others under quick/, client/ and brief/
    r"/static/tour/((?:(?:quick|client|brief)/)?"
    r"(?:audio/|voices/[a-z0-9_-]+/(?:audio/)?|avatars/[a-z0-9_-]+/)?[a-z0-9_-]+\.(?:json|mp3|mp4))"
)


class Handler(BaseHTTPRequestHandler):
    app: App

    def _send(self, code: int, body: bytes, ctype: str, cache: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=300" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: Any, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _error(self, e: Exception) -> None:
        code = {KeyError: 404, ValueError: 400, PermissionError: 402}.get(type(e), 500)
        self._json({"error": str(e).strip("'\"")}, code)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        app, store = self.app, self.app.store
        try:
            if path == "/":
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            if m := re.fullmatch(r"/static/([a-z0-9_-]+\.(?:css|js|svg))", path):
                f = STATIC / m[1]
                if f.is_file():
                    return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "text/plain")
            if m := re.fullmatch(TOUR_FILE, path):  # guided tour: voice-over, cloned voices, presenters
                f = STATIC / "tour" / m[1]
                if f.is_file():
                    return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/json")
            if m := re.fullmatch(r"/img/((?:pair|shelf)-\d{2,})/(baseline|current(?:_\d+)?)", path):
                f = store.camera_dir(m[1]) / "baseline.png" if m[2] == "baseline" else store.scenario_path(m[1], m[2])
                return self._send(200, f.read_bytes(), "image/png", cache="v" in q)
            if path == "/api/config":
                return self._json(app.config())
            if path == "/api/cameras":
                return self._json(store.cameras())
            if path == "/api/prefs":
                return self._json(store.prefs())
            if path == "/api/report":
                return self._json(build_report(store, app.cfg))
            if path == "/api/history":
                return self._json(store.history(q.get("camera"), q.get("scenario")))
            if m := re.fullmatch(r"/api/analysis/([\w-]+)", path):
                return self._json(store.analysis(m[1]) | {"budget": app.budget()})
        except (KeyError, ValueError) as e:
            return self._error(e)
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Expected application/json"}, 415)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            limit = 20_000_000 if self.path in {"/api/cameras", "/api/scenarios"} else 100_000
            if not 0 <= n <= limit:
                return self._json({"error": "Request is too large"}, 413)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object")
            if self.path == "/api/analyze":
                return self._json(self.app.analyze(body))
            if self.path == "/api/prefs":
                return self._json(self.app.store.update_prefs(body))
            if self.path == "/api/zones":
                return self._json(self.app.edit_zones(body))
            if self.path == "/api/cameras":
                return self._json(
                    self.app.store.create_camera(body.get("name"), body.get("baseline"), body.get("later")), 201
                )
            if self.path == "/api/scenarios":
                return self._json(self.app.store.add_scenario(str(body.get("camera", "")), body.get("image")), 201)
        except (KeyError, ValueError, PermissionError) as e:
            return self._error(e)
        self._json({"error": "not found"}, 404)

    def log_message(self, *args: Any) -> None:
        pass


def publish(app: App, out: Path, wait_s: float = 300) -> dict[str, int]:
    """After the app stops: let analyses still running finish, then write the static site to out."""
    pending = list(RUNNING)
    if pending:
        print(f"waiting for {len(pending)} running analysis(es) to finish ...")
    deadline = time.monotonic() + wait_s
    for thread in pending:
        thread.join(max(0.0, deadline - time.monotonic()))
    counts = export(app.store, out, app.cfg, app.settings, app.secrets)
    print(f"static site: {counts['cameras']} cameras, {counts['scenarios']} scenarios, {counts['runs']} saved runs "
          f"-> {out}. Commit and push to publish it.")  # fmt: skip
    return counts


def _stop(signum: int, frame: Any) -> None:
    raise KeyboardInterrupt  # SIGTERM ends the app the same way Ctrl+C does


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m webapp live", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--data", type=Path, default=ROOT / "data", help="folder of camera folders (pair-NN)")
    p.add_argument("--store", type=Path, help="where history and prefs are kept (default results/webapp)")
    p.add_argument("--budget-usd", type=float, default=0.50, help="refuse new analyses past this spend in this session")
    p.add_argument("--dry-run", action="store_true", help="no network: build requests only")
    p.add_argument("--public", type=Path, help="where the static site is written on exit (default public/)")
    p.add_argument("--no-publish", action="store_true", help="do not write the static site on exit")
    a = p.parse_args(argv)
    # A custom --data or --store writes public/ only when --public names it, so tests never replace the real site.
    default = a.data.resolve() == (ROOT / "data").resolve() and a.store is None
    out = None if a.no_publish else (a.public or (PUBLIC if default else None))
    cfg, secrets = load_config(), load_secrets()
    settings = make_settings(cfg, dry_run=a.dry_run or None)
    resolve_endpoint(cfg, secrets, strict=not settings.dry_run)  # fail fast on missing secrets / TODOs
    store_dir = a.store or (ROOT / cfg.results_dir / "webapp")
    Handler.app = App(Store(a.data.resolve(), store_dir.resolve()), cfg, secrets, settings, a.budget_usd)
    b = Handler.app.budget()
    print(f"Shelf Watch: {len(Handler.app.store.cameras())} cameras, {len(model_list(cfg))} models, "
          f"mode={settings.mode}{' (dry run)' if settings.dry_run else ''}")  # fmt: skip
    print(f"spend cap ${b['cap_usd']:.2f} for this session (${Handler.app.spent_before:.4f} spent before) "
          f"· history in {store_dir}")  # fmt: skip
    print(f"open http://127.0.0.1:{a.port} · Ctrl+C stops the app"
          + (f" and writes the static site to {out.resolve()}" if out else ""))  # fmt: skip
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    signal.signal(signal.SIGTERM, _stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    if out:
        publish(Handler.app, out.resolve())


if __name__ == "__main__":
    main()
