"""Web app: cameras, analyses with fake engines, spend cap, preferences, HTTP routes, static export. No network."""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from io import BytesIO
from typing import ClassVar

import pytest
from PIL import Image

from core.factory import make_settings
from core.schema import CaseResult, Totals, Usage, ZoneResult
from tests.conftest import SECRET_TOKEN, shelf_image
from webapp.__main__ import main as webapp_main
from webapp.cost_study import summarize
from webapp.export import export
from webapp.runner import model_list, start_analysis
from webapp.server import App, Handler, publish
from webapp.store import Store

ZONES = {
    "zones": [
        {"zone_id": "Z01", "polygon": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]},
        {"zone_id": "Z02", "polygon": [[0.5, 0], [1, 0], [1, 1], [0.5, 1]]},
    ]
}


@pytest.fixture
def data(tmp_path):
    for cam, scenarios in (("pair-01", ["current", "current_2"]), ("pair-02", ["current"])):
        d = tmp_path / "data" / cam
        d.mkdir(parents=True)
        shelf_image(320, 240, seed=1).save(d / "baseline.png")
        for i, s in enumerate(scenarios):
            shelf_image(320, 240, seed=2 + i).save(d / f"{s}.png")
        (d / "zones.json").write_text(json.dumps(ZONES))
    (tmp_path / "data" / "notes.txt").write_text("ignored")
    return tmp_path / "data"


@pytest.fixture
def store(tmp_path, data):
    return Store(data, tmp_path / "store")


class FakeEngine:
    """Flags Z02 for the vision models, nothing for the decision models; records what it was given."""

    seen: ClassVar[list] = []

    def __init__(self, model: str, engine: str, fail: bool = False) -> None:
        self.model, self.engine, self.fail = model, engine, fail

    async def analyze(self, baseline, current, zones, settings, *, run_id="adhoc", case_id="adhoc"):
        FakeEngine.seen.append({"model": self.model, "zones": zones, "size": current.size})
        if self.fail:
            raise RuntimeError("gateway said no")
        flag = self.engine == "vlm"
        return CaseResult(
            run_id=run_id, case_id=case_id, engine=self.engine, provider="test", route=None, model=self.model,
            mode=settings.mode, settings=settings,
            zones=[
                ZoneResult(zone_id=z.zone_id, foreign_item=flag and z.zone_id == "Z02", score=0.9,
                           score_type="self_reported" if flag else "probability",
                           box_xyxy_px=(170, 20, 220, 90) if flag and z.zone_id == "Z02" else None,
                           usage=Usage(input_tokens=10, cost_usd=0.001))
                for z in zones
            ],
            totals=Totals(latency_ms=5, input_tokens=20, cost_usd=0.002, cost_source="reported"),
        )  # fmt: skip


def factory(fail_model: str | None = None):
    def make(cfg, secrets, model, settings):
        return FakeEngine(model, cfg.models[model].engine, fail=model == fail_model)

    return make


def test_cameras_lists_reference_scenarios_and_zones(store):
    cams = store.cameras()
    assert [c["id"] for c in cams] == ["pair-01", "pair-02"]
    c = cams[0]
    assert c["name"] == "Camera 01" and c["baseline"]["w"] == 320 and c["baseline"]["h"] == 240
    assert [s["id"] for s in c["scenarios"]] == ["current", "current_2"]
    assert [z["zone_id"] for z in c["zones"]] == ["Z01", "Z02"]


def test_remembered_order_and_validation(store):
    store.update_prefs({"camera_order": ["pair-02", "pair-01"], "scenario_order": {"pair-01": ["current_2"]}})
    cams = store.cameras()
    assert [c["id"] for c in cams] == ["pair-02", "pair-01"]
    assert [s["id"] for s in cams[1]["scenarios"]] == ["current_2", "current"]  # unlisted ones follow
    store.update_prefs({"model": "gemini", "show_zones": False, "page": "console", "view": {"pair-01": "current_2"}})
    assert store.prefs()["model"] == "gemini" and store.prefs()["camera_order"] == ["pair-02", "pair-01"]
    assert store.prefs()["view"] == {"pair-01": "current_2"}
    store.update_prefs({"theme": "dark", "models_shown": ["jev", "gemini"], "cameras_open": True})
    assert store.prefs()["models_shown"] == ["jev", "gemini"] and store.prefs()["theme"] == "dark"
    bads = (
        {"evil": 1}, {"page": "admin"}, {"show_zones": "yes"}, {"camera_order": [1, 2]}, {"view": {"a": 1}}, [],
        {"theme": "pink"}, {"models_shown": []}, {"models_shown": [1]}, {"cameras_open": "yes"},
    )  # fmt: skip
    for bad in bads:
        with pytest.raises(ValueError):
            store.update_prefs(bad)


def test_analysis_runs_every_model_and_is_kept(cfg, secrets, store):
    FakeEngine.seen = []
    settings = make_settings(cfg)
    rec = start_analysis(store, cfg, secrets, settings, "pair-01", "current_2", factory(), wait=True)
    assert rec["status"] == "done" and rec["finished"]
    assert [m["key"] for m in rec["models"]] == ["jev", "qwen", "gemini"]  # the web app's models (no Clef)
    assert all(call["model"] != "cloudflare/clef" for call in FakeEngine.seen)
    by = {m["key"]: m for m in rec["models"]}
    assert by["gemini"]["flagged"] == ["Z02"] and by["gemini"]["zones"][1]["box"] == [170, 20, 220, 90]
    assert by["jev"]["alert"] is False and by["jev"]["flagged"] == []
    # models got only zone ids and polygons
    assert all(z.display_name == "" for call in FakeEngine.seen for z in call["zones"])
    # full results are written like run_case.py does, and history finds the run
    for m in rec["models"]:
        assert (store.runs_dir / m["run_id"] / "raw" / "pair-01-current_2.json").is_file()
    assert [h["id"] for h in store.history("pair-01", "current_2")] == [rec["id"]]
    assert store.history("pair-01", "current") == []
    assert store.spent_usd() == pytest.approx(0.006)


def test_only_the_chosen_models_run(cfg, secrets, store):
    app = App(store, cfg, secrets, make_settings(cfg), budget_usd=1.0, factory=factory())
    rec = app.analyze({"camera": "pair-01", "scenario": "current", "models": ["gemini", "jev"]})
    assert [m["key"] for m in rec["models"]] == ["jev", "gemini"]  # config order
    for bad in ("jev", [], [1], ["nope"]):
        with pytest.raises(ValueError):
            app.analyze({"camera": "pair-01", "scenario": "current", "models": bad})


def test_cost_study_summary(cfg, secrets, store):
    """Relative cost per model, its spread over frames and over repeat passes, from stored analyses."""
    price = {"cloudflare/clef": 0.002, "typesafe/jev-1.14": 0.001, "qwen/qwen3-vl-235b-a22b-instruct": 0.003}

    class Priced(FakeEngine):
        async def analyze(self, *args, **kw):
            r = await super().analyze(*args, **kw)
            r.totals.cost_usd = price.get(self.model, 0.03)
            return r

    def make(cfg, secrets, model, settings):
        return Priced(model, cfg.models[model].engine)

    for cam, scen in (("pair-01", "current"), ("pair-01", "current_2"), ("pair-02", "current")):
        start_analysis(store, cfg, secrets, make_settings(cfg), cam, scen, make, wait=True)
    out = summarize(store, cfg)
    assert out["base"] == "jev" and out["frames"] == 3 and out["cached_replays"] == 0
    g = out["models"]["gemini"]
    assert g["relative"] == 30 and g["halves"] == [30, 30] and g["per_frame_ratio"]["min"] == 30
    assert (
        out["models"]["qwen"]["relative"] == 3 and out["models"]["jev"]["relative"] == 1 and "clef" not in out["models"]
    )

    # a repeat the gateway answered from its cache (same generation ids) is a replay, not a new measurement
    def save_ids(rec, tag):
        for m in rec["models"]:
            d = store.runs_dir / m["run_id"] / "raw" / "case"
            d.mkdir(parents=True, exist_ok=True)
            (d / "response_whole.json").write_text(json.dumps([{"id": f"gen-{tag}-{m['key']}"}]))

    first = store.history("pair-02", "current")[0]
    save_ids(first, "a")
    save_ids(start_analysis(store, cfg, secrets, make_settings(cfg), "pair-02", "current", make, wait=True), "a")
    assert summarize(store, cfg)["cached_replays"] == 1
    save_ids(start_analysis(store, cfg, secrets, make_settings(cfg), "pair-02", "current", make, wait=True), "b")
    assert summarize(store, cfg)["cached_replays"] == 1  # new ids: a fresh run

    # a rerun counts only what was analysed since it began
    newest = store.history("pair-02", "current")[0]
    for path in store.analyses_dir.glob("a-*.json"):  # the others were made a day earlier
        if path.stem != newest["id"]:
            rec = json.loads(path.read_text())
            path.write_text(json.dumps({**rec, "created": "2026-12-09T09:00:00+05:30"}))
    since = newest["created"]
    rerun = summarize(store, cfg, since)
    assert rerun["frames"] == 1 and rerun["since"] == since and summarize(store, cfg)["frames"] == 3


def test_the_web_app_leaves_out_models_not_in_webapp_models(cfg):
    """Clef stays in config.yaml for the CLI and benchmark, but the web app neither shows nor runs it."""
    from webapp.report import relative_cost

    assert "cloudflare/clef" in cfg.models and "cloudflare/clef" not in cfg.webapp_models
    assert [m["key"] for m in model_list(cfg)] == ["jev", "qwen", "gemini"]
    assert "clef" not in ((relative_cost(cfg) or {}).get("models") or {})
    assert next(m["key"] for m in model_list(cfg.model_copy(update={"webapp_models": None}))) == "clef"


def test_one_failing_model_does_not_stop_the_others(cfg, secrets, store):
    rec = start_analysis(
        store, cfg, secrets, make_settings(cfg), "pair-02", "current", factory("typesafe/jev-1.14"), wait=True
    )
    by = {m["key"]: m for m in rec["models"]}
    assert by["jev"]["status"] == "error" and "gateway said no" in by["jev"]["error"]
    assert all(by[k]["status"] == "done" for k in ("qwen", "gemini"))


def test_image_change_is_flagged_in_history(cfg, secrets, store, data):
    start_analysis(store, cfg, secrets, make_settings(cfg), "pair-02", "current", factory(), wait=True)
    assert store.history("pair-02")[0]["image_changed"] is False
    shelf_image(320, 240, seed=9).save(data / "pair-02" / "current.png")
    assert store.history("pair-02")[0]["image_changed"] is True


def test_interrupted_analysis_is_closed_on_restart(cfg, store, tmp_path, data):
    rec = store.new_analysis("pair-01", "current", model_list(cfg), {})
    store2 = Store(data, tmp_path / "store")
    rec2 = store2.analysis(rec["id"])
    assert rec2["status"] == "done" and all("interrupted" in m["error"] for m in rec2["models"])


def test_spend_cap_refuses_new_analyses(cfg, secrets, store):
    app = App(store, cfg, secrets, make_settings(cfg), budget_usd=0.025, factory=factory())
    rec = app.analyze({"camera": "pair-01", "scenario": "current"})
    for t in threading.enumerate():
        if t.daemon and t is not threading.current_thread():
            t.join(timeout=5)
    assert store.analysis(rec["id"])["status"] == "done"  # spent 0.008; 0.008 + 0.02 estimate > 0.025
    with pytest.raises(PermissionError, match="spend cap"):
        app.analyze({"camera": "pair-01", "scenario": "current"})
    with pytest.raises(KeyError):
        app.analyze({"camera": "pair-01", "scenario": "../baseline"})


def test_dry_run_through_the_real_engines(cfg, empty_secrets, store):
    """Wiring check with the real engines: requests are built, nothing is sent, no secrets needed."""
    rec = start_analysis(store, cfg, empty_secrets, make_settings(cfg, dry_run=True), "pair-01", "current", wait=True)
    assert [m["status"] for m in rec["models"]] == ["done"] * 3, [m.get("error") for m in rec["models"]]
    assert all(m["cost_estimated"] and m["zones"][0]["foreign_item"] is None for m in rec["models"])
    assert any(m["cost_usd"] for m in rec["models"]) and store.spent_usd() == 0  # estimates never count as spend


@pytest.fixture
def server(cfg, secrets, store):
    Handler.app = App(store, cfg, secrets, make_settings(cfg), budget_usd=1.0, factory=factory())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.headers["Content-Type"], r.read()


def _listed(tour_dir, name, key):
    """The entries of an optional tour list (avatars.json, voices.json), or none when the file is absent."""
    return json.loads((tour_dir / name).read_text())[key] if (tour_dir / name).is_file() else {}


def get_optional(url):
    """The body of an optional file, or None when the server has none (404)."""
    try:
        return get(url)[2]
    except urllib.error.HTTPError as e:
        assert e.code == 404
        return None


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def test_http_routes(server):
    status, ctype, body = get(server + "/")
    assert status == 200 and b"Shelf Watch" in body and ctype.startswith("text/html")
    assert get(server + "/static/app.js")[1].startswith(("text/javascript", "application/javascript"))
    offered = json.loads(get(server + "/static/tour/tours.json")[2])["tours"]  # the tours the menu offers
    assert offered
    for t in offered:
        tour = "/static/tour/" if t["id"] == "full" else f"/static/tour/{t['id']}/"
        narration = json.loads(get(server + f"{tour}narration.json")[2])
        first = narration["cues"][0]["id"]
        assert get(server + f"{tour}audio/{first}.mp3")[1] == "audio/mpeg"
        body = get_optional(server + f"{tour}voices.json")  # cloned voices and presenters are optional
        for voice in set(json.loads(body)["voices"] if body else []) - {"original"}:
            assert get(server + f"{tour}voices/{voice}/audio/{first}.mp3")[1] == "audio/mpeg"
        body = get_optional(server + f"{tour}avatars.json")
        for avatar in json.loads(body)["avatars"] if body else []:
            assert get(server + f"{tour}avatars/{avatar}/{first}.mp4")[1] == "video/mp4"
    cfg = json.loads(get(server + "/api/config")[2])
    assert [m["label"] for m in cfg["models"]] == ["Jev", "Qwen", "Gemini"]
    assert "relative_cost" in cfg  # null until the cost study has run
    report = json.loads(get(server + "/api/report")[2])
    assert [m["key"] for m in report["models"]] == ["jev", "qwen", "gemini"] and report["accuracy"] is None
    cams = json.loads(get(server + "/api/cameras")[2])
    _, ctype, png = get(server + cams[0]["scenarios"][0]["url"])
    assert ctype == "image/png" and png.startswith(b"\x89PNG")
    assert post(server + "/api/prefs", {"model": "qwen"})["model"] == "qwen"
    rec = post(server + "/api/analyze", {"camera": "pair-01", "scenario": "current"})
    for _ in range(100):
        rec = json.loads(get(server + f"/api/analysis/{rec['id']}")[2])
        if rec["status"] == "done":
            break
        threading.Event().wait(0.05)
    assert rec["status"] == "done" and rec["budget"]["spent_usd"] == pytest.approx(0.006)


def test_scenario_edit_and_selected_zone_analysis(server, data):
    target = {"camera": "pair-01", "scenario": "current_2"}
    source = data / "pair-01" / "zones.json"
    before = source.read_bytes()
    edited = json.loads(before)["zones"]
    edited[1]["polygon"][0] = [0.6, 0.1]
    assert post(server + "/api/zones", {**target, "zones": edited})["zones"] == edited

    with pytest.raises(urllib.error.HTTPError) as error:
        post(server + "/api/analyze", {**target, "models": ["gemini"], "zone_id": "missing"})
    assert error.value.code == 400

    rec = post(server + "/api/analyze", {**target, "models": ["gemini"], "zone_id": "Z02"})
    assert rec["zone_id"] == "Z02" and rec["zones"] == edited
    for _ in range(100):
        rec = json.loads(get(server + f"/api/analysis/{rec['id']}")[2])
        if rec["status"] == "done":
            break
        threading.Event().wait(0.05)
    assert rec["status"] == "done"
    assert [(m["key"], [z["zone_id"] for z in m["zones"]]) for m in rec["models"]] == [("gemini", ["Z02"])]
    assert FakeEngine.seen[-1]["zones"][0].polygon[0] == (0.6, 0.1)

    post(server + "/api/zones", {**target, "zones": ZONES["zones"]})
    scenarios = json.loads(get(server + "/api/cameras")[2])[0]["scenarios"]
    assert "zones" not in scenarios[0] and scenarios[1]["zones"] == ZONES["zones"]
    assert json.loads(get(server + f"/api/analysis/{rec['id']}")[2])["zones"] == edited
    assert source.read_bytes() == before


def test_imported_shelf_zones_and_order_are_available_after_restart(server, store, data):
    photo = BytesIO()
    shelf_image(320, 240).save(photo, format="PNG")
    image = base64.b64encode(photo.getvalue()).decode()
    shelf = post(server + "/api/cameras", {"name": "Coffee shelf", "baseline": image})
    camera = shelf["id"]
    assert camera == "shelf-01" and shelf["scenarios"] == []
    assert get(server + shelf["baseline"]["url"])[1] == "image/png"

    zones = [*shelf["zones"], ZONES["zones"][1]]
    assert post(server + "/api/zones", {"camera": camera, "zones": zones})["zones"] == zones
    scenarios = [post(server + "/api/scenarios", {"camera": camera, "image": image}) for _ in range(2)]
    newly_added = post(server + "/api/scenarios", {"camera": "pair-01", "image": image})
    assert newly_added["id"] == "current_3"
    assert not (data / "pair-01" / "current_3.png").exists()
    post(server + "/api/prefs", {"camera": camera, "camera_order": [camera],
         "scenario_order": {camera: [scenarios[1]["id"], scenarios[0]["id"]]}})  # fmt: skip

    reopened = Store(data, store.dir)
    assert reopened.cameras()[0]["id"] == camera
    assert reopened.camera(camera)["scenarios"] == scenarios[::-1]
    assert [z.zone_id for z in reopened.zones(camera, scenarios[0]["id"])] == ["Z01", "Z02"]
    assert get(server + scenarios[1]["url"])[1] == "image/png"


def test_bad_import_does_not_create_a_shelf(server, store):
    with pytest.raises(urllib.error.HTTPError) as error:
        post(server + "/api/cameras", {"name": "Rejected", "baseline": "not a photo"})
    assert error.value.code == 400
    assert all(cam["id"].startswith("pair-") for cam in store.cameras())


@pytest.mark.parametrize(
    "path",
    [
        "/img/pair-01/../../etc/passwd",
        "/img/pair-01/zones",
        "/static/../server.py",
        "/static/tour/../../server.py",
        "/static/tour/avatars/../../../server.py",
        "/static/tour/voices/x/../../../server.py",
        "/static/tour/audio/idea-1.mp4",
        "/static/tour/voices/a/b/c/idea-1.mp3",
        "/static/tour/quick/quick/narration.json",
        "/static/tour/quick/../../app.js",
        "/api/analysis/../../x",
        "/nope",
    ],
)
def test_http_refuses_unknown_paths(server, path):
    with pytest.raises(urllib.error.HTTPError) as e:
        get(server + path)
    assert e.value.code in (400, 404)


def test_images_are_never_written(store, data):
    before = {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}
    store.cameras()
    store.update_prefs({"camera": "pair-01"})
    assert before == {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}
    assert Image.open(data / "pair-01" / "baseline.png").size == (320, 240)


def test_static_site_is_a_copy_of_the_live_data(cfg, secrets, store, data, tmp_path):
    """Same cameras, zones and saved runs as the live app; dry runs and runs on an older image are left out."""
    settings = make_settings(cfg)
    real = start_analysis(store, cfg, secrets, settings, "pair-01", "current", factory(), wait=True)
    start_analysis(store, cfg, secrets, make_settings(cfg, dry_run=True), "pair-01", "current_2", factory(), wait=True)
    old = start_analysis(store, cfg, secrets, settings, "pair-02", "current", factory(), wait=True)
    shelf_image(320, 240, seed=9).save(data / "pair-02" / "current.png")  # that run is now on an older image
    runs = {"pair-01/current": real["id"], "pair-02/current": old["id"]}
    store.update_prefs({"camera_order": ["pair-02", "pair-01"], "runs": runs, "theme": "dark"})

    out = tmp_path / "site"
    assert export(store, out, cfg, settings, secrets) == {"cameras": 2, "scenarios": 3, "runs": 1}
    read = lambda name: json.loads((out / "snapshot" / f"{name}.json").read_text())  # noqa: E731
    assert [r["id"] for r in read("history")] == [real["id"]]
    cams = read("cameras")
    assert [c["id"] for c in cams] == ["pair-02", "pair-01"] and cams[1]["zones"] == ZONES["zones"]
    for url in [u for c in cams for u in (c["baseline"]["url"], c["thumbnail"], *(s["url"] for s in c["scenarios"]))]:
        assert not url.startswith("/") and (out / url.split("?")[0]).is_file()  # relative: works under a Pages path
    assert read("prefs") == {"camera_order": ["pair-02", "pair-01"], "runs": {"pair-01/current": real["id"]}}
    assert read("report")["accuracy"] is None  # no labels in this data folder
    assert read("config")["static"] and [m["key"] for m in read("config")["models"]] == ["jev", "qwen", "gemini"]
    assert 'data-app-mode="static"' in (out / "index.html").read_text()
    assert 'src="static/tour.js?v=' in (out / "index.html").read_text()
    root = out / "static" / "tour"
    offered = json.loads((root / "tours.json").read_text())["tours"]
    for tour_dir in [root if t["id"] == "full" else root / t["id"] for t in offered]:  # the tours play from the copy
        tour = json.loads((tour_dir / "clips.json").read_text())
        assert tour and all((tour_dir / "audio" / f"{cue}.mp3").is_file() for cue in tour)
        for avatar, entry in _listed(tour_dir, "avatars.json", "avatars").items():
            assert all((tour_dir / "avatars" / avatar / f"{cue}.mp4").is_file() for cue in entry["clips"])
            assert "idle" not in entry or (tour_dir / "avatars" / avatar / "idle.mp4").is_file()  # between lines
        for voice in set(_listed(tour_dir, "voices.json", "voices")) - {"original"}:
            clips = json.loads((tour_dir / "voices" / voice / "clips.json").read_text())  # every clip is copied too
            assert set(clips) == set(tour)
            assert all((tour_dir / "voices" / voice / "audio" / f"{c}.mp3").is_file() for c in clips)
    assert not list(out.rglob("*.png")) and not (out / "snapshot" / "runs").exists()  # display copies only, no raw runs

    files = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    export(store, out, cfg, settings, secrets)  # rebuilding replaces the earlier site with the very same files
    assert files == {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert read("config")["exported"] == real["created"]  # the newest saved result, not the build time


def test_accuracy_scores_the_cost_study_runs_against_the_labels(cfg, secrets, store, data):
    """Exact match of flagged zones per labelled frame, on the runs the cost study measured. The labels file sits in
    the data folder but is not a camera, and the engines get only images and zones."""
    from webapp.report import accuracy, reference
    from webapp.store import file_sha

    sha = lambda name: file_sha(data / "pair-01" / f"{name}.png")  # noqa: E731
    marks = {"pair-01/current": {"image_sha": sha("current"), "foreign_zones": ["Z02"], "confidence": "high"},
             "pair-01/current_2": {"image_sha": sha("current_2"), "foreign_zones": [], "confidence": "low"},
             "pair-02/current": {"image_sha": "stale", "foreign_zones": ["Z01"]}}  # fmt: skip
    (data / "labels.json").write_text(json.dumps({"scenarios": marks}))
    assert [c["id"] for c in store.cameras()] == ["pair-01", "pair-02"]
    FakeEngine.seen = []
    settings = make_settings(cfg)
    runs = [start_analysis(store, cfg, secrets, settings, "pair-01", s, factory(), wait=True)
            for s in ("current", "current_2", "current")]  # fmt: skip
    assert all(
        set(z.model_dump()) == {"zone_id", "polygon", "display_name"} for s in FakeEngine.seen for z in s["zones"]
    )

    study = {"since": runs[0]["created"], "generated": runs[2]["created"]}
    score = accuracy(store, cfg, study)
    # the fake flags Z02 for vision models and nothing for decision models; pair-02 is skipped (image changed)
    assert score["frames"] == 2 and score["uncertain"] == 1 and score["reviewed"] == 0
    assert {k: v["correct"] for k, v in score["models"].items()} == {"jev": 1, "qwen": 1, "gemini": 1}
    assert score["models"]["qwen"]["pct"] == 50.0
    assert accuracy(store, cfg, None) is None
    # the console gets the reference answers for labels on the current image only
    ref = reference(store)
    assert {k: v["foreign"] for k, v in ref.items()} == {"pair-01/current": ["Z02"], "pair-01/current_2": []}
    assert ref["pair-01/current"]["zones"] == runs[0]["zones"]  # the run used the labelled zones, so it is graded
    # a run on edited zones is not graded against labels made on the original zones
    edited = [{"zone_id": "Z01", "polygon": [[0, 0], [1, 0], [1, 1], [0, 1]]}]
    store.set_zones("pair-01", "current_2", edited)
    later = start_analysis(store, cfg, secrets, settings, "pair-01", "current_2", factory(), wait=True)
    assert later["zones"] != ref["pair-01/current_2"]["zones"]  # the console leaves this run ungraded
    assert accuracy(store, cfg, {"since": runs[0]["created"], "generated": "2999-01-01T00:00:00+00:00"})["frames"] == 2


def test_every_analyze_click_is_a_new_call(cfg, secrets, store):
    """No saved answer is reused: clicking Analyze twice on the same frame asks every model twice."""
    FakeEngine.seen = []
    settings = make_settings(cfg)
    first = start_analysis(store, cfg, secrets, settings, "pair-01", "current", factory(), wait=True)
    second = start_analysis(store, cfg, secrets, settings, "pair-01", "current", factory(), wait=True)
    assert first["id"] != second["id"] and len(FakeEngine.seen) == 6
    assert {m["run_id"] for m in first["models"]}.isdisjoint(m["run_id"] for m in second["models"])


def test_stopping_the_live_app_writes_the_static_site(cfg, secrets, store, tmp_path, capsys):
    """publish() runs when the live app stops: it waits for an analysis still running, then writes the site."""
    release = threading.Event()

    def slow(cfg, secrets, model, settings):
        engine = FakeEngine(model, cfg.models[model].engine)
        analyze = engine.analyze

        async def later(*args, **kwargs):
            await asyncio.to_thread(release.wait, 5)
            return await analyze(*args, **kwargs)

        engine.analyze = later
        return engine

    app = App(store, cfg, secrets, make_settings(cfg), budget_usd=1.0, factory=slow)
    rec = app.analyze({"camera": "pair-01", "scenario": "current", "models": ["jev"]})
    threading.Timer(0.2, release.set).start()
    assert publish(app, tmp_path / "public") == {"cameras": 2, "scenarios": 3, "runs": 1}
    history = json.loads((tmp_path / "public" / "snapshot" / "history.json").read_text())
    assert [r["id"] for r in history] == [rec["id"]] and "Commit and push" in capsys.readouterr().out


def test_static_export_keeps_other_folders_safe(cfg, secrets, store, tmp_path):
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "todo.txt").write_text("keep")
    with pytest.raises(SystemExit, match="holds other files"):
        export(store, folder, cfg, make_settings(cfg), secrets)
    assert (folder / "todo.txt").read_text() == "keep" and not (folder / "snapshot").exists()


def test_static_export_refuses_to_publish_a_secret(cfg, secrets, store, tmp_path):
    photo = BytesIO()
    shelf_image(320, 240).save(photo, format="PNG")
    store.create_camera(SECRET_TOKEN, base64.b64encode(photo.getvalue()).decode())
    with pytest.raises(SystemExit, match="contains a secret"):
        export(store, tmp_path / "site", cfg, make_settings(cfg), secrets)
    assert not (tmp_path / "site" / "snapshot").exists()


def test_static_export_checks_the_saved_results_it_is_committed_with(cfg, secrets, store, tmp_path):
    fail = factory("google/gemini-3.8-flash")
    rec = start_analysis(store, cfg, secrets, make_settings(cfg), "pair-01", "current", fail, wait=True)
    path = store.dir / "analyses" / f"{rec['id']}.json"
    path.write_text(path.read_text().replace("gateway said no", "ConnectError: foundry.example.com unreachable"))
    with pytest.raises(SystemExit, match="contains a secret"):
        export(store, tmp_path / "site", cfg, make_settings(cfg), secrets)


def test_one_command_for_both_versions(monkeypatch, capsys):
    import webapp.export
    import webapp.server

    calls = []
    monkeypatch.setattr(webapp.server, "main", lambda argv: calls.append(("live", argv)))
    monkeypatch.setattr(webapp.export, "main", lambda argv: calls.append(("static", argv)))
    webapp_main([])
    webapp_main(["--dry-run"])
    webapp_main(["static", "--serve"])
    assert calls == [("live", []), ("live", ["--dry-run"]), ("static", ["--serve"])]
    with pytest.raises(SystemExit) as e:
        webapp_main(["publish"])
    assert e.value.code == 2 and "python -m webapp static" in capsys.readouterr().out
