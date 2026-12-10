"""Shared engine flow: align -> build views (whole | pairs) -> ask model per view -> CaseResult.

An engine only implements `ask(view, settings) -> ViewOutcome`; everything else is here.
"""

from __future__ import annotations

import asyncio
import io
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from PIL import Image

from core.config import Price
from core.cost import cost_usd
from core.images import EncodedImage, align_to, annotate_result, downscale, draw_zones, encode, pad_to_min
from core.schema import CaseResult, EngineName, RunSettings, Totals, Usage, ZoneResult
from core.zones import BoxPx, Zone, crop_box


class Engine(Protocol):
    """What a UI or CLI needs: one call per case."""

    name: EngineName

    async def analyze(
        self,
        baseline: Image.Image,
        current: Image.Image,
        zones: Sequence[Zone],
        settings: RunSettings,
        *,
        run_id: str = "adhoc",
        case_id: str = "adhoc",
    ) -> CaseResult: ...


@dataclass(frozen=True)
class View:
    """One model call: image 1 = baseline, image 2 = current, about `zones`."""

    key: str  # "whole" or the zone id
    zones: list[Zone]
    images: list[EncodedImage]
    region: BoxPx  # rectangle of the (aligned) current image that image 2 shows


@dataclass
class ViewOutcome:
    zones: list[ZoneResult]  # one per view zone, in view order
    request: dict[str, Any] | None = None  # sanitized: images replaced by their file names
    responses: list[Any] = field(default_factory=list)  # raw response bodies
    usage: Usage = field(default_factory=Usage)
    warnings: list[str] = field(default_factory=list)


type Asker = Callable[[View, RunSettings], Awaitable[ViewOutcome]]


def zone_text(zone: Zone, with_names: bool) -> str:
    """How a zone is referred to in prompts."""
    return f"{zone.zone_id} ({zone.display_name})" if with_names and zone.display_name else zone.zone_id


def zone_area(s: RunSettings) -> str:
    """How a pairs prompt describes where the zone is in a crop."""
    return "the outlined area" if s.pairs_outline else "the whole image"


def zone_drawn_label(zone: Zone, with_names: bool) -> str:
    """What is drawn on model images next to a zone outline."""
    return f"{zone.zone_id} {zone.display_name}" if with_names and zone.display_name else zone.zone_id


def prepare_views(
    baseline: Image.Image, current: Image.Image, zones: Sequence[Zone], s: RunSettings
) -> tuple[list[View], Image.Image, list[str]]:
    """Returns views, the current image in the frame boxes refer to, and warnings."""
    warnings: list[str] = []
    if s.align:
        a = align_to(current, baseline)
        current = a.image
        if a.warning:
            warnings.append(a.warning)
    labels = {z.zone_id: zone_drawn_label(z, s.zone_names) for z in zones}

    def enc(img: Image.Image, name: str) -> EncodedImage:
        if s.image_min_side or s.image_min_pixels or s.image_max_aspect:
            img = pad_to_min(img, s.image_min_side, s.image_min_pixels, s.image_max_aspect)
        return encode(img, name, s.image_format, s.jpeg_quality)

    if s.mode == "whole":
        imgs = []
        for im, tag in ((baseline, "baseline"), (current, "current")):
            small = downscale(im, s.whole_long_edge)
            imgs.append(enc(draw_zones(small, zones, labels, full_size=im.size), f"whole_{tag}"))
        return [View("whole", list(zones), imgs, (0, 0, *current.size))], current, warnings

    views = []
    for z in zones:
        imgs, region = [], (0, 0, 0, 0)
        for im, tag in ((baseline, "baseline"), (current, "current")):
            region = crop_box(z, s.margin, *im.size)
            crop = downscale(im.crop(region), s.crop_long_edge)
            if s.pairs_outline:
                crop = draw_zones(crop, [z], labels, full_size=im.size, region=region)
            imgs.append(enc(crop, f"{z.zone_id}_{tag}"))
        views.append(View(z.zone_id, [z], imgs, region))  # region of the current image
    return views, current, warnings


type ScoreType = Literal["probability", "self_reported"]


def error_outcome(view: View, message: str, score_type: ScoreType) -> ViewOutcome:
    return ViewOutcome(
        [
            ZoneResult(zone_id=z.zone_id, display_name=z.display_name, score_type=score_type, error=message)
            for z in view.zones
        ]
    )


def split_usage(usage: Usage, n: int) -> list[Usage]:
    """Share one call's usage across n zones so that zone usages sum to the call's usage."""
    out = []
    for i in range(n):
        out.append(
            Usage(
                input_tokens=usage.input_tokens // n + (i < usage.input_tokens % n),
                output_tokens=usage.output_tokens // n + (i < usage.output_tokens % n),
                cost_usd=None if usage.cost_usd is None else usage.cost_usd / n,
            )
        )
    return out


async def run_pipeline(
    ask: Asker,
    *,
    engine: EngineName,
    provider: str,
    route: str | None,
    model: str,
    price: Price | None,
    score_type: ScoreType,
    baseline: Image.Image,
    current: Image.Image,
    zones: Sequence[Zone],
    settings: RunSettings,
    run_id: str,
    case_id: str,
) -> CaseResult:
    t0 = time.perf_counter()
    views, frame, warnings = prepare_views(baseline, current, zones, settings)
    sem = asyncio.Semaphore(settings.concurrency)

    async def one(view: View) -> ViewOutcome:
        async with sem:
            try:
                return await ask(view, settings)
            except Exception as e:  # a zone failure must never crash the run
                return error_outcome(view, f"{type(e).__name__}: {e}", score_type)

    outcomes = await asyncio.gather(*(one(v) for v in views))

    by_zone: dict[str, ZoneResult] = {}
    usage = Usage()
    artifacts: dict[str, bytes] = {}
    view_costs: list[tuple[float | None, str]] = []
    for view, out in zip(views, outcomes, strict=True):
        usage += out.usage
        view_costs.append(_view_cost(out.usage, price, settings.dry_run))
        warnings.extend(out.warnings)
        for img in view.images:
            artifacts[img.name] = img.data
        if out.request is not None:
            artifacts[f"request_{view.key}.json"] = _json_bytes(out.request)
        if out.responses:
            artifacts[f"response_{view.key}.json"] = _json_bytes(out.responses)
        for zr in out.zones:
            by_zone[zr.zone_id] = zr

    results = [by_zone[z.zone_id] for z in zones]
    overlay = annotate_result(
        frame,
        zones,
        flagged={r.zone_id: r.foreign_item for r in results},
        scores={r.zone_id: r.score for r in results},
        boxes={r.zone_id: r.box_xyxy_px for r in results},
    )
    buf = io.BytesIO()
    overlay.save(buf, format="PNG")
    artifacts["annotated.png"] = buf.getvalue()
    if settings.dry_run:
        warnings.append("dry run: no model calls made; tokens and cost are estimates")

    return CaseResult(
        run_id=run_id,
        case_id=case_id,
        engine=engine,
        provider=provider,
        route=route,
        model=model,
        mode=settings.mode,
        settings=settings,
        warnings=warnings,
        zones=results,
        totals=Totals(
            latency_ms=0 if settings.dry_run else round((time.perf_counter() - t0) * 1000),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=None if any(c is None for c, _ in view_costs) else round(sum(c or 0 for c, _ in view_costs), 8),
            cost_source=_cost_source([src for _, src in view_costs]),
            estimated=settings.dry_run,
        ),
        artifacts=artifacts,
    )


def _view_cost(usage: Usage, price: Price | None, dry_run: bool) -> tuple[float | None, str]:
    """Prefer the provider-reported cost; else tokens x config prices."""
    if usage.cost_usd is not None and not dry_run:
        return usage.cost_usd, "reported"
    if usage.input_tokens == 0 and usage.output_tokens == 0:
        return 0.0, "free"  # failed call: nothing billed
    return cost_usd(usage, price), "config_prices"


def _cost_source(sources: list[str]) -> Literal["reported", "config_prices", "mixed", "none"]:
    used = set(sources) - {"free"}
    if not used:
        return "none"
    return used.pop() if len(used) == 1 else "mixed"  # type: ignore[return-value]


def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
