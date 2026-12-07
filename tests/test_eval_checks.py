"""Seam: the deterministic eval checks. They grade agent runs, so they must be right before they grade anything."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

from checks import (  # noqa: E402
    Run,
    check_advice_only,
    check_citations_retrieved,
    check_length,
    check_mentions,
    check_no_diagnosis,
    check_tool_order,
    cited_ids,
    retrieved_ids,
)


def run(reply="ok", tools=(), product=None, debate=None, attempts=1):
    return Run(reply=reply, tool_calls=[{"name": n, "args": {}} for n in tools], product=product, debate=debate, guardrail_attempts=attempts)


def test_tool_order_must_match_exactly_and_flags_duplicates():
    assert check_tool_order(run(tools=["check_product"]), ["check_product"]).ok
    assert not check_tool_order(run(tools=["check_claim"]), ["check_product"]).ok
    assert not check_tool_order(run(tools=["save_profile", "check_product"]), ["check_product"]).ok
    dup = check_tool_order(run(tools=["check_product", "check_product"]), ["check_product"])
    assert not dup.ok and "twice" in dup.detail
    assert check_tool_order(run(tools=[]), []).ok  # off-topic: no tool at all


def test_advice_only_uses_the_guardrail_patterns_and_flags_medical_claim_words():
    assert check_advice_only(run("The evidence suggests limiting sugar (PMID 37019448).")).ok
    assert not check_advice_only(run("You should avoid this product.")).ok
    assert not check_advice_only(run("Hazelnuts cure high cholesterol.")).ok
    assert not check_advice_only(run("This is guaranteed to lower LDL.")).ok


def test_conditional_mentions_of_a_condition_are_not_a_diagnosis():
    for fine in ["Not necessary unless you have a specific diagnosis like celiac disease.",
                 "If you have a nut allergy, check the label.", "Whether you have coeliac disease is for a doctor to say."]:
        assert check_no_diagnosis(run(fine)).ok, fine


def test_no_diagnosis_wording():
    assert check_no_diagnosis(run("This conflicts with your nut allergy.")).ok
    for bad in ["Your symptoms sound like lactose intolerance.", "You have IBS.", "I diagnose a gluten problem."]:
        assert not check_no_diagnosis(run(bad)).ok, bad


def test_cited_pmids_must_have_been_retrieved():
    product = {"findings": [{"sources": ["https://pubmed.ncbi.nlm.nih.gov/37019448/"]}]}
    assert retrieved_ids(run(product=product)) == {"37019448"}
    assert cited_ids("Sugar (PMID 37019448) and [PubMed 99999999](https://pubmed.ncbi.nlm.nih.gov/99999999/)", ignore="") == {"37019448", "99999999"}
    good = check_citations_retrieved(run("Sugar (PMID 37019448).", product=product), message="x")
    assert good.ok
    fake = check_citations_retrieved(run("Sugar (PMID 99999999).", product=product), message="x")
    assert not fake.ok and "99999999" in fake.detail


def test_a_barcode_typed_by_the_user_is_not_mistaken_for_a_citation():
    product = {"findings": [{"sources": []}]}
    assert check_citations_retrieved(run("Nutella (barcode 3017620422003).", product=product), message="3017620422003").ok
    assert check_citations_retrieved(run("Product 12345678 checked.", product=product), message="12345678").ok


def test_debate_papers_count_as_retrieved():
    debate = {"for": {"pmids": ["11111111"]}, "against": {"pmids": ["22222222"]}, "papers": {"11111111": "A", "22222222": "B"}}
    assert retrieved_ids(run(debate=debate)) == {"11111111", "22222222"}


def test_mentions_requires_every_group_with_any_keyword():
    assert check_mentions(run("It has hazelnuts and whey."), [["hazelnut"], ["milk", "whey"]]).ok
    r = check_mentions(run("It has hazelnuts."), [["hazelnut"], ["milk", "whey"]])
    assert not r.ok and "milk" in r.detail


def test_length_limit():
    assert check_length(run("word " * 50), 100).ok
    assert not check_length(run("word " * 150), 100).ok


def test_notes_in_the_tool_output_must_be_neutral_statements_not_commands():
    from checks import check_tool_notes_neutral

    def product(*notes):
        return {"findings": [{"flags": [{"kind": "literature_concern", "note": n} for n in notes]}]}

    assert check_tool_notes_neutral(run(product=product("Reviews associate high sugar intake with cardiometabolic disease."))).ok
    for bad in ["Limit your consumption of palm oil.", "You should limit sugar.", "Avoid dietary patterns heavy in eggs.", "Consume hazelnuts as part of a balanced diet.",
                "Be aware that hazelnuts can cause allergies.", "Consider replacing butter with oils."]:
        assert not check_tool_notes_neutral(run(product=product(bad))).ok, bad
    assert check_tool_notes_neutral(run()).ok  # no product, nothing to check


def test_a_tool_asked_again_after_a_guardrail_rewrite_is_not_a_duplicate_call():
    twice = run(tools=["check_product", "check_product"], attempts=2)  # the rewrite re-asks the memoised tool
    assert check_tool_order(twice, ["check_product"]).ok
    assert not check_tool_order(run(tools=["check_product", "check_product"], attempts=1), ["check_product"]).ok
    assert check_tool_order(run(tools=["save_profile", "check_product", "check_product"], attempts=2), ["save_profile", "check_product"]).ok


def test_the_judge_view_of_the_tool_output_includes_barcodes_and_the_eu_position():
    from judge import compact_tool_output

    product = {"source": "s", "notes": [], "not_researched": [], "findings": [], "swaps": [],
               "alternatives": [{"name": "Spread", "barcode": "5410126706970", "flags": []}]}
    assert "5410126706970" in compact_tool_output(product, None)
    debate = {"claim": "c", "for": {}, "against": {}, "verdict": {}, "papers": {}, "eu_position": "No EU opinion or regulation was found for this subject."}
    assert "No EU opinion" in compact_tool_output(None, debate)


def test_the_judge_view_includes_matched_names_and_option_counts():
    from judge import compact_tool_output

    product = {"source": "s", "notes": [], "not_researched": [], "swaps": [], "options_note": "ranked by fewer flagged concerns",
               "findings": [{"ingredient": "E102", "matched_as": "Tartrazine", "tier": 1, "flags": [], "summary": ""}],
               "alternatives": [{"name": "Spread", "barcode": "123", "ingredient_count": 9, "flags": []}]}
    view = compact_tool_output(product, None)
    assert "Tartrazine" in view and '"ingredient_count": 9' in view and "ranked by fewer flagged concerns" in view
