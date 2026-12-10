from pathlib import Path

from core.dataset import Case
from core.schema import CaseResult, RunSettings, Totals, ZoneResult
from core.scoring import score_case, summarize, to_csv, to_markdown


def result(flags: dict[str, bool | None], cost=0.01) -> CaseResult:
    return CaseResult(
        run_id="r",
        case_id="c",
        engine="decision",
        provider="p",
        route=None,
        model="m",
        mode="whole",
        settings=RunSettings(),
        zones=[
            ZoneResult(zone_id=z, foreign_item=f, score_type="probability", score=0.9 if f else 0.1)
            for z, f in flags.items()
        ],
        totals=Totals(latency_ms=1000, input_tokens=10, output_tokens=1, cost_usd=cost),
    )


def case(cid: str, alert: bool, primary: str | None = "Z01") -> Case:
    return Case(cid, Path("b"), Path("c"), [], alert, primary)


def test_case_outcomes():
    assert score_case(case("1", True), result({"Z01": True, "Z02": False})).outcome == "TP"
    assert score_case(case("2", True), result({"Z01": False})).outcome == "FN"
    assert score_case(case("3", False), result({"Z01": True})).outcome == "FP"
    assert score_case(case("4", False), result({"Z01": False})).outcome == "TN"
    assert score_case(case("5", False), result({"Z01": None})).outcome == "TN"  # errors are not alerts


def test_zone_level():
    s = score_case(case("1", True, "Z02"), result({"Z01": True, "Z02": True, "Z03": True}))
    assert s.primary_flagged is True and s.other_zones_flagged == 2
    s = score_case(case("2", True, "Z02"), result({"Z01": True, "Z02": False}))
    assert s.primary_flagged is False and s.other_zones_flagged == 1


def test_summary_and_reports():
    scores = [
        score_case(case("1", True), result({"Z01": True})),
        score_case(case("2", True), result({"Z01": False})),
        score_case(case("3", False), result({"Z01": True})),
        score_case(case("4", False), result({"Z01": False}, cost=None)),
    ]
    s = summarize(scores, estimated=False)
    assert (s.tp, s.fn, s.fp, s.tn, s.alert_cases, s.no_alert_cases) == (1, 1, 1, 1, 2, 2)
    assert s.primary_zone_hits == 1 and s.mean_latency_ms == 1000
    assert s.cost_usd is None  # one case had no price
    md = to_markdown(s, scores, {"run_id": "r"})
    assert "1 of 2" in md
    assert to_csv(scores).splitlines()[0].startswith("case_id,")
