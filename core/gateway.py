"""Gateway: config.yaml `gateway` -> URL + headers, and POST JSON with retries.

Request bodies never depend on the gateway. This module only decides where a body goes and
which headers go with it.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx

from core.config import AppConfig, ConfigError, Secrets

_VAR = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524}


@dataclass(frozen=True)
class Endpoint:
    provider: str
    route: str | None
    base_url: str  # no trailing slash
    headers: dict[str, str] = field(repr=False)  # may hold secrets: never log or save

    def url(self, path: str) -> str:
        return self.base_url + path

    @property
    def redacted_headers(self) -> dict[str, str]:
        return {k: "<redacted>" for k in self.headers}


def _render(template: str, secrets: Secrets, where: str, strict: bool) -> str:
    if "TODO" in template:
        raise ConfigError(f"{where} still has a TODO placeholder in config.yaml: {template!r}")

    def sub(m: re.Match[str]) -> str:
        value = secrets.get(m.group(1))
        if value is None:
            if strict:
                raise ConfigError(f"{m.group(1)} is not set; add it to .env (needed by {where})")
            return m.group(0)  # dry run: leave the placeholder visible
        return value

    return _VAR.sub(sub, template)


def resolve_endpoint(cfg: AppConfig, secrets: Secrets, strict: bool = True) -> Endpoint:
    """Render the gateway's base URL and headers from .env values.

    strict=False (dry run) leaves missing {VARS} visible in the URL and never renders header values.
    """
    g = cfg.gateway
    where = "config.yaml gateway"
    base = _render(g.base_url, secrets, where, strict).rstrip("/")
    if strict and not base.startswith(("http://", "https://")):
        raise ConfigError(f"{where} base_url must start with http(s)://, got {base!r}")
    # Dry run: keep header names (shown redacted in saved requests) but never render secrets.
    headers = {k: _render(v, secrets, where, strict) if strict else "" for k, v in g.headers.items()}
    return Endpoint(g.provider, g.route, base, headers)


class GatewayError(Exception):
    """An HTTP call failed after retries. Message is safe to record (no secrets)."""


@dataclass
class PostResult:
    body: Any
    latency_ms: int


async def post_json(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_s: float,
    max_retries: int,
    backoff_s: float = 1.0,
) -> PostResult:
    """POST JSON; retry 429/5xx/network errors with exponential backoff (honours Retry-After)."""
    attempt = 0
    t0 = time.perf_counter()  # latency includes retries: it is what the caller waited
    while True:
        try:
            r = await client.post(url, json=body, headers=headers, timeout=timeout_s)
        except httpx.HTTPError as e:
            if attempt >= max_retries:
                raise GatewayError(f"{type(e).__name__} after {attempt + 1} attempts: {e}") from None
            delay = None
        else:
            latency = round((time.perf_counter() - t0) * 1000)
            if r.status_code < 300:
                try:
                    return PostResult(r.json(), latency)
                except ValueError:
                    msg = f"HTTP {r.status_code}: response is not JSON: {r.text[:300]!r}"
                    raise GatewayError(msg) from None
            if r.status_code not in RETRY_STATUS or attempt >= max_retries:
                raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}")
            delay = _retry_after(r)
        attempt += 1
        if delay is None:
            delay = backoff_s * 2 ** (attempt - 1) * (1 + random.random() / 4)
        await asyncio.sleep(min(delay, 60.0))


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        return None


@asynccontextmanager
async def client_scope(client: httpx.AsyncClient | None) -> AsyncIterator[httpx.AsyncClient]:
    """Use an injected client (tests, UI), or own a fresh one for the duration of a case."""
    if client is not None:
        yield client
        return
    async with httpx.AsyncClient() as owned:
        yield owned
