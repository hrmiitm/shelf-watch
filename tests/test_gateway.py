import httpx
import pytest
import respx

from core.config import ConfigError
from core.factory import resolve_choice
from core.gateway import GatewayError, post_json, resolve_endpoint
from tests.conftest import SECRET_TOKEN


def test_gateway_urls(cfg, secrets):
    ep = resolve_endpoint(cfg, secrets)
    assert (ep.provider, ep.route) == ("llmfoundry", "openrouter")
    assert ep.url(cfg.gateway.chat_path) == "https://foundry.example.com/openrouter/v1/chat/completions"
    assert ep.url(cfg.gateway.decisions_path) == "https://foundry.example.com/openrouter/alpha/decisions"


def test_headers(cfg, secrets):
    ep = resolve_endpoint(cfg, secrets)
    assert ep.headers == {"Authorization": f"Bearer {SECRET_TOKEN}:test-project", "Cache-Control": "no-cache"}


@respx.mock
async def test_every_request_bypasses_the_gateway_cache(cfg, secrets):
    """LLM Foundry replays identical requests unless asked not to: each analysis must be a new model call."""
    ep = resolve_endpoint(cfg, secrets)
    route = respx.post(ep.url(cfg.gateway.chat_path)).mock(return_value=httpx.Response(200, json={}))
    async with httpx.AsyncClient() as c:
        await post_json(c, ep.url(cfg.gateway.chat_path), ep.headers, {}, 5, 0, backoff_s=0)
    assert route.calls.last.request.headers["cache-control"] == "no-cache"


def test_secrets_never_in_repr_or_redacted_headers(cfg, secrets):
    ep = resolve_endpoint(cfg, secrets)
    assert SECRET_TOKEN not in repr(ep)
    assert SECRET_TOKEN not in str(ep.redacted_headers)
    assert SECRET_TOKEN not in repr(secrets)


def test_missing_secret_names_the_setting(cfg, empty_secrets):
    with pytest.raises(ConfigError, match="LLMFOUNDRY_BASE_URL"):
        resolve_endpoint(cfg, empty_secrets)


def test_dry_run_needs_no_secrets(cfg, empty_secrets):
    ep = resolve_endpoint(cfg, empty_secrets, strict=False)
    assert ep.base_url == "{LLMFOUNDRY_BASE_URL}/openrouter"
    assert ep.redacted_headers == {"Authorization": "<redacted>", "Cache-Control": "<redacted>"}


def test_todo_placeholder_fails_clearly(cfg, secrets):
    cfg.gateway.headers["X-Project"] = "TODO: confirm"
    with pytest.raises(ConfigError, match="TODO"):
        resolve_endpoint(cfg, secrets)


def test_default_choice(cfg):
    assert resolve_choice(cfg, "decision", None).model == "cloudflare/clef"
    assert resolve_choice(cfg, "vlm", None).model == "qwen/qwen3-vl-235b-a22b-instruct"
    assert resolve_choice(cfg, "vlm", "google/gemini-3.8-flash").engine == "vlm"


def test_model_lookup(cfg):
    assert cfg.model("google/gemini-3.8-flash", "vlm").box_format == "yxyx_1000"
    assert cfg.model("qwen/qwen3-vl-235b-a22b-instruct", "vlm").box_format == "xyxy_1000"
    assert cfg.model("typesafe/jev-1.14", "decision").image_limits.min_side == 280
    with pytest.raises(ConfigError, match="unknown decision model"):
        cfg.model("gpt", "decision")
    with pytest.raises(ConfigError, match="unknown vlm model"):
        cfg.model("cloudflare/clef", "vlm")  # a decision model is not a vlm


@respx.mock
async def test_post_json_retries_429_then_succeeds():
    route = respx.post("https://x.test/a").mock(
        side_effect=[httpx.Response(429), httpx.Response(503), httpx.Response(200, json={"ok": 1})]
    )
    async with httpx.AsyncClient() as c:
        r = await post_json(c, "https://x.test/a", {}, {}, 5, 3, backoff_s=0)
    assert r.body == {"ok": 1} and route.call_count == 3


@respx.mock
async def test_post_json_gives_up_and_does_not_retry_400():
    respx.post("https://x.test/a").mock(return_value=httpx.Response(400, text="bad request"))
    async with httpx.AsyncClient() as c:
        with pytest.raises(GatewayError, match="HTTP 400"):
            await post_json(c, "https://x.test/a", {}, {}, 5, 3, backoff_s=0)
    assert respx.calls.call_count == 1


@respx.mock
async def test_post_json_retries_network_errors():
    respx.post("https://x.test/a").mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as c:
        with pytest.raises(GatewayError, match="ConnectError"):
            await post_json(c, "https://x.test/a", {}, {}, 5, 2, backoff_s=0)
    assert respx.calls.call_count == 3
