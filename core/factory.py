"""Build an engine from config + CLI choices. The one entry point for CLIs and a future UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from core.config import AppConfig, Secrets
from core.gateway import resolve_endpoint
from core.pipeline import Engine
from core.prompts import load_prompt
from core.schema import EngineName, RunSettings


@dataclass(frozen=True)
class Choice:
    engine: EngineName
    model: str


def resolve_choice(cfg: AppConfig, engine: EngineName, model: str | None) -> Choice:
    """Default the model from config.yaml and check it exists for this engine."""
    name = model or cfg.defaults[engine]
    cfg.model(name, engine)  # fails fast, listing the available models
    return Choice(engine, name)


def make_settings(cfg: AppConfig, **overrides: Any) -> RunSettings:
    """config.yaml run settings with CLI overrides (None means 'not given')."""
    data = cfg.run.model_dump()
    data.update({k: v for k, v in overrides.items() if v is not None})
    return RunSettings.model_validate(data)


def build_engine(
    cfg: AppConfig,
    secrets: Secrets,
    choice: Choice,
    settings: RunSettings,
    client: httpx.AsyncClient | None = None,
    backoff_s: float = 1.0,
) -> Engine:
    """Validate everything up front (fail fast) and return a ready engine.

    Dry runs need no secrets: missing values stay as {PLACEHOLDERS} in saved URLs.
    """
    endpoint = resolve_endpoint(cfg, secrets, strict=not settings.dry_run)
    model = cfg.model(choice.model, choice.engine)
    prompt_args = (choice.engine, settings.mode)
    if choice.engine == "decision":
        from decision_engine.engine import PROMPT_SECTIONS, DecisionEngine

        prompt = load_prompt(*prompt_args, PROMPT_SECTIONS)
        url = endpoint.url(cfg.gateway.decisions_path)
        return DecisionEngine(endpoint, url, choice.model, model, prompt, client, backoff_s)
    from vlm_engine.engine import PROMPT_SECTIONS, VlmEngine

    prompt = load_prompt(*prompt_args, PROMPT_SECTIONS)
    url = endpoint.url(cfg.gateway.chat_path)
    return VlmEngine(endpoint, url, choice.model, model, prompt, client, backoff_s)
