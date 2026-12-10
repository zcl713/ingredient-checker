"""Seam: debate. A Claim in, both cases and a judged Verdict out. Debaters never cite what they did not retrieve."""
from ingredient_checker.debate import run_debate
from ingredient_checker.evidence import Paper
from ingredient_checker.llm import Queries, Verdict


class Reviews:
    def search(self, term, n=5):
        return [Paper("111", "Review A", "abstract a"), Paper("222", "Review B", "abstract b")]


class FakeLLM:
    def __init__(self, reasoning="step by step thoughts"):
        self.reasoning = reasoning

    def structured(self, system, user, schema, effort="low", image=None):
        if schema is Queries:
            return Queries(queries=["seed oils inflammation"])
        return Verdict(summary="Mixed.", for_strength=2, against_strength=2, cherry_picking="none found", conclusion="mixed")

    def reasoned(self, system, user, effort="high"):
        return "A review (PMID 111) supports this; PMID 999 also does.", self.reasoning


def test_both_sides_are_argued_and_judged_with_only_retrieved_citations():
    result = run_debate("Are seed oils bad?", Reviews(), FakeLLM())
    assert result.verdict.conclusion == "mixed" and result.reasoning_inspected
    for case in (result.for_case, result.against_case):
        assert case.pmids == ["111"]  # PMID 999 was never retrieved, so it is dropped
        assert case.reasoning


def test_the_judge_fails_closed_when_a_debater_returns_no_reasoning():
    result = run_debate("Are seed oils bad?", Reviews(), FakeLLM(reasoning=""))
    assert not result.reasoning_inspected
    assert result.verdict.conclusion == "insufficient"
    assert "reasoning" in result.verdict.cherry_picking.lower()


def test_the_result_serialises_for_the_agent_tool():
    import json

    from ingredient_checker.debate import debate_payload

    result = run_debate("Are seed oils bad?", Reviews(), FakeLLM())
    payload = json.loads(json.dumps(debate_payload(result)))  # must survive JSON
    assert payload["claim"] == "Are seed oils bad?"
    assert payload["verdict"]["conclusion"] == "mixed" and payload["judge_read_the_reasoning"] is True
    assert payload["for"]["citations"][0] == {"pmid": "111", "title": "Review A", "url": "https://pubmed.ncbi.nlm.nih.gov/111/"}


def test_the_claim_payload_carries_the_eu_position():
    from ingredient_checker.debate import debate_payload

    result = run_debate("Are seed oils bad?", Reviews(), FakeLLM())
    assert debate_payload(result, "No EU opinion or regulation could be retrieved for this subject (that does not mean none exists).")["eu_position"].startswith("No EU opinion")


def test_the_result_remembers_the_eu_position_it_was_judged_with():
    result = run_debate("Is E171 bad?", Reviews(), FakeLLM(), context="Titanium dioxide: banned (Reg. 2022/63)")
    assert result.eu_position == "Titanium dioxide: banned (Reg. 2022/63)"
    assert run_debate("Are seed oils bad?", Reviews(), FakeLLM()).eu_position == ""


def test_the_judge_is_told_to_give_one_final_answer_and_the_debaters_to_use_bullets():
    from ingredient_checker import debate

    assert "bullet" in debate._CASE_SYSTEM.lower()
    assert "do not restate" in debate._JUDGE_SYSTEM.lower() and "at most 2" in debate._JUDGE_SYSTEM


def test_the_eu_position_is_given_to_both_debaters_as_a_source_equal_to_the_reviews():
    seen = []

    class Spy(FakeLLM):
        def reasoned(self, system, user, effort="high"):
            seen.append(user)
            return super().reasoned(system, user, effort)

    run_debate("Is E171 bad?", Reviews(), Spy(), context="Titanium dioxide: banned (Reg. 2022/63)")
    assert len(seen) == 2 and all("Titanium dioxide: banned" in u for u in seen)
    assert "EU" in __import__("ingredient_checker.debate", fromlist=["x"])._CASE_SYSTEM


def test_a_judge_summary_that_breaks_the_advice_only_rule_is_regenerated():
    calls = []

    class Judge(FakeLLM):
        def structured(self, system, user, schema, effort="low", image=None):
            if schema is Queries:
                return super().structured(system, user, schema, effort)
            calls.append(user)
            text = "People may safely use these oils." if len(calls) == 1 else "The evidence is mixed."
            return Verdict(summary=text, for_strength=2, against_strength=2, cherry_picking="none found", conclusion="mixed")

    result = run_debate("Are seed oils bad?", Reviews(), Judge())
    assert result.verdict.summary == "The evidence is mixed." and len(calls) == 2
    assert "Rewrite" in calls[1]


def test_a_summary_that_still_breaks_the_rule_after_retries_is_replaced_by_a_neutral_one():
    class Stubborn(FakeLLM):
        def structured(self, system, user, schema, effort="low", image=None):
            if schema is Queries:
                return super().structured(system, user, schema, effort)
            return Verdict(summary="You should stop eating them.", for_strength=2, against_strength=2, cherry_picking="none found", conclusion="mixed")

    result = run_debate("Are seed oils bad?", Reviews(), Stubborn())
    assert "should" not in result.verdict.summary.lower()


class Sorting(FakeLLM):
    """Both debaters write one bullet each, but the 'for' side's bullet actually opposes the claim."""

    def __init__(self, stances):
        super().__init__()
        self.stances = stances

    def reasoned(self, system, user, effort="high"):
        side = "for" if "the for side" in system else "against"
        pmid = "111" if side == "for" else "222"
        return f"- A finding from the {side} column | Limit: small | PMID {pmid}", "thoughts"

    def structured(self, system, user, schema, effort="low", image=None):
        from ingredient_checker.llm import Stance, StanceCheck
        if schema is StanceCheck:
            return StanceCheck(items=[Stance(id=i, position=p) for i, p in self.stances.items()])
        return super().structured(system, user, schema, effort)


class TwoReviews(Reviews):
    def search(self, term, n=5):
        from ingredient_checker.evidence import Paper
        return [Paper("111", "r1", "a"), Paper("222", "r2", "b")]


def test_a_finding_in_the_wrong_column_is_moved_to_the_side_it_supports():
    result = run_debate("Are seed oils bad?", TwoReviews(), Sorting({"for-0": "opposes", "against-0": "opposes"}))
    assert "against column" in result.against_case.argument and "for column" in result.against_case.argument
    assert "for column" not in result.for_case.argument
    assert result.moved == 1 and result.side_checked


def test_findings_that_are_in_the_right_column_stay_and_unclear_ones_stay_too():
    result = run_debate("Are seed oils bad?", TwoReviews(), Sorting({"for-0": "supports", "against-0": "unclear"}))
    assert "for column" in result.for_case.argument and "against column" in result.against_case.argument
    assert result.moved == 0


def test_the_pmids_follow_the_findings_when_they_move():
    result = run_debate("Are seed oils bad?", TwoReviews(), Sorting({"for-0": "opposes", "against-0": "opposes"}))
    assert result.for_case.pmids == [] and result.against_case.pmids == ["111", "222"]


def test_a_failed_side_check_leaves_the_cases_alone_and_says_so():
    class Broken(Sorting):
        def structured(self, system, user, schema, effort="low", image=None):
            from ingredient_checker.llm import StanceCheck
            if schema is StanceCheck:
                raise RuntimeError("boom")
            return super().structured(system, user, schema, effort)

    result = run_debate("Are seed oils bad?", TwoReviews(), Broken({}))
    assert not result.side_checked and result.moved == 0 and "for column" in result.for_case.argument
