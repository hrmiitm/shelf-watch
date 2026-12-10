"""Run settings and the output format shared by both engines."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

type EngineName = Literal["decision", "vlm"]
type Mode = Literal["whole", "pairs"]


class RunSettings(BaseModel):
    """Everything that changes what is sent to a model. Recorded verbatim in each result."""

    model_config = ConfigDict(extra="forbid")

    mode: Mode = "whole"
    threshold: float = Field(0.5, ge=0, le=1)
    margin: float = Field(0.12, ge=0, le=2)
    align: bool = False
    zone_names: bool = False
    pairs_outline: bool = True
    whole_long_edge: int = Field(1536, ge=64)
    crop_long_edge: int = Field(1536, ge=64)
    image_format: Literal["jpeg", "png"] = "jpeg"
    jpeg_quality: int = Field(90, ge=30, le=100)
    concurrency: int = Field(4, ge=1, le=64)
    timeout_s: float = Field(120, gt=0)
    max_retries: int = Field(3, ge=0, le=10)
    vlm_temperature: float = 0
    vlm_max_tokens: int = 8192  # includes hidden reasoning tokens on thinking models
    vlm_reasoning_effort: str | None = None  # e.g. low | medium | high; sent only when set
    vlm_response_format: Literal["json_object", "none"] = "json_object"
    dry_run: bool = False
    # Filled in by the engine:
    box_format: str | None = None
    image_min_side: int = 0  # pad images (right/bottom) to the model's minimum size; 0 = off
    image_min_pixels: int = 0
    image_max_aspect: float = 0  # pad so long/short side <= this; 0 = off
    prompt_file: str = ""
    prompt_sha256: str = ""


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # cost reported by the provider (e.g. OpenRouter), when it reports one

    def __add__(self, other: Usage) -> Usage:
        costs = [c for c in (self.cost_usd, other.cost_usd) if c is not None]
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cost_usd=sum(costs) if costs else None,
        )


class ZoneResult(BaseModel):
    zone_id: str
    display_name: str = ""  # for humans only; never sent to a model unless zone_names is on
    foreign_item: bool | None = None  # None: no answer (error or dry run)
    score: float | None = None
    score_type: Literal["probability", "self_reported"]
    box_xyxy_px: tuple[int, int, int, int] | None = None
    reason: str | None = None
    latency_ms: int = 0
    usage: Usage = Field(default_factory=Usage)
    error: str | None = None
    raw_response: Any = None


class Totals(BaseModel):
    latency_ms: int = 0  # wall clock for the whole case
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # None when there is neither a reported cost nor a config price
    # reported: provider-reported cost for every call; config_prices: tokens x config.yaml prices; mixed: both
    cost_source: Literal["reported", "config_prices", "mixed", "none"] = "none"
    estimated: bool = False  # True for --dry-run: tokens and cost are estimates


class CaseResult(BaseModel):
    run_id: str
    case_id: str
    engine: EngineName
    provider: str
    route: str | None
    model: str
    mode: Mode
    settings: RunSettings
    warnings: list[str] = Field(default_factory=list)
    zones: list[ZoneResult]
    totals: Totals
    # Exact bytes sent (images), sanitized requests and raw responses; written next to the JSON.
    artifacts: dict[str, bytes] = Field(default_factory=dict, exclude=True, repr=False)

    @property
    def alert(self) -> bool:
        return any(z.foreign_item for z in self.zones)

    @property
    def has_errors(self) -> bool:
        return any(z.error for z in self.zones)
