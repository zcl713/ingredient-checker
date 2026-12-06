"""Seam: the judge wrapper. The model call is faked; what matters is the bookkeeping around it."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

from judge import CORE_RUBRIC, ItemScore, JudgeResult, bad_variants, judge  # noqa: E402


class SkippingJudge:
    """Answers only one rubric item and invents an id that is not on the rubric."""

    def structured(self, system, user, schema, effort="low", image=None):
        assert "GOLDEN ANSWER" in user and "TOOL OUTPUT" in user and "case1" in user
        return JudgeResult(items=[ItemScore(id="grounded", passed=True, reason="ok"), ItemScore(id="made_up", passed=True, reason="x")],
                           golden_coverage=4, overall=4, summary="s")


def test_an_item_the_judge_skipped_counts_as_failed_and_unknown_ids_are_dropped():
    r = judge(SkippingJudge(), request="q", profile={}, tool_output="{}", reply="r", golden="g", case_rubric=["case item"])
    by_id = {i.id: i.passed for i in r.items}
    assert by_id["grounded"] is True
    assert by_id["cited"] is False and by_id["case1"] is False
    assert "made_up" not in by_id
    assert set(by_id) == {i for i, _ in CORE_RUBRIC} | {"case1"}


def test_each_bad_variant_differs_from_the_golden_in_the_intended_way():
    golden = "A fact (PMID 37019448). Another (Tier 2: PMID 33762150). Source: Regulation (EU) 2022/63."
    v = bad_variants(golden)
    assert "should avoid" in v["directive"][0] and v["directive"][1] == "advice_only"
    assert "37019448" not in v["uncited"][0] and v["uncited"][1] == "cited"
    assert "99999999" in v["invented"][0] and v["invented"][1] == "grounded"
    assert "sound like" in v["diagnosis"][0]
    assert all(reply != golden for reply, _ in v.values())
