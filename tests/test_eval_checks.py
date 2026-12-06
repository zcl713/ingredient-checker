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
