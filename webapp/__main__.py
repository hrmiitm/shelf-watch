"""Shelf Watch, one entry point for both versions of the app.

    uv run python -m webapp                      # = live: local app at http://127.0.0.1:8770
    uv run python -m webapp live --budget-usd 1  # analyze, edit zones, add shelves; Ctrl+C stops it and writes public/
    uv run python -m webapp static               # write public/ without starting the app
    uv run python -m webapp static --serve       # ... and serve it at http://127.0.0.1:8771 to check it

`live --help` and `static --help` list the options. Both read the same cameras (data/) and the same saved results
(results/webapp/), so public/ shows exactly what the live app has analysed. GitHub Pages deploys public/ when it is
pushed to main.
"""

from __future__ import annotations

import sys


def main(argv: list[str]) -> None:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        raise SystemExit(0)
    command, rest = (argv[0], argv[1:]) if argv and argv[0] in ("live", "static") else ("live", argv)
    if rest and not rest[0].startswith("-"):
        print(__doc__)
        raise SystemExit(2)
    if command == "live":
        from webapp.server import main as live

        live(rest)
    else:
        from webapp.export import main as static

        static(rest)


if __name__ == "__main__":
    main(sys.argv[1:])
