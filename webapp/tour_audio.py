"""Render the guided tour's voice-over with the local Maya TTS service.

    ~/services/maya-tts/start.sh                     # the service listens on 127.0.0.1:8765
    uv run python -m webapp.tour_audio               # renders new or changed cues only
    uv run python -m webapp.tour_audio --force       # renders every cue again
    uv run python -m webapp.tour_audio --tour quick  # the one-minute tour, in webapp/static/tour/quick/

Reads webapp/static/tour/narration.json (the words, voice and seed) and writes one MP3 per cue to
webapp/static/tour/audio/ and their lengths to webapp/static/tour/clips.json, which the page reads. A cue's optional
"speak" text is what the voice says when it should differ from the caption (a spelling that reads better aloud),
and an optional "seed" retries one cue whose take dropped or repeated words. A script's optional "speed" (1 = normal)
slows or quickens the whole voice-over.
Nothing here calls a paid API: the service is local.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

import httpx

TOUR = Path(__file__).resolve().parent / "static" / "tour"
# the three-minute and one-minute walks, and the two pitches (client, management briefing)
TOURS = {"full": TOUR, "quick": TOUR / "quick", "client": TOUR / "client", "brief": TOUR / "brief"}
TTS = "http://127.0.0.1:8765/v1/audio/speech"
# trim the silence the voice leaves at either end, even out loudness, small mono MP3
FILTER = (
    "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
    "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)


def _key(cue: dict, script: dict) -> str:
    said = cue.get("speak") or cue["text"]
    key = [said, script["voice"], script["language"], cue.get("seed", script["seed"])]
    if script.get("speed", 1) != 1:
        key.append(script["speed"])
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:12]


def _seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True)  # fmt: skip
    return round(float(out.stdout.strip()), 3)


def render(force: bool = False) -> dict[str, dict]:
    script = json.loads((TOUR / "narration.json").read_text(encoding="utf-8"))
    out = TOUR / "audio"
    out.mkdir(exist_ok=True)
    manifest_path = TOUR / "clips.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    clips: dict[str, dict] = {}
    with httpx.Client(timeout=300, trust_env=False) as client:
        for cue in script["cues"]:
            key, mp3 = _key(cue, script), out / f"{cue['id']}.mp3"
            if not force and old.get(cue["id"], {}).get("v") == key and mp3.exists():
                clips[cue["id"]] = old[cue["id"]]
                continue
            body = {
                "model": "maya2-native",
                "input": cue.get("speak") or cue["text"],
                "voice": script["voice"],
                "language": script["language"],
                "seed": cue.get("seed", script["seed"]),
                "speed": script.get("speed", 1),
                "response_format": "wav",
            }
            r = client.post(TTS, json=body)
            r.raise_for_status()
            with tempfile.NamedTemporaryFile(suffix=".wav") as wav:
                wav.write(r.content)
                wav.flush()
                encode = ["-af", FILTER, "-ac", "1", "-ar", "24000", "-b:a", "64k"]
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav.name, *encode, str(mp3)], check=True)
            clips[cue["id"]] = {"v": key, "seconds": _seconds(mp3)}
            print(f"{cue['id']:<12} {clips[cue['id']]['seconds']:6.2f}s  {cue['text'][:70]}")
    for stale in out.glob("*.mp3"):  # cues that were removed from the script
        if stale.stem not in clips:
            stale.unlink()
    manifest_path.write_text(json.dumps(clips, indent=1) + "\n", encoding="utf-8")
    total = sum(c["seconds"] for c in clips.values())
    print(f"{len(clips)} clips, {total / 60:.1f} min of speech -> {out}")
    return clips


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m webapp.tour_audio", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--force", action="store_true", help="render every cue again")
    p.add_argument(
        "--tour",
        choices=TOURS,
        default="full",
        help="which tour: full (3 min), quick (1 min), client or brief (the pitches)",
    )
    a = p.parse_args(argv)
    global TOUR
    TOUR = TOURS[a.tour]
    render(a.force)


if __name__ == "__main__":
    main()
