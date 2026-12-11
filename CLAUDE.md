# CLAUDE.md

Detects foreign items in retail shelf zones by comparing a baseline photo with a current photo. The repository
holds the engine layer, CLI, benchmark and a small local POC web app (`webapp/`, stdlib server, no framework). Keep the
engines importable and UI-agnostic: `core.factory.build_engine` → `await engine.analyze(...)` → `CaseResult`.

**Read [AGENTS.md](AGENTS.md)** for the architecture, use cases, config, models, results and the full rules.

## The question per zone

"Does this zone now contain an item that is not that zone's product?"

- Foreign: an item from another zone, or from anywhere else.
- Not foreign: removals or purchases, empty gaps, the same product rearranged, restocked or shifted, lighting or
  exposure changes, reflections, and small camera shifts.

## Models in use (all through the LLM Foundry → OpenRouter gateway in `config.yaml`)

| `--model` | engine | cost per case (whole / pairs) |
|---|---|---|
| `cloudflare/clef` (default) | decision | $0.0005 / $0.0006 |
| `typesafe/jev-1.14` | decision | $0.0002 / $0.0003 |
| `qwen/qwen3-vl-235b-a22b-instruct` (default) | vlm | $0.0006 / $0.0007 |
| `google/gemini-3.8-flash` | vlm | $0.0054 / $0.0119 |

## Where the project stands

- All four models completed the 30-case benchmark in both modes. Gemini scored 30/30 in each, with Qwen at
  28/30 in each. See AGENTS.md section 8 and `results/final-*/summary.md` for scores, costs and failure patterns.
- Shelf Watch has a walkthrough and a console with 12 cameras and 21 scenarios, all analysed.
  `uv run python -m webapp` runs it locally with real calls; Ctrl+C writes the read-only copy into `public/`, which
  GitHub Actions deploys to https://hrmiitm.github.io/shelf-watch/ on push. One branch, `main`, holds everything.
  Both versions show only real saved results; every Analyze click is a new model call (`Cache-Control: no-cache`).
- The web app shows and runs only `webapp_models` from `config.yaml` (Jev, Qwen, Gemini); Clef is left out of the
  app for now but stays in the CLI and the benchmark.
- The model chooser reads `results/cost_study/summary.json`, from a fresh rerun of all four models on all 21
  scenarios (2026-12-10, $0.21, no cache replays): per frame Clef 2.65×, Qwen 2.54× and Gemini 33.93× Jev.
- Shelf Watch's **Guided tour** offers two tours, both narrated by Maya TTS only: **1 minute** (the client pitch)
  and **3 minutes** (the walkthrough), listed in `webapp/static/tour/tours.json`. Cloned voices, lip-synced AI
  presenters, an older 1-minute tour and a management briefing exist but are kept outside the repo. All are rendered
  offline from local GPU services, not paid APIs. **Read AGENTS.md section 11 before changing a tour**: what is
  published, where the rest is kept, the order of the rebuild steps, and what was tried and rejected. Use the faces
  and voices only of the people listed there, who agreed.

## Hard rules

- **Models are blind to labels.** A model sees only images and zone IDs.
  - Never send or draw filenames, case IDs or titles, annotations, `expected_contents`, metadata or labels.
  - `display_name` is sent only with `--zone-names on` (default off).
- **Tests are unbiased.** The 30 cases are a test set.
  - Never tune prompts, thresholds, margins or code to particular cases, and never branch on case or zone IDs.
  - Prompts in `prompts/*.md` stay short and generic, with no products, colours or layouts from the dataset.
  - Fix settings before a run, and compare models under identical settings and prompts.
  - Report every run, including failures. Use `--redo-errors` only for infrastructure errors, never for wrong answers.
  - See AGENTS.md section 5.
- **The labelled benchmark dataset is read-only.** The only answer key in `data/` is `data/labels.json` (added at
  the user's request): reference answers for the 21 showcase scenarios, checked by the project owner, read only by
  `webapp/report.py` to score saved verdicts. Never pass it to a model or tune anything on it.
- **Secrets live only in `.env`.**
  - Never log, print or save them; saved requests show headers as `<redacted>`.
  - Never ask for keys or tokens in chat.
- **Real API calls happen only when the user asks, within their stated budget.**
  - Pass `--budget-usd` to the benchmark, Shelf Watch server or cost study as appropriate, and report the spend.
  - Otherwise use `--dry-run`, and use fake transports (respx) in tests.
- **No guessing provider docs.** If provider docs can't be found, add a clear `TODO`; `gateway.py` refuses to run with
  one and names it.
- **Keep it small.** No frameworks, plugin systems or deep class hierarchies. Geometry stays as pure, tested functions.
- **Record provenance.** Every result records `run_id`, settings, model, prompt file and prompt sha256.

## Workflow

```bash
uv run ruff format . && uv run ruff check . && uv run pytest
uv run python run_case.py --engine decision --case 10 --dry-run
```

- **New model:** add one entry under `models` in `config.yaml` with `engine`, `price` marked "verify" and, for a VLM,
  `box_format`.
- **New gateway:** edit only the `gateway` block and `.env`.
- **Code style:** Python 3.12+, uv, pydantic v2, async httpx. Lines are at most 120 characters.
