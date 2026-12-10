# Shelf Watch

Read-only copy of the Shelf Watch console: 12 shelf cameras and 21 later frames, each checked zone by zone for items
that do not belong there. Every verdict, reason and box on the site is a saved result from a real model run
(Clef, Jev, Qwen3-VL and Gemini 3.8 Flash); nothing is staged or made up.

- [Open the site](https://hrmiitm.github.io/shelf-watch/). Page 1 walks through one camera; the console shows every
  camera with its saved runs. Double-click a frame to zoom, pan and see zone boundaries.
- [Original results](https://hrmiitm.github.io/shelf-watch/#original-results) lists the 30-case benchmark scores and
  the latest saved run for every scenario.
- Shelves, photos and zone edits a visitor adds stay in that browser. The site cannot call models.

This branch is generated; do not edit it by hand. The code, prompts, tests and setup are on the
[source branch](https://github.com/hrmiitm/shelf-watch/tree/source). The site is rebuilt from the live app's saved data
with `uv run python -m webapp static --out <checkout of main>` and pushed here; GitHub Pages serves the branch root.
