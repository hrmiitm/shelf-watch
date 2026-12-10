"""Token estimates (dry runs) and cost = usage x config prices."""

from __future__ import annotations

import math

from core.config import ImageTokens, Price
from core.schema import Usage


def text_tokens(text: str) -> int:
    """Rough estimate: ~4 characters per token."""
    return math.ceil(len(text) / 4)


def decision_image_tokens(width: int, height: int) -> int:
    """Dry-run estimate of image tokens for decision models, using the Clef docs formula.

    Each image is scaled to about 1 MP (up to ~256x256 if very small), sides rounded to
    multiples of 32, tokens = (w/32) * (h/32) + 3, capped at 1024.
    """
    area = width * height
    s = 1.0
    if area > 1_000_000:
        s = math.sqrt(1_000_000 / area)
    elif area < 65_000:
        s = math.sqrt(65_536 / area)
    w = max(32, round(width * s / 32) * 32)
    h = max(32, round(height * s / 32) * 32)
    return min(1024, (w // 32) * (h // 32) + 3)


def vlm_image_tokens(width: int, height: int, spec: ImageTokens) -> int:
    if spec.fixed is not None:
        return spec.fixed
    return min(spec.cap, math.ceil(width / spec.patch_px) * math.ceil(height / spec.patch_px))


def cost_usd(usage: Usage, price: Price | None) -> float | None:
    if price is None:
        return None
    return round((usage.input_tokens * price.input + usage.output_tokens * price.output) / 1e6, 8)
