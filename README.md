# Shelf Watch (store-misplacement)

Site: **[hrmiitm.github.io/shelf-watch](https://hrmiitm.github.io/shelf-watch/)**, a read-only copy of the local app
with every saved model result. Code, data and site live on one branch, `main`; GitHub Actions deploys `public/`.

Engines that answer one question per shelf zone: **does this zone now contain a foreign item?**
Two engines share one core and one output format:

- **decision**: decision models (Clef, Jev) through OpenRouter's Decisions API. One yes/no question per zone; returns a probability.
- **vlm**: vision LLMs (Qwen3-VL, Gemini 3.8 Flash) through OpenAI-compatible chat completions. Returns JSON with a box.

Architecture, constraints and the rules for unbiased testing are in [AGENTS.md](AGENTS.md).

The engine layer, CLI and benchmark live here, with a small local POC web app, **Shelf Watch** (`webapp/`), built on
the same `core.factory.build_engine` → `await engine.analyze(...)` path. See [Web app](#web-app-shelf-watch).

Earlier prototype (DINOv2 patch features), same dataset: 5 of 14 foreign cases caught, 1 false alert in 16.

## Fixed model set (2026-12-10)

All four models run through LLM Foundry's **OpenRouter route**. Each was tested end to end on case 10, whole and pairs, and flagged the correct zone with no false alerts:

| engine | `--model` | how it is called | price per 1M tokens (in / out) | cost per case (whole / pairs) |
|---|---|---|---|---|
| decision (default) | `cloudflare/clef` | `{base}/openrouter/alpha/decisions` | $0.21 / $0 | $0.0005 / $0.0006 |
| decision | `typesafe/jev-1.14` | `{base}/openrouter/alpha/decisions` | $0.042 / $0 | $0.0002 / $0.0003 |
| vlm (default) | `qwen/qwen3-vl-235b-a22b-instruct` | `{base}/openrouter/v1/chat/completions` | $0.20 / $0.88 | $0.0006 / $0.0007 |
| vlm | `google/gemini-3.8-flash` | `{base}/openrouter/v1/chat/completions` | $0.75 / $3.75 | $0.0054 / $0.0119 |

```bash
uv run python run_case.py --engine decision --case 10                                # Clef
uv run python run_case.py --engine decision --model typesafe/jev-1.14 --case 10
uv run python run_case.py --engine vlm --case 10                                     # Qwen3-VL
uv run python run_case.py --engine vlm --model google/gemini-3.8-flash --case 10
```

Real runs record the **cost OpenRouter reports** (`totals.cost_source: "reported"`). `config.yaml` prices are used only for dry-run estimates and when no cost is reported.

## Setup

```bash
uv sync
cp .env.example .env      # LLMFOUNDRY_BASE_URL, LLMFOUNDRY_TOKEN, LLMFOUNDRY_PROJECT
uv run pytest && uv run ruff check . && uv run ruff format --check .
```

`.env` holds secrets only. Everything else is in `config.yaml`: the gateway, the four models (box formats, prices)
and run defaults. Missing settings fail at startup with the setting's name. `--dry-run` needs no keys.

## Commands

```bash
# one case: engine x mode
uv run python run_case.py --engine decision --mode whole --case 10
uv run python run_case.py --engine decision --mode pairs --case 10
uv run python run_case.py --engine vlm      --mode whole --case 10
uv run python run_case.py --engine vlm      --mode pairs --case 10

# any images + a generic zones file: {"zones": [{"zone_id", "display_name"?, "polygon": [[x,y],...]}]}
uv run python run_case.py --engine vlm --baseline a.jpg --current b.jpg --zones zones.json

# another of the configured models
uv run python run_case.py --engine decision --model typesafe/jev-1.14 --case 10
uv run python run_case.py --engine vlm --model google/gemini-3.8-flash --mode pairs --case 10

# benchmark: all 30 cases (or --cases 01,07,10). Resume with the same --run-id.
uv run python run_bench.py --engine decision --mode whole --run-id clef-whole --budget-usd 0.5
uv run python run_bench.py --run-id clef-whole            # resume: skips finished cases, reuses saved settings
```

Common flags: `--threshold 0.5`, `--zone-names on|off` (default off), `--align`, `--margin 0.12`,
`--concurrency 4`, `--reasoning-effort low|medium|high` (vlm), `--budget-usd` (bench: stop starting new cases at this run cost), `--dry-run`, `--data <dataset dir>` (else `SHELF_DATA`, else `config.yaml`), `--out <results dir>`.

## Web app (Shelf Watch)

One app, two versions, both over the same data: the 12 cameras and 21 scenarios in `data/pair-NN/` (`baseline.png`,
`current*.png`, `zones.json`) and the saved analyses in `results/webapp/`.

```bash
uv run python -m webapp                          # live app at http://127.0.0.1:8770, real calls, spend cap $0.50
                                                 # Ctrl+C stops it and writes the static site into public/
uv run python -m webapp --budget-usd 1.00        # a higher cap; --dry-run makes no calls and hides Analyze
uv run python -m webapp static                   # write public/ without starting the app
uv run python -m webapp static --serve           # ... and serve it at http://127.0.0.1:8771 to check it
uv run python -m http.server 8000 -d public      # or serve an already built public/ at http://127.0.0.1:8000
```

`python -m webapp live` is the same as `python -m webapp`. Add `--no-publish` to stop without writing `public/`.

- **Models shown.** `webapp_models` in `config.yaml` picks the models the web app shows and runs, live and static.
  It is Jev, Qwen and Gemini for now; Clef is left out of the app but stays in the CLI and the benchmark.
- **Live** analyzes frames, edits zones and adds shelves; every analysis is kept in `results/webapp/analyses/` (raw
  runs in `results/webapp/runs/`, not committed) and UI choices in `results/webapp/prefs.json`.
- **Every Analyze click is a new model call.** Each chosen model gets one request with the two images and the zones
  shown at that moment (edited zones included; **Analyze selected zone** sends only that zone). Nothing is reused
  from earlier results, and `Cache-Control: no-cache` stops the gateway from replaying an identical earlier request.
  Models see only images and zone IDs.
- **Static** shows exactly what the live app has saved: the same cameras, zones, run history, verdicts, model
  reasons and boxes, and the same "Original results" page. It copies only finished, real runs made on the image that
  is on disk now; dry runs and runs on an older version of an image are left out. Frames become WebP display copies
  (the models saw the PNGs). No raw requests or responses, settings or secrets are copied, and the build stops if a
  gateway token, gateway address or local path turns up in the output. There is no Analyze button; shelves, photos
  and zone edits a visitor adds stay in that browser.
- Nothing shown is made up. Page 1 tells the story top down: the problem, an alert preview built from saved verdicts,
  how the agent works, then three saved checks picked by rule from the saved runs (more than half of the models give
  the vision model's answer: one zone flagged; several zones; none), each on a different camera. Each check replays its saved result whenever it
  scrolls into view (no model is called), and the round button steps through them to the console.
- **Present** (top right of page 1) shows the whole page full screen as six slides: the idea with how it works, the
  three saved checks, the console and Original results. Arrow keys, Page Up/Down or Space move; Esc exits.
- The console lists one baseline per camera; the first four in the order are the demo set (Camera 02, 06, 04, 01
  by default), the rest sit behind **More cameras**, collapsed by default. Drag cameras and scenarios to reorder. The picked scenario is shown next to its baseline.
- **Analyze all zones** (live) runs the chosen models at once; Jev and Gemini are chosen by default, and the models
  menu shows each one's cost relative to Jev. Double-click a frame to open the viewer: zoom, pan, **Edit zones**, and
  in live mode **Analyze selected zone**. Edited zones live in `results/webapp/zones/`; each analysis keeps the
  boundaries it used.
- **Original results** plots each model's frames right (y) against its cost per frame (x, linear or log), above a
  table with the same numbers. The cost axis is relative to the cheapest model and log scale by default; no dollar
  amounts are shown. Both come from the cost study's runs on these cameras; accuracy is scored against
  `data/labels.json`. The labelled 30-case benchmark is not shown in the app; its results are in
  [Results](#results-real-runs-2026-12-10-all-via-llm-foundry--openrouter).
- **Cost estimate.** Above that table, set the store's cameras and checks a day per camera (50 and 2 to start); two
  estimate columns at the end of the table show each model's fees per day and per month (30 days), scaled from its
  average billed cost per frame in the same runs (shown under the heading). These are the only dollar amounts in the app.
- **Reference check.** Where a scenario has a reference answer, the console shows it under the verdict and marks
  each shown model: right, false alarm (flagged a zone with no foreign item) or missed. A false alarm is also tagged
  on the model's finding. The sidebar, camera header and scenario thumbnails count the shown models' wrong answers
  and name the scenario. Every count follows the models chosen in the model menu and the selected run. A run made
  on edited zones or an older image is not graded, as the labels were judged on the original zones and image.
- Light and dark mode follow the system until the theme button picks one.
- The spend cap is for one session: what this run of the app spends (dry runs excluded). A new analysis is refused
  (HTTP 402) when it could pass the cap.

### Guided tours

**Guided tour** (top right) opens a small menu: pick a walkthrough, **1 minute** (the default data story: problem,
solution, what Gemini and Jev answer, cost) or **3 minutes** (the full walk, console included), or a pitch,
**Client** or **Management** (an internal briefing), each about 2 minutes. Then **Play** (the narrated
voice-over) or **Play with Aditi (AI)** (Aditi Gupta's cloned voice and a lip-synced face). Space pauses, the arrow
keys skip, Esc ends. It replays saved results only; no model is called.

The voice-over, cloned voices and presenter clips are rendered offline from local services (Maya TTS, X-VC,
MuseTalk), never by the app, and committed under `webapp/static/tour/` (3 minutes) and `webapp/static/tour/quick/`
(1 minute). To change a tour, edit its `narration.json` and the scenes in `webapp/static/tour.js`, then rebuild in
order: voice-over, cloned voices, presenters. The steps, rules and the things that did not work are in
[AGENTS.md section 11](AGENTS.md#11-guided-tours).

### Publishing the static site

This folder is the [hrmiitm/shelf-watch](https://github.com/hrmiitm/shelf-watch) repository, one branch: `main`.
`.github/workflows/pages.yml` deploys `public/` to [GitHub Pages](https://hrmiitm.github.io/shelf-watch/) whenever
a push changes it. So the whole loop is:

```bash
uv run python -m webapp                          # analyze, edit zones ... then Ctrl+C: public/ is rewritten
git add -A && git commit -m "Update saved results" && git push   # Actions deploys public/
```

- The same saved data always gives the same files, so if nothing new was analysed there is nothing to commit.
- The export refuses to run if a gateway token, the gateway address or a local path shows up in `public/` or in the
  committed saved results.
- Committed: code, `data/` (showcase cameras), `results/webapp/` without raw runs, `results/cost_study/summary.json`
  and `public/`. Never committed: `.env`, raw runs, and the benchmark's per-case files (they hold the test set's
  labels).

### Relative cost

```bash
uv run python -m webapp.cost_study --store results/webapp --rerun --budget-usd 0.40   # real calls, see below
uv run python -m webapp.cost_study --store results/webapp --since <time> --summary-only  # recompute from disk
```

`--rerun` runs every model once more on every scenario, straight into the app's store: each new analysis becomes the
scenario's selected run, so the console, page 1 and Original results show it, and `summary.json` is computed from
those runs alone. A stopped rerun resumes with the `--since` time it printed.

Latest rerun (2026-12-10 11:19 IST): all 4 models on all 21 scenarios, whole mode, one new call each with
`Cache-Control: no-cache` (0 cache replays, 0 errors), $0.2111 in total. Provider-reported cost per frame, with Jev
as 1×:

| Model | All 21 scenarios | Scenarios 1–10 | Scenarios 11–21 | Cost per frame |
|---|---:|---:|---:|---:|
| Jev | 1.00× | 1.00× | 1.00× | $0.00025 |
| Clef | 2.65× | 2.66× | 2.64× | $0.00066 |
| Qwen | 2.54× | 2.79× | 2.36× | $0.00064 |
| Gemini | 33.93× | 32.16× | 35.28× | $0.00850 |

Gemini had the widest spread on single scenarios, from 11.8× to 103.2× Jev, because its cost follows how much it
writes. Against tokens × configured price, the largest gaps were 12.5% for Clef and 26.1% for Qwen; Jev and Gemini
matched. The first study (before the no-cache header) had to drop 41 cached replays and gave Clef 2.48×, Qwen 2.59×
and Gemini 35.32×.

Accuracy on the same runs, against `data/labels.json` (a frame is right when the set of flagged zones matches the
label exactly):

| Model | Frames right | Missed or wrong |
|---|---:|---|
| Gemini | 19 of 21 | Camera 05 s2, Camera 07 s2 |
| Jev | 16 of 21 | Camera 04 s1, Camera 05 s1, Camera 03 s2, Camera 07 s2, Camera 10 s1 |
| Qwen | 16 of 21 | Camera 01 s2, Camera 11 s2, Camera 03 s2, Camera 10 s1, Camera 12 s1 |
| Clef | 14 of 21 | Camera 02 s2, Camera 01 s2, Camera 06 s1, Camera 05 s1, Camera 03 s2, Camera 07 s2, Camera 12 s1 |

Clef is no longer shown in the web app (see `webapp_models`); its row is kept here as a record of that run.

Claude suggested the labels from the images and zone outlines alone; the project owner then checked every
scenario and has the final say (three changes: Camera 05 scenario 1 is clear, Camera 03 scenario 2 has pasted-in
jugs in Z01, and Camera 04 scenario 1 has a lemon soda misplaced among the orange sodas in Z01). Each entry keeps Claude's original
suggestion under `suggested`.

## Output

`results/<run_id>/raw/<case_id>.json`, plus `raw/<case_id>/` with the exact images sent, each request
(images replaced by file names, auth redacted), each raw response, and `annotated.png` (flagged zones red,
others green, foreign-item boxes yellow). `run_bench.py` also writes `run.json`, `summary.csv` and `summary.md`.

```json
{ "run_id", "case_id", "engine", "provider", "route", "model", "mode",
  "settings": {"mode", "threshold", "margin", "align", "zone_names", ..., "box_format", "prompt_file", "prompt_sha256"},
  "warnings": [],
  "zones": [{"zone_id", "display_name", "foreign_item", "score", "score_type": "probability|self_reported",
             "box_xyxy_px", "reason", "latency_ms", "usage": {"input_tokens", "output_tokens"}, "error", "raw_response"}],
  "totals": {"latency_ms", "input_tokens", "output_tokens", "cost_usd", "cost_source", "estimated"} }
```

- `foreign_item` is `null` when a zone has no answer (an `error`, or a dry run).
- Boxes are full-image pixels `[x1, y1, x2, y2]` of the current image. With `--align`, that means the aligned current image, which is in baseline coordinates.
- In whole mode all zones share one call: each zone shows that call's latency, and its tokens are split across zones so zone usage adds up to the totals.
- `totals.latency_ms` is wall-clock time for the case. `cost_usd` is the cost OpenRouter reports (`cost_source: "reported"`); in a dry run it is tokens × `config.yaml` prices (`"config_prices"`).

## Results (real runs, 2026-12-10, all via LLM Foundry → OpenRouter)

All 30 cases, default prompts, threshold 0.5, no zone names, 0 zone errors. "Fully correct": an alert case flags
exactly its primary zone; a no-alert case flags nothing. Earlier DINOv2 prototype: 5 of 14 caught, 1 of 16 false alerts.

| model / mode | fully correct (of 30) | foreign caught (of 14) | right zone (of 14) | false alerts (of 16) | cost per run | s per case |
|---|---|---|---|---|---|---|
| Clef whole | 27 | 14 | 14 | 1 | $0.015 | 6.5 |
| Clef pairs | 24 | 14 | 13 | 2 | $0.019 | 4.3 |
| Jev whole | 27 | 14 | 14 | 1 | $0.007 | 7.1 |
| Jev pairs | 25 | 14 | 14 | 3 | $0.009 | 4.7 |
| Qwen3-VL whole | 28 | 14 | 14 | 2 | $0.019 | 5.3 |
| Qwen3-VL pairs | 28 | 14 | 14 | 0 | $0.022 | 3.9 |
| Gemini 3.8 Flash whole | 30 | 14 | 14 | 0 | $0.161 | 13.7 |
| Gemini 3.8 Flash pairs | 30 | 14 | 14 | 0 | $0.356 | 14.1 |

The per-case scores and costs for these runs are in `results/final-*/summary.csv` and `summary.md`. Earlier
experiments also have summaries under `results/`, including Clef Flash, Gemini 3 Flash, Clef with alignment and
the Qwen pairs repeat.

Notes:
- Every model caught all 14 foreign items. They differ in false alerts, in extra zones flagged and in cost.
- Gemini spends most of its output on hidden reasoning, which makes it 10–20× the cost of the others.
- Repeat runs through LLM Foundry can be served from cache. Identical repeats do not show that a model is stable.
- 30 cases is small: a difference of one or two cases is noise.

Recurring error patterns (generic, not yet addressed). Validate any fix on new photos, not on these 30 cases; see AGENTS.md section 5:
- **Mixed zones at baseline.** Cases 05 and 06: a zone already holds a second kind of item in image 1 (e.g. flowers among greens), and the model flags it as foreign. A rule like "anything already in the zone in image 1 is not foreign" would address this.
- **Crop context in pairs mode.** Cases 02 and 07: the crop's 12% margin shows a neighbouring zone's foreign item just outside the outline, and the model flags this zone too. Dimming the area outside the polygon, or a smaller margin, would address this.

## Design

```
core/            zones.py (polygon -> bbox -> crop+margin)   boxes.py (box formats -> px)   images.py (draw, encode, align)
                 config.py (yaml + .env, fail fast)   gateway.py (gateway -> URL+headers, retrying POST)
                 pipeline.py (Engine protocol; views for whole|pairs; concurrency; CaseResult)   schema.py (pydantic output)
                 prompts.py   cost.py   dataset.py   scoring.py   output.py   factory.py   cli.py
decision_engine/ build OpenRouter Decisions body, parse noul probabilities
vlm_engine/      build chat body, extract+validate JSON, one repair retry, convert boxes
prompts/         {vlm,decision}_{whole,pairs}.md, loaded at runtime, hashed into every result
```

An engine implements only `ask(view) -> ViewOutcome`. The shared pipeline does alignment, views, concurrency, error isolation, overlays and totals. Request bodies depend only on the engine and model; the gateway changes only the URL and headers. A failure in one zone is recorded in that zone's `error` and never stops the run.

The four prompt files under `prompts/` cover decision and VLM engines in `whole` and `pairs` modes. The decision
prompts ask one yes/no question per zone. The VLM prompts ask for a JSON verdict, probability and foreign-item box.
Each run saves the prompt file and SHA-256, and benchmark resume checks the hash before continuing.

## Provider notes (checked 2026-12-09/10)

- **OpenRouter Decisions API** ([guide](https://openrouter.ai/docs/guides/features/decisions), [schema](https://openrouter.ai/docs/guides/features/decisions-schema.md)):
  - Request: `{model, state, questions}`, with images as `{"type":"image_url","image_url":{"url":"data:..."}}` parts at the top level of the `state` array. There are at most 4 images (Clef's limit).
  - Answer: `answers[id].noul` is P(yes), and `usage.cost` is reported. A refusal or missing key counts as "not answered", never as "no".
  - Jev image limits: each side 256–1,568 px and area ≥78,400 px, as documented. Observed: sides under 280 px and a 5:1 aspect ratio return "Invalid image dimensions", while 4.41:1 is accepted. Images are padded at the right/bottom (`image_limits` in config).
- **Gemini** ([boxes](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/bounding-box-detection)): `[ymin, xmin, ymax, xmax]` on a 0–1000 grid (`yxyx_1000`).
- **Qwen3-VL** ([grounding](https://deepwiki.com/QwenLM/Qwen3-VL/5.2-spatial-understanding-and-2d-grounding), [tech report](https://arxiv.org/abs/2511.21631)): `[x1, y1, x2, y2]` on a 0–1000 grid (`xyxy_1000`).
- **LLM Foundry** ([help](https://gramener.com/llmproxy/help/)):
  - The OpenRouter route is `{LLMFOUNDRY_BASE_URL}/openrouter/...`, with auth `Authorization: Bearer $LLMFOUNDRY_TOKEN:<project>`.
  - Set `LLMFOUNDRY_BASE_URL` to the LLM Foundry host your account uses.
  - LLM Foundry returns a cached response for an identical request unless it is sent `Cache-Control: no-cache` ([cache](https://gramener.com/llmproxy/help/cache)).
  - Jev through the Cloudflare route returned 402 (billing); the OpenRouter route works.
  - After several failed calls, LLM Foundry answers `429 too_many_errors` for a while.

## Decisions

- **Config holds only the models in use.** One gateway (LLM Foundry → OpenRouter) serves all four. Other providers were tried on 2026-12-09 and dropped to keep config simple.
- **The VLM reply key is `foreign_probability`, not `confidence`.** In real runs Gemini answered "confidence 0.98" for clean zones, reading it as certainty in its answer. `confidence` is still accepted on input.
- **`vlm_max_tokens` is 8192**, because thinking models (Gemini 3) count hidden reasoning against it. At 2000 a reply was truncated. Output tokens are counted as `max(completion_tokens, total_tokens - prompt_tokens)` so hidden reasoning is billed.
- **VLM `foreign_item`** is the model's own boolean, and `score` is its self-reported probability. The threshold applies only to decision models, which return calibrated-looking probabilities.
- **Whole-mode usage** is split evenly across zones so that per-zone usage adds up to the totals.
- **Pairs margin** is 12% of the zone's bbox width or height on each side, clamped to the image. The crop is outlined and labelled with the zone ID only. Its box is mapped back through the crop to full-image pixels.
- **Images are sent as JPEG q90** (`image_format` in config) to stay well under Clef's 4 MiB per-image limit. PNG is optional.
- **The annotated overlay** shows zone IDs and scores only. Display names stay in the JSON.
- **The LLM Foundry project suffix** comes from `LLMFOUNDRY_PROJECT` in `.env` (docs show `:my-test-project` as an example).
- **Every request sends `Cache-Control: no-cache`** (`gateway.headers` in `config.yaml`), so each Analyze click, benchmark case or cost-study pass is a new model call, not a replay of an earlier answer. Runs before 2026-12-10 did not send it; the cost study found and excluded those replays.
- **`vlm_response_format: json_object`** is the default. If a provider rejects it, set `none`: the JSON extraction and repair retry still apply.
- **Benchmark resume** reuses the run's saved engine, settings and prompt hash. It refuses to continue if the prompt file has changed.
