"""Image helpers: load, resize, encode, draw zone outlines, overlays, alignment."""

from __future__ import annotations

import base64
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from core.zones import BoxPx, Zone, polygon_px

type ImageFormat = Literal["jpeg", "png"]

# Distinct, high-contrast outline colours, cycled per zone.
PALETTE = [
    (0, 200, 255), (255, 170, 0), (0, 220, 120), (255, 60, 200), (120, 120, 255),
    (255, 255, 0), (0, 255, 255), (255, 120, 120), (160, 255, 60), (200, 120, 255),
]  # fmt: skip
RED, GREEN, YELLOW = (230, 30, 30), (40, 200, 70), (255, 220, 0)


@dataclass(frozen=True)
class EncodedImage:
    """The exact bytes sent to a model."""

    name: str  # artifact file name, e.g. "Z03_current.jpg"
    data: bytes
    mime: str
    width: int
    height: int

    def b64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.b64()}"


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def downscale(img: Image.Image, max_long_edge: int) -> Image.Image:
    """Shrink so the long edge is at most `max_long_edge`; never upscale."""
    w, h = img.size
    long_edge = max(w, h)
    if max_long_edge <= 0 or long_edge <= max_long_edge:
        return img
    s = max_long_edge / long_edge
    return img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.Resampling.LANCZOS)


def pad_to_min(img: Image.Image, min_side: int, min_pixels: int = 0, max_aspect: float = 0) -> Image.Image:
    """Pad right/bottom with grey so both sides >= min_side, area >= min_pixels, long/short <= max_aspect.

    Padding at right/bottom keeps the original pixel coordinates unchanged.
    """
    w, h = img.size
    nw, nh = max(w, min_side), max(h, min_side)
    if nw * nh < min_pixels:
        if nw <= nh:
            nw = -(-min_pixels // nh)
        else:
            nh = -(-min_pixels // nw)
    if max_aspect:
        nw, nh = max(nw, math.ceil(nh / max_aspect)), max(nh, math.ceil(nw / max_aspect))
    if (nw, nh) == (w, h):
        return img
    out = Image.new("RGB", (nw, nh), (128, 128, 128))
    out.paste(img, (0, 0))
    return out


def encode(img: Image.Image, name: str, fmt: ImageFormat = "jpeg", quality: int = 90) -> EncodedImage:
    buf = io.BytesIO()
    if fmt == "jpeg":
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        mime, ext = "image/jpeg", "jpg"
    else:
        img.save(buf, format="PNG", optimize=True)
        mime, ext = "image/png", "png"
    return EncodedImage(f"{name}.{ext}", buf.getvalue(), mime, img.width, img.height)


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def _style(img: Image.Image) -> tuple[int, int]:
    """Line width and font size that scale with the image."""
    long_edge = max(img.size)
    return max(2, round(long_edge / 400)), max(12, round(long_edge / 45))


def _label(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, colour, font_size: int) -> None:
    font = _font(font_size)
    x, y = xy
    left, top, right, bottom = draw.textbbox((x, y), text, font=font)
    pad = max(2, font_size // 6)
    draw.rectangle((left - pad, top - pad, right + pad, bottom + pad), fill=(0, 0, 0))
    draw.text((x, y), text, fill=colour, font=font)


def draw_zones(
    img: Image.Image,
    zones: Sequence[Zone],
    labels: dict[str, str],
    full_size: tuple[int, int] | None = None,
    region: BoxPx | None = None,
    colours: dict[str, tuple[int, int, int]] | None = None,
) -> Image.Image:
    """Return a copy of `img` with zone polygons outlined and labelled.

    `labels` maps zone_id -> text to draw; callers decide whether names appear.
    `img` shows `region` (a rectangle of an image of `full_size`), possibly resized.
    Defaults: full_size = img size, region = the whole image.
    """
    out = img.copy()
    draw = ImageDraw.Draw(out)
    fw, fh = full_size or img.size
    rx1, ry1, rx2, ry2 = region or (0, 0, fw, fh)
    sx, sy = img.width / (rx2 - rx1), img.height / (ry2 - ry1)
    line_w, font_size = _style(out)
    for i, zone in enumerate(zones):
        colour = (colours or {}).get(zone.zone_id, PALETTE[i % len(PALETTE)])
        pts = [((x - rx1) * sx, (y - ry1) * sy) for x, y in polygon_px(zone, fw, fh)]
        draw.line([*pts, pts[0]], fill=colour, width=line_w, joint="curve")
        text = labels.get(zone.zone_id)
        if text:
            lx = min(max(min(p[0] for p in pts) + line_w * 2, 0), max(0, out.width - font_size * 3))
            ly = min(max(min(p[1] for p in pts) + line_w * 2, 0), max(0, out.height - font_size * 2))
            _label(draw, (lx, ly), text, colour, font_size)
    return out


def annotate_result(
    current: Image.Image,
    zones: Sequence[Zone],
    flagged: dict[str, bool | None],
    scores: dict[str, float | None],
    boxes: dict[str, BoxPx | None],
) -> Image.Image:
    """Human-facing overlay: flagged zones red, others green, foreign-item boxes yellow."""
    colours = {z.zone_id: RED if flagged.get(z.zone_id) else GREEN for z in zones}
    labels = {}
    for z in zones:
        s = scores.get(z.zone_id)
        labels[z.zone_id] = z.zone_id + ("" if s is None else f" {s:.2f}")
    out = draw_zones(current, zones, labels, colours=colours)
    draw = ImageDraw.Draw(out)
    line_w, font_size = _style(out)
    for zid, box in boxes.items():
        if box is not None:
            draw.rectangle(box, outline=YELLOW, width=line_w + 1)
            _label(draw, (box[0] + line_w, box[1] + line_w), zid, YELLOW, font_size)
    return out


@dataclass(frozen=True)
class Alignment:
    image: Image.Image
    ok: bool
    inliers: int
    matches: int
    warning: str | None = None


def align_to(current: Image.Image, baseline: Image.Image, min_inliers: int = 40) -> Alignment:
    """Warp `current` onto `baseline` with ORB + RANSAC homography.

    On weak or failed alignment, returns the unaligned image with ok=False and a warning.
    The result always has the baseline's size when ok, else the current's own size.
    """
    g_cur = cv2.cvtColor(np.asarray(current), cv2.COLOR_RGB2GRAY)
    g_base = cv2.cvtColor(np.asarray(baseline), cv2.COLOR_RGB2GRAY)
    orb = cv2.ORB_create(nfeatures=5000)
    kc, dc = orb.detectAndCompute(g_cur, None)
    kb, db = orb.detectAndCompute(g_base, None)
    if dc is None or db is None or len(kc) < 8 or len(kb) < 8:
        return Alignment(current, False, 0, 0, "align: too few features; using unaligned image")
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(dc, db, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(good) < 8:
        return Alignment(current, False, 0, len(good), "align: too few matches; using unaligned image")
    src = np.float32([kc[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    h, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    inliers = int(mask.sum()) if mask is not None else 0
    if h is None or inliers < min_inliers or not _plausible(h):
        return Alignment(
            current, False, inliers, len(good),
            f"align: weak homography ({inliers} inliers of {len(good)} matches); using unaligned image",
        )  # fmt: skip
    warped = cv2.warpPerspective(np.asarray(current), h, baseline.size, flags=cv2.INTER_LINEAR)
    return Alignment(Image.fromarray(warped), True, inliers, len(good))


def _plausible(h: np.ndarray) -> bool:
    """Reject degenerate homographies (flips, extreme scale or perspective)."""
    det = float(np.linalg.det(h[:2, :2]))
    return 0.5 < det < 2.0 and abs(h[2, 0]) < 2e-3 and abs(h[2, 1]) < 2e-3
