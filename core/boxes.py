"""Box format conversions: model output -> full-image pixel [x1, y1, x2, y2]."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from core.zones import BoxPx

type BoxFormat = Literal["yxyx_1000", "xyxy_1000", "xyxy_px"]
BOX_FORMATS: tuple[BoxFormat, ...] = ("yxyx_1000", "xyxy_1000", "xyxy_px")

# How each format is described to the model. {w}/{h} are the size of the image the box refers to.
BOX_FORMAT_TEXT: dict[str, str] = {
    "yxyx_1000": "[ymin, xmin, ymax, xmax]: integers from 0 to 1000, relative to image 2's height and width",
    "xyxy_1000": "[xmin, ymin, xmax, ymax]: integers from 0 to 1000, relative to image 2's width and height",
    "xyxy_px": "[xmin, ymin, xmax, ymax]: pixels of image 2, which is {w}x{h} pixels",
}


def describe_box_format(fmt: BoxFormat, sent_w: int, sent_h: int) -> str:
    return BOX_FORMAT_TEXT[fmt].format(w=sent_w, h=sent_h)


def to_full_px(
    box: Sequence[float],
    fmt: BoxFormat,
    sent_size: tuple[int, int],
    region: BoxPx,
) -> BoxPx:
    """Convert a model box to full-image pixels.

    sent_size: (w, h) of the image the model saw (after any downscaling).
    region: the full-image rectangle that sent image covers (whole image or a zone crop).
    Coordinates are reordered if swapped and clamped to the region.
    """
    if len(box) != 4:
        raise ValueError(f"box must have 4 numbers, got {len(box)}")
    a, b, c, d = (float(v) for v in box)
    match fmt:
        case "yxyx_1000":
            nx1, ny1, nx2, ny2 = b / 1000, a / 1000, d / 1000, c / 1000
        case "xyxy_1000":
            nx1, ny1, nx2, ny2 = a / 1000, b / 1000, c / 1000, d / 1000
        case "xyxy_px":
            sw, sh = sent_size
            nx1, ny1, nx2, ny2 = a / sw, b / sh, c / sw, d / sh
        case _:
            raise ValueError(f"unknown box format {fmt!r}; expected one of {BOX_FORMATS}")
    nx1, nx2 = sorted((min(max(nx1, 0.0), 1.0), min(max(nx2, 0.0), 1.0)))
    ny1, ny2 = sorted((min(max(ny1, 0.0), 1.0), min(max(ny2, 0.0), 1.0)))
    rx1, ry1, rx2, ry2 = region
    rw, rh = rx2 - rx1, ry2 - ry1
    return (
        round(rx1 + nx1 * rw),
        round(ry1 + ny1 * rh),
        round(rx1 + nx2 * rw),
        round(ry1 + ny2 * rh),
    )
