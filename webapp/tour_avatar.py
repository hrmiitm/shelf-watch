"""Render the guided tour's presenters: one lip-synced clip per narration cue, from the local MuseTalk service.

    ~/services/musetalk/start.sh                                         # the service listens on 127.0.0.1:8766
    uv run python -m webapp.tour_avatar --avatar me --label Me --video ~/Videos/me.mp4   # prepare once, then render
    uv run python -m webapp.tour_avatar --avatar me                      # render new or changed cues again
    uv run python -m webapp.tour_avatar --avatar me --off                # remove that presenter
    uv run python -m webapp.tour_avatar --tour quick --avatar me                     # the one-minute tour

Clips are rendered from the original voice-over (webapp/static/tour/audio/<cue>.mp3, from webapp.tour_audio). The
cloned voices (webapp.tour_voices) keep every cue's exact timing, so the same clips stay in sync with any voice. They go
to webapp/static/tour/avatars/<avatar>/ and are listed in webapp/static/tour/avatars.json, which the page reads to fill
its Presenter menu. The footage continues from one cue to the next, so the presenter's movement does not restart each
line. Each presenter also gets idle.mp4, the same footage over silence (moving, mouth closed), which the page loops
between lines while it scrolls or pauses, starting from the pose the last line ended on. --source renders from another
prepared avatar of the same person while the presenter keeps its id. Nothing here calls a paid API: the service is
local.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx

TOUR = Path(__file__).resolve().parent / "static" / "tour"
# the three-minute and one-minute walks, and the two pitches (client, management briefing)
TOURS = {"full": TOUR, "quick": TOUR / "quick", "client": TOUR / "client", "brief": TOUR / "brief"}
SERVICE = "http://127.0.0.1:8766"
HEIGHT = 400  # the presenter is shown at about 200 px wide; 400 px high stays sharp on dense screens


def read_manifest() -> dict:
    path = TOUR / "avatars.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"avatars": {}}


def write_manifest(manifest: dict) -> None:
    (TOUR / "avatars.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")


def render(
    avatar: str,
    video: Path | None,
    label: str | None,
    force: bool = False,
    crop: str | list = "bust",
    source: str | None = None,
    height: int = HEIGHT,
) -> dict:
    source = source or avatar  # the avatar prepared in the MuseTalk service
    clips = json.loads((TOUR / "clips.json").read_text(encoding="utf-8"))
    script = json.loads((TOUR / "narration.json").read_text(encoding="utf-8"))
    out = TOUR / "avatars" / avatar
    out.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest()
    old = manifest["avatars"].get(avatar, {})
    with httpx.Client(base_url=SERVICE, timeout=3600, trust_env=False) as c:
        health = c.get("/health").json()
        if not health["ready"]:
            raise SystemExit(f"MuseTalk is not ready: {health}")
        if video:
            r = c.post(
                "/avatars", params={"wait": True}, json={"avatar_id": source, "video_path": str(video.resolve())}
            )
            if r.json().get("status") != "done":
                raise SystemExit(f"preparing the avatar failed: {r.text}")
            old = {"label": old.get("label")}
        info = c.get(f"/avatars/{source}").json()
        frames = max(1, int(info["frames"]))
        result = {"label": label or old.get("label") or avatar.title(), "prepared": info["created"], "clips": {}}
        start = 0  # where in the footage each cue starts: carry on from the previous cue
        for cue in script["cues"]:
            audio = TOUR / "audio" / f"{cue['id']}.mp3"
            if cue["id"] not in clips or not audio.exists():
                continue
            key = hashlib.sha256(
                json.dumps([clips[cue["id"]]["v"], source, info["created"], start, height, crop]).encode()
            ).hexdigest()[:12]
            mp4 = out / f"{cue['id']}.mp4"
            prev = old.get("clips", {}).get(cue["id"])
            if not force and prev and prev["v"] == key and mp4.exists():
                result["clips"][cue["id"]] = {**prev, "start": start}
            else:
                body = {"audio_path": str(audio), "crop": crop, "height": height, "start_frame": start, "format": "mp4"}
                job = c.post(f"/avatars/{source}/speak", params={"wait": True}, json=body).json()
                if job.get("status") != "done":
                    raise SystemExit(f"{cue['id']}: {job}")
                mp4.write_bytes(c.get(job["result_url"]).content)
                result["clips"][cue["id"]] = {"v": key, "seconds": job["result"]["seconds"], "start": start}
                r = job["result"]
                size = f"{r['width']}x{r['height']}"
                print(f"{avatar} {cue['id']:<12} {r['seconds']:5.2f}s  rendered in {r['render_seconds']:5.1f}s  {size}")
            start = (start + round(clips[cue["id"]]["seconds"] * 25)) % (2 * frames)
        result["idle"] = idle(c, source, info, out, old.get("idle"), force, crop, height)
    for stale in out.glob("*.mp4"):
        if stale.stem not in result["clips"] and stale.stem != "idle":
            stale.unlink()
    manifest = read_manifest()  # another avatar may have been rendered meanwhile
    manifest["avatars"][avatar] = result
    write_manifest(manifest)
    size = sum(p.stat().st_size for p in out.glob("*.mp4"))
    print(f"{avatar}: {len(result['clips'])} presenter clips, {size / 2**20:.1f} MB -> {out}")
    return result


def idle(
    c: httpx.Client, source: str, info: dict, out: Path, prev: dict | None, force: bool, crop, height: int
) -> dict:
    """The presenter between lines: one forward-and-back pass of the footage over silence, so it loops seamlessly."""
    cycle = 2 * max(1, int(info["frames"]))  # footage frames; clip i ends at frame (start + seconds * 25) % cycle
    key = hashlib.sha256(json.dumps(["idle", source, info["created"], cycle, height, crop]).encode()).hexdigest()[:12]
    mp4 = out / "idle.mp4"
    if not force and prev and prev["v"] == key and mp4.exists():
        return prev
    with tempfile.NamedTemporaryFile(suffix=".wav") as wav:
        silence = ["-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", f"{cycle / 25:.2f}"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *silence, wav.name], check=True)
        body = {"audio_path": wav.name, "crop": crop, "height": height, "start_frame": 0, "format": "mp4"}
        job = c.post(f"/avatars/{source}/speak", params={"wait": True}, json=body).json()
    if job.get("status") != "done":
        raise SystemExit(f"idle: {job}")
    mp4.write_bytes(c.get(job["result_url"]).content)
    print(
        f"{source} idle         {job['result']['seconds']:5.2f}s  rendered in {job['result']['render_seconds']:5.1f}s"
    )
    return {"v": key, "seconds": job["result"]["seconds"]}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m webapp.tour_avatar", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    p.add_argument("--avatar", required=True, help="avatar id in the MuseTalk service, also its folder name")
    p.add_argument("--video", type=Path, help="prepare the avatar from this video (or photo) first")
    p.add_argument("--label", help="name shown in the Presenter menu")
    p.add_argument("--force", action="store_true", help="render every cue again")
    p.add_argument("--crop", default="bust", help="bust, face, full, or X,Y,W,H in the prepared avatar's pixels")
    p.add_argument("--off", action="store_true", help="remove this presenter from the tour")
    p.add_argument(
        "--tour",
        choices=TOURS,
        default="full",
        help="which tour: full (3 min), quick (1 min), client or brief (the pitches)",
    )
    p.add_argument("--source", help="prepared avatar to render from, if not the same id (prepared from --video)")
    p.add_argument("--height", type=int, default=HEIGHT, help=f"clip height in pixels (default {HEIGHT})")
    a = p.parse_args(argv)
    global TOUR
    TOUR = TOURS[a.tour]
    if a.off:
        shutil.rmtree(TOUR / "avatars" / a.avatar, ignore_errors=True)
        manifest = read_manifest()
        manifest["avatars"].pop(a.avatar, None)
        write_manifest(manifest)
        print(f"presenter {a.avatar} removed")
        return
    crop = [int(v) for v in a.crop.split(",")] if "," in a.crop else a.crop
    render(a.avatar, a.video, a.label, a.force, crop, a.source, a.height)


if __name__ == "__main__":
    main()
