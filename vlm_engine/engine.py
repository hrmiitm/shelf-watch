"""VLM engine: any vision LLM behind an OpenAI-compatible Chat Completions API.

The model returns strict JSON per zone: foreign_item, foreign_probability (self-reported P(foreign)),
box of the foreign item in the configured box_format, and a short reason.
One repair retry is made when the reply is not valid JSON of the required shape.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import httpx
from PIL import Image
from pydantic import AliasChoices, BaseModel, Field, ValidationError, field_validator

from core.boxes import describe_box_format, to_full_px
from core.config import Model
from core.cost import text_tokens, vlm_image_tokens
from core.gateway import Endpoint, GatewayError, client_scope, post_json
from core.images import EncodedImage
from core.pipeline import View, ViewOutcome, run_pipeline, split_usage, zone_area, zone_text
from core.prompts import Prompt
from core.schema import CaseResult, RunSettings, Usage, ZoneResult
from core.zones import Zone

PROMPT_SECTIONS = ("system", "user", "repair")
OUTPUT_TOKENS_EST = (40, 60)  # dry-run estimate: base + per zone


class VlmAnswer(BaseModel):
    zone_id: str | None = None
    foreign_item: bool
    # Self-reported P(foreign). Named explicitly: models read "confidence" as certainty in their answer.
    foreign_probability: float = Field(validation_alias=AliasChoices("foreign_probability", "confidence"))
    box: list[float] | None = None
    reason: str | None = None

    @field_validator("foreign_probability", mode="before")
    @classmethod
    def _confidence(cls, v: Any) -> float:
        v = float(v)
        if 1 < v <= 100:  # some models answer in percent
            v /= 100
        return min(max(v, 0.0), 1.0)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply: plain, fenced, or embedded in prose."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    candidates = [text]
    candidates += re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if starts:
        start = min(starts)
        end = max(text.rfind("}"), text.rfind("]"))
        if end > start:
            candidates.append(text[start : end + 1])
    for c in candidates:
        try:
            return json.loads(c)
        except ValueError:
            continue
    raise ValueError("reply contains no valid JSON")


def parse_answers(obj: Any, zones: Sequence[Zone]) -> dict[str, VlmAnswer]:
    """Validate the reply shape. Raises ValueError (triggers the repair retry)."""
    if isinstance(obj, dict) and isinstance(obj.get("zones"), list):
        items = obj["zones"]
    elif isinstance(obj, dict):
        items = [obj]
    elif isinstance(obj, list):
        items = obj
    else:
        raise ValueError("expected a JSON object")
    try:
        answers = [VlmAnswer.model_validate(i) for i in items]
    except ValidationError as e:
        raise ValueError(f"invalid zone entry: {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from None
    if len(zones) == 1 and len(answers) == 1:  # pairs: zone_id is optional
        return {zones[0].zone_id: answers[0]}
    by_id = {a.zone_id: a for a in answers if a.zone_id}
    missing = [z.zone_id for z in zones if z.zone_id not in by_id]
    if missing:
        raise ValueError(f"missing zone_id entries: {', '.join(missing)}")
    return {z.zone_id: by_id[z.zone_id] for z in zones}


def message_text(body: Any) -> tuple[str, Usage]:
    """Assistant text + usage from a chat completions response."""
    if not isinstance(body, dict) or not body.get("choices"):
        err = body.get("error") if isinstance(body, dict) else None
        raise GatewayError(f"no choices in response: {str(err or body)[:300]}")
    choice = body["choices"][0]
    content = choice.get("message", {}).get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    u = body.get("usage") or {}
    prompt = int(u.get("prompt_tokens", u.get("input_tokens", 0)) or 0)
    completion = int(u.get("completion_tokens", u.get("output_tokens", 0)) or 0)
    # Some providers (Gemini) leave billed reasoning tokens out of completion_tokens; total_tokens has them.
    total = int(u.get("total_tokens", 0) or 0)
    cost = u.get("cost")
    usage = Usage(
        input_tokens=prompt,
        output_tokens=max(completion, total - prompt),
        cost_usd=float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None,
    )
    text = content or ""
    if choice.get("finish_reason") == "length":
        text += "\n[truncated: finish_reason=length; raise vlm_max_tokens]"
    return text, usage


def build_body(
    view: View,
    prompt: Prompt,
    model_name: str,
    s: RunSettings,
    image_ref: Callable[[EncodedImage], str] | None = None,
) -> dict[str, Any]:
    ref = image_ref or (lambda im: im.data_url())
    current = view.images[-1]
    values = {
        "zone_ids": ", ".join(zone_text(z, s.zone_names) for z in view.zones),
        "zone_id": zone_text(view.zones[0], s.zone_names),
        "zone_area": zone_area(s),
        "box_format": describe_box_format(s.box_format, current.width, current.height),  # type: ignore[arg-type]
    }
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt.render("user", **values)}]
    for i, im in enumerate(view.images, start=1):
        content.append({"type": "text", "text": f"Image {i}:"})
        content.append({"type": "image_url", "image_url": {"url": ref(im)}})
    body: dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": prompt.render("system", **values)},
            {"role": "user", "content": content},
        ],
        "temperature": s.vlm_temperature,
        "max_tokens": s.vlm_max_tokens,
    }
    if s.vlm_reasoning_effort:
        body["reasoning_effort"] = s.vlm_reasoning_effort
    if s.vlm_response_format == "json_object":
        body["response_format"] = {"type": "json_object"}
    return body


def estimate_usage(saved_body: dict[str, Any], view: View, model: Model) -> Usage:
    images = sum(vlm_image_tokens(im.width, im.height, model.image_tokens) for im in view.images)
    base, per_zone = OUTPUT_TOKENS_EST
    return Usage(
        input_tokens=text_tokens(json.dumps(saved_body)) + images,
        output_tokens=base + per_zone * len(view.zones),
    )


class VlmEngine:
    name = "vlm"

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
        settings = settings.model_copy(
            update={
                "prompt_file": self.prompt.path.name,
                "prompt_sha256": self.prompt.sha256,
                "box_format": self.model.box_format,
            }
        )
        async with client_scope(self.client) as client:
            return await run_pipeline(
                lambda view, s: self._ask(client, view, s),
                engine="vlm",
                provider=self.endpoint.provider,
                route=self.endpoint.route,
                model=self.model_name,
                price=self.model.price,
                score_type="self_reported",
                baseline=baseline,
                current=current,
                zones=zones,
                settings=settings,
                run_id=run_id,
                case_id=case_id,
            )

    async def _ask(self, client: httpx.AsyncClient, view: View, s: RunSettings) -> ViewOutcome:
        url = self.url
        body = build_body(view, self.prompt, self.model_name, s)
        saved_body = build_body(view, self.prompt, self.model_name, s, image_ref=lambda im: f"<{im.name}>")
        saved = {"url": url, "headers": self.endpoint.redacted_headers, "body": saved_body}

        def results(**kw: Any) -> list[ZoneResult]:
            return [
                ZoneResult(zone_id=z.zone_id, display_name=z.display_name, score_type="self_reported", **kw)
                for z in view.zones
            ]

        if s.dry_run:
            usage = estimate_usage(saved_body, view, self.model)
            zs = results()
            for zr, u in zip(zs, split_usage(usage, len(zs)), strict=True):
                zr.usage = u
            return ViewOutcome(zs, saved, usage=usage)

        responses: list[Any] = []
        usage, latency = Usage(), 0
        answers: dict[str, VlmAnswer] | None = None
        texts: list[str] = []
        error = None
        try:
            for attempt in range(2):  # first try + one repair retry
                r = await post_json(
                    client, url, self.endpoint.headers, body, s.timeout_s, s.max_retries, self.backoff_s
                )
                responses.append(r.body)
                latency += r.latency_ms
                text, u = message_text(r.body)
                usage += u
                texts.append(text)
                try:
                    answers = parse_answers(extract_json(text), view.zones)
                    break
                except ValueError as e:
                    error = f"invalid JSON reply{' after repair' if attempt else ''}: {e}"
                    body = {
                        **body,
                        "messages": [
                            *body["messages"],
                            {"role": "assistant", "content": text},
                            {"role": "user", "content": self.prompt.render("repair", error=str(e))},
                        ],
                    }
        except GatewayError as e:
            error = str(e)

        if answers is None:
            zs = results(error=error, latency_ms=latency, raw_response=texts[-1] if texts else None)
            for zr, u in zip(zs, split_usage(usage, len(zs)), strict=True):
                zr.usage = u
            return ViewOutcome(zs, saved, responses, usage)

        warnings: list[str] = []
        zs = []
        sent_size = (view.images[-1].width, view.images[-1].height)
        for z, u in zip(view.zones, split_usage(usage, len(view.zones)), strict=True):
            a = answers[z.zone_id]
            box = None
            if a.foreign_item and a.box:
                try:
                    box = to_full_px(a.box, self.model.box_format, sent_size, view.region)
                except (ValueError, ZeroDivisionError) as e:
                    warnings.append(f"{z.zone_id}: ignored invalid box {a.box}: {e}")
            zs.append(
                ZoneResult(
                    zone_id=z.zone_id,
                    display_name=z.display_name,
                    foreign_item=a.foreign_item,
                    score=a.foreign_probability,
                    score_type="self_reported",
                    box_xyxy_px=box,
                    reason=a.reason,
                    latency_ms=latency,
                    usage=u,
                    raw_response=a.model_dump(),
                )
            )
        if len(responses) > 1:
            warnings.append(f"{view.key}: reply needed a repair retry")
        return ViewOutcome(zs, saved, responses, usage, warnings)
