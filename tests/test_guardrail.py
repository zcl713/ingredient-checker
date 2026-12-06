"""Seam: guardrail Check 1. The deterministic advice-only check on a final reply."""
import pytest

from ingredient_checker.guardrail import check_directives


@pytest.mark.parametrize(
    "reply",
    [
        "You should not buy this product.",
        "You must avoid titanium dioxide.",
        "Definitely skip this one.",
        "Do not eat this if you are pregnant.",
        "This is definitely safe for you.",
        "Don't buy it.",
        "You need to stop eating seed oils.",
    ],
)
def test_directive_advice_is_blocked_with_feedback(reply):
    result = check_directives(reply)
    assert not result.ok
    assert result.feedback  # the agent is told what to fix, not just refused


@pytest.mark.parametrize(
    "reply",
    [
        "The evidence suggests limiting this additive.",
        "This conflicts with your nut allergy.",
        "EU rules require manufacturers to list allergens on the label.",
        "Some reviews link high intake to concerns; the evidence is mixed.",
        "You may want to compare this with the alternatives below.",
    ],
)
def test_advice_only_language_passes(reply):
    assert check_directives(reply).ok


# --- the rest of the guardrail: citation rule, model check, and the regenerate loop ---
from ingredient_checker.guardrail import CANNED_REPLY, check_citations, check_reply, run_guarded
from ingredient_checker.llm import AdviceVerdict
from ingredient_checker.models import Flag, IngredientFinding


def test_every_evidence_flag_needs_a_source():
    uncited = IngredientFinding("x", flags=[Flag("literature_concern", 2, "")])
    cited = IngredientFinding("y", flags=[Flag("literature_concern", 2, "https://pubmed.ncbi.nlm.nih.gov/1/")])
    assert not check_citations([uncited]).ok
    assert check_citations([cited]).ok
    # profile facts are not health claims, so they need no citation
    assert check_citations([IngredientFinding("z", flags=[Flag("profile_conflict", 0, "")])]).ok


class FakeJudge:
    def __init__(self, violates):
        self.violates = violates

    def structured(self, system, user, schema, effort="low", image=None):
        return AdviceVerdict(violates=self.violates, reason="tells the user what to do")


def test_model_check_runs_only_when_check_1_passes():
    class Boom:
        def structured(self, *a, **k):
            raise AssertionError("check 2 must not run when check 1 already failed")

    assert not check_reply("You must avoid this.", [], Boom()).ok
    assert not check_reply("I'd steer clear of this one.", [], FakeJudge(True)).ok
    assert check_reply("The evidence suggests limiting this.", [], FakeJudge(False)).ok


def test_a_failing_reply_is_regenerated_with_feedback_then_replaced_by_a_safe_reply():
    seen = []

    def generate(feedback):
        seen.append(feedback)
        return "You must avoid this." if len(seen) < 3 else "The evidence suggests limiting this."

    reply, attempts, passed = run_guarded(generate, lambda r: check_reply(r, [], FakeJudge(False)), max_regens=2)
    assert passed and attempts == 3 and seen[0] is None and seen[1]  # the retry carried feedback

    reply, attempts, passed = run_guarded(lambda fb: "You must avoid this.", lambda r: check_reply(r, [], FakeJudge(False)), max_regens=2)
    assert (reply, passed) == (CANNED_REPLY, False) and attempts == 3


def test_a_mistyped_pubmed_link_is_repaired_by_its_pmid():
    from ingredient_checker.guardrail import canonical_links

    bad = "see [PubMed 37019448](https://npm.ncbi.nlm.nih.gov/37019448/) and http://pubmed.ncbi.nlm.nih.gov/20693348"
    good = canonical_links(bad)
    assert "https://pubmed.ncbi.nlm.nih.gov/37019448/" in good
    assert "https://pubmed.ncbi.nlm.nih.gov/20693348/" in good
    assert "npm." not in good


def test_other_links_are_left_alone():
    from ingredient_checker.guardrail import canonical_links

    text = "[EFSA](https://doi.org/10.2903/j.efsa.2021.6585) and https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8101360/"
    assert canonical_links(text) == text


def test_a_factual_yes_or_no_answer_is_not_blocked_by_the_deterministic_check():
    from ingredient_checker.guardrail import check_directives

    for reply in ["No. Systematic reviews found no consistent harm from seed oils (PMID 12345678, tier 2).",
                  "Yes, EFSA found a concern for E171 (tier 1).",
                  "The short answer is no: the meta-analyses did not find a link (PMID 12345678)."]:
        assert check_directives(reply).ok, reply


def test_the_judge_sees_the_users_question_so_it_can_tell_facts_from_advice():
    seen = {}

    class Spy:
        def structured(self, system, user, schema, effort="low", image=None):
            seen["system"], seen["user"] = system, user
            return AdviceVerdict(violates=False, reason="")

    check_reply("No, the reviews found no link.", [], Spy(), question="Do seed oils present any health risks?")
    assert "Do seed oils present any health risks?" in seen["user"]
    assert "No, the reviews found no link." in seen["user"]
    # the prompt must separate a factual yes/no from a yes/no to what the user should do
    assert "factual" in seen["system"].lower() and "should i" in seen["system"].lower()


def test_the_judge_prompt_allows_evidence_wording_and_returned_swaps():
    from ingredient_checker.guardrail import _JUDGE_SYSTEM

    assert "evidence suggests limiting" in _JUDGE_SYSTEM and "swaps" in _JUDGE_SYSTEM
