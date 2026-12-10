# AGENTS.md

Guide for anyone, human or AI agent, who changes or tests this repository. Read it before editing code, prompts or
config, and before running a benchmark. `CLAUDE.md` gives the short version; this file holds the detail.

## 1. What this is

Store staff photograph a shelf twice: a **baseline** (the correct planogram) and later a **current** photo. The shelf
is divided into **zones**, polygons that each hold one product. For every zone the engine answers one question:

> **Does this zone now contain an item that is not that zone's product?**

| Foreign (alert) | Not foreign (no alert) |
|---|---|
| An item from another zone | A removal or purchase that leaves an empty gap |
| An item from anywhere else in the store | The same product rearranged, restocked, shifted or rotated |
| | A change in lighting, exposure or white balance, or a reflection |
| | A small camera shift between the two photos |

### Use cases

1. **Check one case.** `run_case.py` takes either a dataset case or any two images with a zones file, and returns a
   per-zone verdict with a score and, for VLMs, a box. It also writes an annotated overlay.
2. **Benchmark a model.** `run_bench.py` runs every labelled case, scores the results against the labels, and writes
   a CSV and Markdown summary. A run can be resumed and can be capped with `--budget-usd`.
3. **Compare models and modes fairly.** The same images, prompts and settings go to each model, and every result
   records its model, settings and prompt hash.
4. **Embed in a web UI.** The engines are UI-agnostic:
   `core.factory.build_engine(...)`, then `await engine.analyze(baseline, current, zones, settings)`, which returns a
   `CaseResult`. Shelf Watch (`webapp/`, stdlib HTTP server and static JS) runs the selected models concurrently over
   the unlabelled showcase set in `data/pair-NN/`. See section 10 for the demo workflow and cost study.

Out of scope: training, and product recognition by name. Models never learn what product a zone is
supposed to hold, except when `--zone-names on` is set.

## 2. Architecture

```
run_case.py / run_bench.py        CLI: args -> settings -> engine -> results/<run_id>/
        │
core/factory.py  build_engine(cfg, secrets, Choice(engine, model), settings)
        │            └─ gateway.resolve_endpoint(cfg, secrets) -> URL + headers (only place secrets are used)
        ▼
DecisionEngine | VlmEngine        each owns only: build request body, parse reply  (_ask(view) -> ViewOutcome)
        │
core/pipeline.py run_pipeline     shared flow for both engines:
        1. optional --align (ORB + RANSAC homography, current -> baseline)
        2. build views: whole = 1 view (both full images, all zones outlined)
                        pairs = 1 view per zone (baseline crop + current crop, zone outlined)
        3. pad images to the model's image_limits (Jev only)
        4. call engine._ask(view) concurrently (semaphore = concurrency)
        5. one zone's error goes into that zone's `error` field and never stops the case
        6. totals: latency, tokens, cost (reported by provider, else tokens × config price)
        7. annotated.png overlay; saved requests (images -> file names, auth -> <redacted>)
        ▼
core/schema.py CaseResult (pydantic) -> core/output.py writes raw/<case>.json + artifacts
run_bench.py only: core/scoring.py compares with labels -> summary.csv, summary.md
```

### Module map

| Path | Role |
|---|---|
| `core/config.py` | Loads `config.yaml` and `.env` and fails fast with the setting's name. `cfg.model(name, engine)` looks up a model. |
| `core/gateway.py` | `resolve_endpoint`: gateway → URL and headers. `post_json`: retries 429, 5xx and network errors with backoff. Refuses any `TODO` in config. |
| `core/factory.py` | `resolve_choice`, `make_settings`, `build_engine`. This is the entry point for any caller, including a future UI. |
| `core/pipeline.py` | The `Engine` protocol, views, padding, concurrency, per-zone error isolation, totals and the overlay. |
| `core/zones.py`, `core/boxes.py` | Pure geometry: polygon → bbox → crop with margin; box formats (`xyxy_1000`, `yxyx_1000`, …) → full-image pixels. |
| `core/images.py` | Resize, encode (JPEG q90), draw outlines and labels, pad, align. |
| `core/prompts.py` | Loads `prompts/{engine}_{mode}.md` sections and records the file name and sha256. |
| `core/cost.py` | Dry-run token estimates and cost from tokens. |
| `core/dataset.py`, `core/scoring.py` | Dataset loading. Labels are kept for scoring only. |
| `core/schema.py`, `core/output.py`, `core/cli.py` | Output models, writing results, shared CLI flags. |
| `decision_engine/engine.py` | OpenRouter Decisions API body (`{model, state, questions}`), with one `noul` question per zone. Parses P(yes). |
| `vlm_engine/engine.py` | Chat-completions body. Extracts and validates JSON, makes one repair retry, and converts boxes to pixels. |
| `prompts/*.md` | `decision_{whole,pairs}.md` and `vlm_{whole,pairs}.md`. They are short and generic, and each is hashed into every result. |
| `webapp/` | `python -m webapp` serves the local app (`server.py`) and, when stopped, writes the read-only copy of the same data into `public/` (`export.py`; also `python -m webapp static`). GitHub Actions deploys `public/`. `runner.py` runs the selected models, `store.py` saves history and preferences, `report.py` builds the saved-results page and `cost_study.py` measures relative costs. |
| `tests/` | Synthetic images and fake HTTP transports (respx). Tests make no network calls. |

Design rules: keep it small, with no frameworks, plugin systems or deep class hierarchies. The gateway changes only
the URL and headers; request bodies depend only on the engine and model. Geometry is pure, tested functions.

## 3. Configuration

`config.yaml` holds everything that is not secret. `.env` holds only `LLMFOUNDRY_BASE_URL`,
`LLMFOUNDRY_TOKEN` and `LLMFOUNDRY_PROJECT`, plus `SHELF_DATA` if you set it.

- `gateway`: one gateway serves every model. LLM Foundry proxies OpenRouter. `chat_path` serves the VLM engine and
  `decisions_path` serves the decision engine.
- `defaults`: the model used per engine when `--model` is not given.
- `models`: the four models in use. Nothing else is configured.
- `run`: default run settings. CLI flags override them, and every result records the values used.

### Models in use (fixed 2026-12-10)

| `--model` | engine | output | price, USD per 1M tokens (in / out) | cost per case, whole / pairs |
|---|---|---|---|---|
| `cloudflare/clef` (default) | decision | P(foreign) per zone | 0.21 / 0 | $0.0005 / $0.0006 |
| `typesafe/jev-1.14` | decision | P(foreign) per zone | 0.042 / 0 | $0.0002 / $0.0003 |
| `qwen/qwen3-vl-235b-a22b-instruct` (default) | vlm | verdict, self-reported probability, box (`xyxy_1000`) | 0.20 / 0.88 | $0.0006 / $0.0007 |
| `google/gemini-3.8-flash` | vlm | verdict, self-reported probability, box (`yxyx_1000`) | 0.75 / 3.75 | $0.0054 / $0.0119 |

Prices were fitted from the cost OpenRouter reported. Real runs use the reported cost when available
(`totals.cost_source: "reported"`). Dry runs and replies without a reported cost use the config prices.

### Adding a model or changing the gateway

- **New model:** add an entry under `models` with `engine`, `price` and, for VLMs, `box_format`. Mark the prices
  "verify" until a real run confirms them. Check the model's box convention in its documentation. If the
  documentation can't be found, add a `TODO`; the gateway refuses to run with one and names it.
- **New gateway:** change only the `gateway` block and `.env`. If the new gateway needs a different request body,
  that belongs in the engine and must not depend on case data.

## 4. Constraints

### Data that may reach a model

- A model sees **only images and zone IDs** (for example `Z03`).
- Never send filenames, case IDs or titles, annotations, `expected_contents`, event labels, metadata or any dataset
  label to a model, and never draw them on model images.
- `display_name` (the product name) is never sent and never drawn, unless `--zone-names on` is set (default off).
  Results keep it for humans only.
- Image file names inside saved requests are local labels; the bytes are sent as data URLs without names.

### Secrets

- Secrets live only in `.env`, which is git-ignored. Never print, log or save them.
- Saved requests show every header as `<redacted>`. `Endpoint` and `Secrets` hide values in `repr`.
- Never ask for keys or tokens in chat.

### Dataset

- The labelled benchmark dataset (`dataset_dir` in config, with `SHELF_DATA` or `--data` overrides) is **read-only**.
  Its 30 cases include 14 with a known primary foreign-item zone and 16 with no alert.
- The showcase set in `data/pair-NN/` contains baseline and scenario images and zone polygons. The app reads
  those files and writes its state to `results/webapp/`. `data/labels.json` is the one answer key there: reference
  answers for the 21 scenarios, suggested by Claude from the images and then checked and corrected by the project
  owner, whose verdict is final. Only
  `webapp/report.py` reads it, to score saved verdicts for Original results; no model ever sees it.

### Real API calls

- Tests and development use `--dry-run` and fake transports.
- Make real calls only when the user asks, within the budget they state. Pass `--budget-usd` to the benchmark,
  Shelf Watch server or cost study as appropriate, and report what was spent.
- LLM Foundry answers `429 too_many_errors` after repeated failures. Stop and wait; don't hammer it.

## 5. Testing without bias

The 30 labelled cases are a **test set**, not a training set. A result counts only if the system did not see, and
was not tuned to, the cases it is scored on.

1. **Generic changes only.** Every change to a prompt, threshold, margin, image size, padding or code must be
   justifiable without naming a case. "Models confuse X with Y in general" is a valid reason; "this fixes case 05" is
   not. Prompts must not mention products, colours, shelf layouts or any other detail seen in the dataset.
2. **No case-specific code paths.** Never branch on a case ID, zone ID, filename or image content that you know from
   the labels.
3. **Fix settings before you look at results.** The threshold (0.5), margin (0.12), image sizes and prompts are
   fixed before a run. Do not pick the threshold or prompt that scores best on these 30 cases and then report that
   score. Tune on separate data or fresh photos, then confirm once on this set.
4. **Same conditions for every model.** Comparisons use the same cases, prompts (same sha256), mode, image
   preparation and settings. If a model needs an exception (Jev's padding, a VLM's box format), apply it to that
   model through `config.yaml` for every case, and document it.
5. **Labels are for scoring only.** `core/dataset.py` keeps labels on `Case`, and only `core/scoring.py` reads them.
   No prompt, request or image may depend on them.
6. **Report everything.** Report every run, including false alerts, extra zones flagged, zone errors, cost and
   latency, not only the best run. Say when a run was repeated and why.
7. **Retry infrastructure failures only.** Use `--redo-errors` only for zones with no answer (HTTP errors, 429s,
   rejected images). Never rerun a case because its answer was wrong.
8. **Treat small differences as noise.** One or two cases out of 30 is not a meaningful difference. Requests send
   `Cache-Control: no-cache`; runs made before 2026-12-10 did not, so their repeats may be cache replays.
9. **Unit tests stay synthetic.** Tests use generated images and fake HTTP replies. They must not encode expected
   answers from the real dataset.
10. **Record provenance.** Every result records `run_id`, model, settings, prompt file and prompt sha256. A resumed
    benchmark refuses to continue if the prompt has changed. Start a new `--run-id` after any change.

## 6. Engines in detail

### Decision engine (Clef, Jev)

- `POST {gateway}/alpha/decisions` with `{model, state: [text, "Image 1:", image_url part, "Image 2:", image_url part],
  questions}`. Each zone gets one `noul` question `<zone>_foreign` with true and false criteria from the prompt.
- The reply contains `answers[id].noul` = P(yes) and `usage.cost`. Then `foreign_item = p >= threshold`.
- A refusal or missing answer becomes a zone `error`, never a "no".
- Limits: at most 4 images and 64 questions per call. Jev rejects images under 280 px per side or wider than about
  4.4:1, so the pipeline pads with grey at the right or bottom (`image_limits` in config).

### VLM engine (Qwen3-VL, Gemini 3.8 Flash)

- `POST {gateway}/v1/chat/completions` with a system prompt, the images and `response_format: json_object`.
- The reply has one entry per zone: `{zone_id, foreign_item, foreign_probability, box, reason}`. The key
  `foreign_probability` is used rather than `confidence`, because models read "confidence" as certainty in their
  own answer.
- JSON is extracted even from think tags or code fences. If the reply is invalid, one repair retry is made using
  the prompt's `## repair` section. A reply cut off at the token limit is marked as truncated.
- Boxes are converted from the model's grid through the view's region (crop or whole image) to full-image pixels.
- Thinking models (Gemini) spend hidden reasoning tokens. Output is counted as
  `max(completion, total − prompt)`, and `vlm_max_tokens` is 8192.

### Modes

- `whole`: one call per case. The model sees both full images with every zone outlined and labelled by ID. This mode
  is cheaper.
- `pairs`: one call per zone. The model sees the baseline and current crops (zone bbox plus a 12% margin), with the
  zone outlined. This mode gives more detail per zone, but neighbouring items can appear in the margin.

## 7. Workflow

```bash
uv sync
uv run ruff format . && uv run ruff check . && uv run pytest
uv run python run_case.py --engine decision --case 10 --dry-run          # no network, no keys needed
uv run python run_bench.py --engine vlm --mode pairs --run-id my-run --budget-usd 0.10   # real calls: user-approved only
```

- Python 3.12+, uv, pydantic v2 and async httpx. Lines are at most 120 characters.
- Results go to `results/<run_id>/`: `raw/<case>.json`, `raw/<case>/` (images sent, redacted requests, raw replies,
  `annotated.png`), `run.json`, `summary.csv` and `summary.md`.

## 8. Current results (2026-12-10, all 30 cases, default prompts, threshold 0.5)

A case counts as "fully correct" when, in an alert case, exactly the primary zone is flagged, or, in a no-alert
case, no zone is flagged.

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

Two failure patterns recur, and neither has been fixed. Any fix must be validated on new data, following rule 3 in
section 5.

- **Mixed zones at baseline.** A zone that already holds a second kind of item in the baseline gets flagged.
- **Pairs crop margin.** A neighbouring zone's foreign item that is visible in the margin gets this zone flagged as
  well.

## 9. Provider quirks (observed)

- Set `LLMFOUNDRY_BASE_URL` to the LLM Foundry host your account uses.
- The auth header is `Authorization: Bearer <token>:<project>`, where the suffix is `LLMFOUNDRY_PROJECT`.
- LLM Foundry replays a cached response for an identical request. Every request sends `Cache-Control: no-cache`
  (`gateway.headers`), so each call reaches the model.
- Jev through LLM Foundry's Cloudflare route returned 402 (billing). The OpenRouter route works.
- After several failed calls, LLM Foundry answers `429 too_many_errors` for a while, for every model on that token.
- OpenRouter lists decision models at `GET /v1/models?output_modalities=decisions`.

## 10. Shelf Watch demo and cost study

- Page 1 is a top-down story: the problem, an alert preview built from saved verdicts, how it works, then three
  saved checks chosen by rule from saved runs (a majority gives the vision model's answer: one zone, several, none),
  replayed on scroll. **Present** (top right) shows the page full screen as six slides; Esc exits. The opening and
  the three steps share the first screen.
  It never calls a model and never shows the labelled benchmark. The console compares each selected scenario with its
  baseline side by side, with zones. Original results plots frames right against cost per frame for each model
  (cost relative to the cheapest model, log axis by default, linear on request) above the model table.
- **Guided tour** (top right, next to Present) is a narrated walk through the whole page, about 3.5 minutes: the
  voice-over plays cue by cue while the page scrolls, a pointer clicks and a glass spotlight, callouts and text marks
  show what is said. It replays saved results only and puts the visitor's choices back afterwards. Words live in
  `webapp/static/tour/narration.json`; `uv run python -m webapp.tour_audio` renders changed cues with the local Maya
  TTS service (`~/services/maya-tts/start.sh`, voice Ahana, English) into `webapp/static/tour/audio/`. Actions per
  cue are in `webapp/static/tour.js`.
- The first four cameras in the saved order (Camera 02, 06, 04, 01) are visible by default. **More cameras** opens
  the rest and starts collapsed. Camera and scenario order, theme, model choices and selected runs persist. The
  static site resets a visitor's saved choices when the published defaults change.
- `webapp_models` in `config.yaml` lists the models the web app shows and runs: Jev, Qwen and Gemini. Clef is left
  out of the app for now but stays in the CLI and the benchmark. The console runs Jev and Gemini by default.
- The 12 cameras have 21 scenarios. The console saves analysis history and raw model runs in `results/webapp/`.
- **Add shelf** and **Add scenario** write uploaded photos under `results/webapp/`. The original showcase assets
  remain read-only. The static site stores a visitor's photos and zone edits in that browser's IndexedDB.
- Live zone edits are saved per scenario under `results/webapp/zones/`. Analyses save their zone geometry and
  optional single-zone selection.
- **Every Analyze is a new call.** One request per chosen model with the zones shown at that moment; no earlier
  answer is reused and the gateway cache is bypassed.
- **Static = live, read-only.** Stopping `python -m webapp` (or `python -m webapp static`) copies the live store's
  cameras, zones and usable runs (finished, real, whole-frame, made on the current image) into `public/snapshot/`.
  Never show results the models did not produce: no example, placeholder or illustrative verdicts in either version.
  A frame edited after its last run has no result until it is analysed again.
- The latest rerun (2026-12-10) ran all four models once more on all 21 scenarios into `results/webapp/`, with no
  cache replays; those runs are the ones shown. With Jev at 1×, reported costs per frame were Clef 2.65×, Qwen 2.54×
  and Gemini 33.93×. The chooser reads `results/cost_study/summary.json`. See the README for the spread and how to
  rerun or recompute it. Scored against `data/labels.json` (exact set of flagged zones per frame), the same runs
  got Gemini 19/21, Jev 16/21, Qwen 16/21 and Clef 14/21 right (Clef is no longer shown in the app). The console shows the reference answer per
  scenario and marks each shown model's answer as right, a false alarm or a miss (`reference` in the config).
