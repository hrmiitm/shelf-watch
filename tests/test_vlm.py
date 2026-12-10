import json

import httpx
import pytest
import respx

from core.factory import Choice, build_engine, make_settings
from vlm_engine.engine import VlmAnswer, extract_json, parse_answers

URL = "https://foundry.example.com/openrouter/v1/chat/completions"
QWEN = "qwen/qwen3-vl-235b-a22b-instruct"


def chat(content: str, prompt_tokens=500, completion_tokens=40):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}',
        '```json\n{"a": 1}\n```',
        'Here you go:\n{"a": 1}\nThanks!',
        '<think>hmm {"no": 0}</think>{"a": 1}',
    ],
)
def test_extract_json_variants(text):
    assert extract_json(text) == {"a": 1}


def test_extract_json_fails_cleanly():
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_parse_answers_whole_requires_every_zone(zones):
    obj = {"zones": [{"zone_id": "Z01", "foreign_item": True, "confidence": 0.9, "box": [1, 2, 3, 4], "reason": "x"}]}
    with pytest.raises(ValueError, match="missing zone_id entries: Z02"):
        parse_answers(obj, zones)
    obj["zones"].append({"zone_id": "Z02", "foreign_item": False, "confidence": 0.1})
    assert set(parse_answers(obj, zones)) == {"Z01", "Z02"}


def test_parse_answers_pairs_single_object_zone_id_optional(zones):
    out = parse_answers({"foreign_item": False, "confidence": 0.2}, zones[:1])
    assert out["Z01"].foreign_item is False


def test_parse_answers_rejects_bad_types(zones):
    with pytest.raises(ValueError, match="invalid zone entry"):
        parse_answers({"foreign_item": "maybe", "confidence": 0.2}, zones[:1])


def test_confidence_percent_and_clamp():
    assert VlmAnswer(foreign_item=True, confidence=85).foreign_probability == 0.85
    assert VlmAnswer(foreign_item=True, foreign_probability=-1).foreign_probability == 0.0


def whole_reply(box):
    return json.dumps(
        {
            "zones": [
                {
                    "zone_id": "Z01",
                    "foreign_item": True,
                    "foreign_probability": 0.8,
                    "box": box,
                    "reason": "odd bottle",
                },
                {"zone_id": "Z02", "foreign_item": False, "foreign_probability": 0.1, "box": None, "reason": "same"},
            ]
        }
    )


@respx.mock
async def test_vlm_whole_box_converted_to_full_pixels(cfg, secrets, images, zones):
    route = respx.post(URL).mock(return_value=chat(whole_reply([100, 200, 300, 400])))
    s = make_settings(cfg)
    engine = build_engine(cfg, secrets, Choice("vlm", QWEN), s)
    r = await engine.analyze(*images, zones, s)
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == QWEN and body["response_format"] == {"type": "json_object"}
    text = json.dumps(body)
    assert "Secret Brand" not in text and "Local Juice" not in text
    assert "xmin, ymin" in text  # qwen box convention requested
    z1, z2 = r.zones
    # xyxy_1000 on an 800x600 image
    assert z1.box_xyxy_px == (80, 120, 240, 240)
    assert (z1.foreign_item, z1.score, z1.score_type) == (True, 0.8, "self_reported")
    assert z2.box_xyxy_px is None and z2.foreign_item is False
    assert r.settings.box_format == "xyxy_1000"
    assert r.totals.input_tokens == 500


@respx.mock
async def test_vlm_gemini_box_format(cfg, secrets, images, zones):
    respx.post(URL).mock(return_value=chat(whole_reply([100, 200, 300, 400])))
    s = make_settings(cfg)
    engine = build_engine(cfg, secrets, Choice("vlm", "google/gemini-3.8-flash"), s)
    r = await engine.analyze(*images, zones, s)
    assert r.zones[0].box_xyxy_px == (160, 60, 320, 180)  # [ymin,xmin,ymax,xmax]


@respx.mock
async def test_vlm_repair_retry_succeeds(cfg, secrets, images, zones):
    route = respx.post(URL).mock(side_effect=[chat("Sorry, I think zone Z01 looks odd."), chat(whole_reply(None))])
    s = make_settings(cfg)
    engine = build_engine(cfg, secrets, Choice("vlm", QWEN), s)
    r = await engine.analyze(*images, zones, s)
    assert route.call_count == 2
    second = json.loads(route.calls[1].request.content)["messages"]
    assert second[-2]["role"] == "assistant" and "could not be used" in second[-1]["content"]
    assert r.zones[0].foreign_item is True and r.zones[0].error is None
    assert r.totals.input_tokens == 1000
    assert any("repair" in w for w in r.warnings)
    assert len(json.loads(r.artifacts["response_whole.json"])) == 2


@respx.mock
async def test_vlm_repair_fails_records_error_without_crash(cfg, secrets, images, zones):
    respx.post(URL).mock(side_effect=[chat("nope"), chat("still nope")])
    s = make_settings(cfg)
    engine = build_engine(cfg, secrets, Choice("vlm", QWEN), s)
    r = await engine.analyze(*images, zones, s)
    assert all(z.foreign_item is None and "after repair" in z.error for z in r.zones)
    assert r.zones[0].raw_response == "still nope"


@respx.mock
async def test_vlm_pairs_box_maps_through_crop(cfg, secrets, images, zones):
    reply = {"zone_id": "Z02", "foreign_item": True, "confidence": 0.7, "box": [0, 0, 1000, 1000], "reason": "x"}
    respx.post(URL).mock(return_value=chat(json.dumps(reply)))
    s = make_settings(cfg, mode="pairs", margin=0)
    engine = build_engine(cfg, secrets, Choice("vlm", QWEN), s)
    r = await engine.analyze(*images, zones, s)
    assert respx.calls.call_count == 2
    assert r.zones[1].box_xyxy_px == (400, 300, 800, 600)  # Z02 crop region
    assert r.zones[0].box_xyxy_px == (0, 0, 400, 300)


def test_usage_counts_hidden_reasoning_tokens():
    from vlm_engine.engine import message_text

    body = {
        "choices": [{"message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 1, "total_tokens": 43},
    }
    assert message_text(body)[1].output_tokens == 36
    body["usage"] = {"prompt_tokens": 7, "completion_tokens": 5}
    assert message_text(body)[1].output_tokens == 5


def test_truncated_reply_is_marked():
    from vlm_engine.engine import message_text

    body = {"choices": [{"message": {"content": '{"zones": ['}, "finish_reason": "length"}]}
    assert "raise vlm_max_tokens" in message_text(body)[0]
