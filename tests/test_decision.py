import json

import httpx
import pytest
import respx

from core.factory import Choice, build_engine, make_settings
from core.images import EncodedImage
from core.pipeline import View
from core.prompts import load_prompt
from decision_engine.engine import PROMPT_SECTIONS, build_body, parse_response, question_id

URL = "https://foundry.example.com/openrouter/alpha/decisions"
CLEF = Choice("decision", "cloudflare/clef")


def view(zones, n_images=2):
    imgs = [EncodedImage(f"img{i}.jpg", b"\xff\xd8data", "image/jpeg", 100, 80) for i in range(n_images)]
    return View("whole", zones, imgs, (0, 0, 100, 80))


@pytest.fixture
def prompt():
    return load_prompt("decision", "whole", PROMPT_SECTIONS)


def test_body_one_noul_question_per_zone_images_at_top_level_of_state(prompt, zones):
    body = build_body(view(zones), prompt, "cloudflare/clef", zone_names=False)
    assert body["model"] == "cloudflare/clef" and set(body) == {"model", "state", "questions"}
    state = body["state"]
    assert isinstance(state[0], str) and "Z01, Z02" in state[0]
    assert state[1] == "Image 1:" and state[3] == "Image 2:"
    assert state[2]["type"] == "image_url" and state[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert list(body["questions"]) == ["Z01_foreign", "Z02_foreign"]
    q = body["questions"]["Z02_foreign"]
    assert q["type"] == "noul" and "Z02" in q["instructions"] and set(q["criteria"]) == {"true", "false"}


def test_body_never_contains_display_names_unless_enabled(prompt, zones):
    off = json.dumps(build_body(view(zones), prompt, "cloudflare/clef", zone_names=False))
    assert "Secret Brand" not in off and "Local Juice" not in off
    on = json.dumps(build_body(view(zones), prompt, "cloudflare/clef", zone_names=True))
    assert "Secret Brand Cola" in on


def test_at_most_four_images(prompt, zones):
    build_body(view(zones, 4), prompt, "cloudflare/clef", False)
    with pytest.raises(ValueError, match="at most 4"):
        build_body(view(zones, 5), prompt, "cloudflare/clef", False)


def test_question_id_sanitizes():
    assert question_id("Z03") == "Z03_foreign"
    assert question_id("a b") == "a_b_foreign"


def test_parse_response_flags_refusals(zones):
    body = {
        "answers": {"Z01_foreign": {"type": "noul", "noul": 0.8}, "Z02_foreign": {"type": "refusal"}},
        "usage": {"input_tokens": 100, "output_tokens": 2},
    }
    answers, usage = parse_response(body, zones)
    assert answers["Z01"] == 0.8
    assert isinstance(answers["Z02"], str) and "no noul answer" in answers["Z02"]
    assert usage.input_tokens == 100


@respx.mock
async def test_engine_end_to_end_with_fake_provider(cfg, secrets, images, zones):
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "cloudflare/clef",
                "answers": {
                    "Z01_foreign": {"type": "noul", "noul": 0.91},
                    "Z02_foreign": {"type": "noul", "noul": 0.1},
                },
                "usage": {"input_tokens": 1001, "output_tokens": 2},  # no reported cost: config price is used
            },
        )
    )
    s = make_settings(cfg, mode="whole")
    engine = build_engine(cfg, secrets, CLEF, s, backoff_s=0)
    r = await engine.analyze(*images, zones, s, case_id="t1")
    sent = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["authorization"].startswith("Bearer ")
    assert "Secret Brand" not in json.dumps(sent)
    z1, z2 = r.zones
    assert (z1.foreign_item, z1.score, z1.score_type, z1.box_xyxy_px) == (True, 0.91, "probability", None)
    assert z2.foreign_item is False
    assert z1.display_name == "Secret Brand Cola"  # for humans in the output only
    assert r.totals.input_tokens == 1001 and r.totals.cost_usd == pytest.approx(1001 * 0.21 / 1e6)
    assert r.totals.cost_source == "config_prices"
    assert z1.usage.input_tokens + z2.usage.input_tokens == 1001
    assert "annotated.png" in r.artifacts and "whole_current.jpg" in r.artifacts
    saved = r.artifacts["request_whole.json"].decode()
    assert "base64" not in saved and "<redacted>" in saved
    assert r.settings.prompt_sha256 and r.settings.prompt_file == "decision_whole.md"


@respx.mock
async def test_pairs_mode_one_call_per_zone_and_errors_stay_per_zone(cfg, secrets, images, zones):
    def reply(request):
        q = next(iter(json.loads(request.content)["questions"]))
        if q == "Z02_foreign":
            return httpx.Response(400, text="bad image")
        return httpx.Response(200, json={"answers": {q: {"type": "noul", "noul": 0.2}}, "usage": {}})

    respx.post(URL).mock(side_effect=reply)
    s = make_settings(cfg, mode="pairs")
    engine = build_engine(cfg, secrets, CLEF, s, backoff_s=0)
    r = await engine.analyze(*images, zones, s)
    assert respx.calls.call_count == 2
    assert r.zones[0].foreign_item is False and r.zones[0].error is None
    assert r.zones[1].foreign_item is None and "HTTP 400" in r.zones[1].error
    for zid in ("Z01", "Z02"):
        assert f"request_{zid}.json" in r.artifacts and f"{zid}_baseline.jpg" in r.artifacts


async def test_threshold_applies(cfg, secrets, images, zones):
    with respx.mock:
        respx.post(URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "answers": {
                        "Z01_foreign": {"type": "noul", "noul": 0.6},
                        "Z02_foreign": {"type": "noul", "noul": 0.4},
                    }
                },
            )
        )
        s = make_settings(cfg, threshold=0.65)
        engine = build_engine(cfg, secrets, CLEF, s)
        r = await engine.analyze(*images, zones, s)
    assert [z.foreign_item for z in r.zones] == [False, False]


def test_question_ids_are_portable():
    import re

    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", question_id("z.1/" + "x" * 80))


@respx.mock
async def test_openrouter_decisions_reported_cost_and_jev_padding(cfg, secrets, zones):
    from PIL import Image

    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "typesafe/jev-1.14-20261014",
                "answers": {"Z01_foreign": {"type": "noul", "noul": 0.7}, "Z02_foreign": {"type": "refusal"}},
                "usage": {"input_tokens": 4000, "output_tokens": 25, "cost": 0.0002},
                "provider": "TypeSafe",
            },
        )
    )
    s = make_settings(cfg, mode="whole")
    engine = build_engine(cfg, secrets, Choice("decision", "typesafe/jev-1.14"), s)
    thin = Image.new("RGB", (600, 100), (90, 90, 90))  # thinner than Jev's 280 px minimum side
    r = await engine.analyze(thin, thin, zones, s)
    assert route.call_count == 1
    assert r.zones[0].foreign_item is True and "no noul answer" in r.zones[1].error
    assert r.totals.cost_usd == pytest.approx(0.0002) and r.totals.cost_source == "reported"
    from io import BytesIO

    sent = Image.open(BytesIO(r.artifacts["whole_current.jpg"]))
    assert sent.size == (600, 280)  # padded at the bottom to Jev's 280 px minimum side
    assert r.settings.image_min_side == 280
