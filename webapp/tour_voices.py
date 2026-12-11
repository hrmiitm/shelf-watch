"""The guided tour's voices: the original voice-over plus cloned voices, chosen in the page's Voice menu.

    uv run python -m webapp.tour_voices list
    uv run python -m webapp.tour_voices clone vikram --label Vikram --reference voices/vikram.wav   # local X-VC
    uv run python -m webapp.tour_voices add anand --label Anand --source DIR   # clips cloned elsewhere
    uv run python -m webapp.tour_voices remove anand
    uv run python -m webapp.tour_voices --tour quick clone ...   # the one-minute tour, in webapp/static/tour/quick/

The original voice-over (webapp.tour_audio) stays in webapp/static/tour/audio/. Each cloned voice gets
webapp/static/tour/voices/<id>/ with audio/<cue>.mp3 and clips.json, and is listed in webapp/static/tour/voices.json.
`clone` runs webapp/xvc_clone.py inside a local X-VC checkout (--xvc, or $XVC_ROOT). Every voice must keep each cue's
length, so the presenters, rendered once from the original voice-over, stay lip-synced. Use only voices of people who
agreed to be cloned.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOUR = Path(__file__).resolve().parent / "static" / "tour"
# the three-minute and one-minute walks, and the two pitches (client, management briefing)
TOURS = {"full": TOUR, "quick": TOUR / "quick", "client": TOUR / "client", "brief": TOUR / "brief"}
XVC = Path(os.environ.get("XVC_ROOT", Path.home() / "Documents/Sep2026/work/haru-model/X-VC"))
ORIGINAL = {"label": "Ahana (Maya TTS)"}
TOLERANCE = 0.1  # seconds a cloned cue may differ from the original before the lips drift


def read_manifest() -> dict:
    path = TOUR / "voices.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"default": "original", "voices": {"original": ORIGINAL}}


def write_manifest(manifest: dict) -> None:
    (TOUR / "voices.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")


def add(voice: str, label: str, source: Path) -> None:
    """Copy one cloned voice in: SOURCE holds clips.json and the cues' mp3 files, directly or under audio/."""
    if voice == "original":
        raise SystemExit("'original' is the voice-over from webapp.tour_audio")
    original = json.loads((TOUR / "clips.json").read_text(encoding="utf-8"))
    clips = json.loads((source / "clips.json").read_text(encoding="utf-8"))
    audio = source / "audio" if (source / "audio").is_dir() else source
    if missing := sorted(set(original) - set(clips)):
        raise SystemExit(f"{voice}: no clips for {missing}")
    if off := [k for k in original if abs(clips[k]["seconds"] - original[k]["seconds"]) > TOLERANCE]:
        raise SystemExit(f"{voice}: these cues changed length, so the presenter would drift: {off}")
    out = TOUR / "voices" / voice
    shutil.rmtree(out, ignore_errors=True)
    (out / "audio").mkdir(parents=True)
    for cue in original:
        shutil.copyfile(audio / f"{cue}.mp3", out / "audio" / f"{cue}.mp3")
    kept = {k: clips[k] for k in original}
    (out / "clips.json").write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8")
    manifest = read_manifest()
    manifest["voices"][voice] = {"label": label}
    write_manifest(manifest)
    size = sum(p.stat().st_size for p in (out / "audio").glob("*.mp3"))
    print(f"{voice}: {len(kept)} clips, {size / 2**20:.1f} MB -> {out}")


def clone(voice: str, label: str, reference: Path) -> None:
    """Convert every cue of the original voice-over into the reference speaker's voice with local X-VC."""
    python = XVC / ".venv" / "bin" / "python"
    if not python.exists():
        raise SystemExit(f"no X-VC environment at {XVC}: pass --xvc or set XVC_ROOT")
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
           "PYTHONPATH": str(XVC), "PYTHONDONTWRITEBYTECODE": "1"}  # fmt: skip
    worker = Path(__file__).resolve().parent / "xvc_clone.py"
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([str(python), str(worker), str(TOUR), str(reference.resolve()), tmp], cwd=XVC, env=env,
                       check=True)  # fmt: skip
        add(voice, label, Path(tmp))


def main(argv: list[str] | None = None) -> None:
    global XVC, TOUR
    p = argparse.ArgumentParser(prog="python -m webapp.tour_voices", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument(
        "--tour",
        choices=TOURS,
        default="full",
        help="which tour: full (3 min), quick (1 min), client or brief (the pitches)",
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    c = sub.add_parser("clone", help="clone the voice-over into a reference speaker's voice (local X-VC)")
    c.add_argument("voice")
    c.add_argument("--label", required=True)
    c.add_argument("--reference", type=Path, required=True, help="10-30 s of clean speech by that person")
    c.add_argument("--xvc", type=Path, help=f"X-VC checkout (default {XVC})")
    a_ = sub.add_parser("add", help="add a voice cloned elsewhere")
    a_.add_argument("voice")
    a_.add_argument("--label", required=True)
    a_.add_argument("--source", type=Path, required=True)
    r = sub.add_parser("remove")
    r.add_argument("voice")
    a = p.parse_args(argv)
    TOUR = TOURS[a.tour]
    if a.command == "list":
        for key, v in read_manifest()["voices"].items():
            print(f"{key:<10} {v['label']}")
    elif a.command == "clone":
        XVC = a.xvc or XVC
        clone(a.voice, a.label, a.reference)
    elif a.command == "add":
        add(a.voice, a.label, a.source)
    elif a.command == "remove":
        manifest = read_manifest()
        if a.voice == "original" or manifest["voices"].pop(a.voice, None) is None:
            sys.exit(f"no cloned voice {a.voice}")
        shutil.rmtree(TOUR / "voices" / a.voice, ignore_errors=True)
        write_manifest(manifest)
        print(f"{a.voice} removed")


if __name__ == "__main__":
    main()
