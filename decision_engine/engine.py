"""Decision engine: decision models (Clef, Jev) through OpenRouter's Decisions API.

One yes/no ("noul") question per zone. The model returns P(yes) per question;
foreign_item = probability >= threshold. No boxes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import httpx
from PIL import Image

from core.config import Model
from core.cost import decision_image_tokens, text_tokens
from core.gateway import Endpoint, GatewayError, client_scope, post_json
from core.images import EncodedImage
from core.pipeline import View, ViewOutcome, run_pipeline, split_usage, zone_area, zone_text
from core.prompts import Prompt
from core.schema import CaseResult, RunSettings, Usage, ZoneResult
from core.zones import Zone

MAX_IMAGES = 4  # Clef's limit; the strictest of the decision models
MAX_QUESTIONS = 64
PROMPT_SECTIONS = ("state", "question", "true", "false")


def question_id(zone_id: str) -> str:
    """1-64 chars of letters, digits, '_' and '-': accepted by every decision model."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", zone_id)[:56] + "_foreign"


def build_body(
    view: View,
    prompt: Prompt,
    model_name: str,
    zone_names: bool,
    area: str = "the outlined area",
    image_ref: Callable[[EncodedImage], str] | None = None,
) -> dict[str, Any]:
    """OpenRouter Decisions request for one view: {model, state, questions}.

    Images are image_url parts at the top level of the `state` array (the only form Clef accepts).
    `image_ref` swaps image bytes for a label in the saved copy.
    """
    if len(view.images) > MAX_IMAGES:
        raise ValueError(f"decision models accept at most {MAX_IMAGES} images, got {len(view.images)}")
    if len(view.zones) > MAX_QUESTIONS:
        raise ValueError(f"decision models accept at most {MAX_QUESTIONS} questions, got {len(view.zones)}")
    ref = image_ref or (lambda im: im.data_url())
    zone_ids = ", ".join(zone_text(z, zone_names) for z in view.zones)
    state: list[Any] = [prompt.render("state", zone_ids=zone_ids, zone_area=area)]
    for i, im in enumerate(view.images, start=1):
        state += [f"Image {i}:", {"type": "image_url", "image_url": {"url": ref(im)}}]
    questions = {}
    for z in view.zones:
        zid = zone_text(z, zone_names)
        questions[question_id(z.zone_id)] = {
            "type": "noul",
            "instructions": prompt.render("question", zone_id=zid),
            "criteria": {
                "true": prompt.render("true", zone_id=zid),
                "false": prompt.render("false", zone_id=zid),
            },
        }
    return {"model": model_name, "state": state, "questions": questions}


def parse_response(body: Any, zones: Sequence[Zone]) -> tuple[dict[str, float | str], Usage]:
    """Map zone_id -> probability, or an error string for that zone."""
    if not isinstance(body, dict) or not isinstance(body.get("answers"), dict):
        err = body.get("error") if isinstance(body, dict) else None
        raise GatewayError(f"response has no 'answers' object: {str(err or body)[:300]}")
    u = body.get("usage") or {}
    cost = u.get("cost")  # OpenRouter reports the exact charge
    usage = Usage(
        input_tokens=int(u.get("input_tokens", 0)),
        output_tokens=int(u.get("output_tokens", 0)),
        cost_usd=float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None,
    )
    out: dict[str, float | str] = {}
    for z in zones:
        ans = body["answers"].get(question_id(z.zone_id))
        p = ans.get("noul") if isinstance(ans, dict) else None
        if isinstance(p, int | float) and not isinstance(p, bool) and 0 <= p <= 1:
            out[z.zone_id] = float(p)
        else:  # refusal, missing key, or unexpected type: "not answered", never a negative verdict
            out[z.zone_id] = f"no noul answer for {question_id(z.zone_id)}: {str(ans)[:200]}"
    return out, usage


def estimate_usage(saved_body: dict[str, Any], view: View) -> Usage:
    """Dry-run estimate: text of the body (images as names) + image tokens."""
    images = sum(decision_image_tokens(im.width, im.height) for im in view.images)
    return Usage(input_tokens=text_tokens(json.dumps(saved_body)) + images, output_tokens=len(view.zones))


class DecisionEngine:
    name = "decision"

    def __init__(
        self,
        endpoint: Endpoint,
        url: str,
        model_name: str,
        model: Model,
        prompt: Prompt,
        client: httpx.AsyncClient | None = None,
        backoff_s: float = 1.0,
    ) -> None:
        self.endpoint, self.url, self.model_name, self.model, self.prompt = endpoint, url, model_name, model, prompt
        self.client, self.backoff_s = client, backoff_s

    async def analyze(
        self,
        baseline: Image.Image,
        current: Image.Image,
        zones: Sequence[Zone],
        settings: RunSettings,
        *,
        run_id: str = "adhoc",
        case_id: str = "adhoc",
    ) -> CaseResult:
        lim = self.model.image_limits
        settings = settings.model_copy(
            update={
                "prompt_file": self.prompt.path.name,
                "prompt_sha256": self.prompt.sha256,
                "box_format": None,
                "image_min_side": lim.min_side,
                "image_min_pixels": lim.min_pixels,
                "image_max_aspect": lim.max_aspect,
            }
        )
        async with client_scope(self.client) as client:
            return await run_pipeline(
                lambda view, s: self._ask(client, view, s),
                engine="decision",
                provider=self.endpoint.provider,
                route=self.endpoint.route,
                model=self.model_name,
                price=self.model.price,
                score_type="probability",
                baseline=baseline,
                current=current,
                zones=zones,
                settings=settings,
                run_id=run_id,
                case_id=case_id,
            )

    async def _ask(self, client: httpx.AsyncClient, view: View, s: RunSettings) -> ViewOutcome:
        args = (view, self.prompt, self.model_name, s.zone_names, zone_area(s))
        body = build_body(*args)
        saved = {
            "url": self.url,
            "headers": self.endpoint.redacted_headers,
            "body": build_body(*args, image_ref=lambda im: f"<{im.name}>"),
        }

        def results(**kw: Any) -> list[ZoneResult]:
            return [
                ZoneResult(zone_id=z.zone_id, display_name=z.display_name, score_type="probability", **kw)
                for z in view.zones
            ]

        if s.dry_run:
            usage = estimate_usage(saved["body"], view)
            zs = results()
            for zr, u in zip(zs, split_usage(usage, len(zs)), strict=True):
                zr.usage = u
            return ViewOutcome(zs, saved, usage=usage)

        try:
            r = await post_json(
                client, self.url, self.endpoint.headers, body, s.timeout_s, s.max_retries, self.backoff_s
            )
            answers, usage = parse_response(r.body, view.zones)
        except GatewayError as e:
            return ViewOutcome(results(error=str(e)), saved)

        raw_answers = r.body.get("answers", {})
        zs = []
        for z, u in zip(view.zones, split_usage(usage, len(view.zones)), strict=True):
            a = answers[z.zone_id]
            common = {
                "zone_id": z.zone_id,
                "display_name": z.display_name,
                "score_type": "probability",
                "latency_ms": r.latency_ms,
                "usage": u,
                "raw_response": raw_answers.get(question_id(z.zone_id)),
            }
            if isinstance(a, str):
                zs.append(ZoneResult(**common, error=a))
            else:
                zs.append(ZoneResult(**common, foreign_item=a >= s.threshold, score=a))
        return ViewOutcome(zs, saved, [r.body], usage)
