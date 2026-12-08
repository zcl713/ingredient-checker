"""Seam: what the agent's tools hand back to the model. The model can only cite what is attached to each claim,
so every evidence statement carries its own citation, and gaps are listed explicitly."""
import json

from ingredient_checker.agent import debate_eu_position, product_payload
from ingredient_checker.alternatives import Alternative
from ingredient_checker.models import Flag, IngredientFinding, IngredientList
from ingredient_checker.pipeline import ProductResult

URL = "https://pubmed.ncbi.nlm.nih.gov/35943419/"
URL2 = "https://pubmed.ncbi.nlm.nih.gov/31486352/"


def result():
    flour = IngredientFinding("flour", flags=[Flag("benefit", 2, URL, "Sourdough may lower postprandial glucose."),
                                              Flag("benefit", 2, URL2, "Iron-fortified flour may improve iron status.")],
                              summary="Sourdough may lower postprandial glucose. Iron-fortified flour may improve iron status.", tier=2, sources=[URL, URL2])
    salt = IngredientFinding("salt", summary="No strong evidence found.")
    eggs = IngredientFinding("eggs", flags=[Flag("profile_conflict", 0, "Open Food Facts taxonomy", "not vegan")], tier=None)
    return ProductResult(IngredientList("recipe, split by the model", ["flour", "salt", "eggs"], notes=["a note"]), [flour, salt, eggs],
                         alternatives=[Alternative("Spread", "123", [], 9)], swaps=[{"original": "eggs", "replacement": "applesauce", "why": "binder"}],
                         unresearched=["soy"])


def test_every_evidence_flag_carries_its_own_citation_next_to_its_statement():
    payload = product_payload(result())
    flour = next(i for i in payload["ingredients"] if i["ingredient"] == "flour")
    assert [(f["statement"], f["citation"]) for f in flour["evidence"]] == [
        ("Sourdough may lower postprandial glucose.", "PMID 35943419"), ("Iron-fortified flour may improve iron status.", "PMID 31486352")]
    assert "summary" not in flour  # a summary without citations is what let the model pair a claim with the wrong PMID


def test_profile_conflicts_are_listed_apart_from_evidence():
    eggs = next(i for i in product_payload(result())["ingredients"] if i["ingredient"] == "eggs")
    assert eggs["profile_conflicts"] == ["not vegan"] and eggs["evidence"] == []


def test_ingredients_with_nothing_found_are_listed_explicitly():
    payload = product_payload(result())
    assert "salt" in payload["no_strong_evidence_found_for"]
    assert "flour" not in payload["no_strong_evidence_found_for"]
    assert payload["not_researched"] == ["soy"]


def test_the_payload_survives_json_and_keeps_options_and_swaps():
    payload = json.loads(json.dumps(product_payload(result())))
    assert payload["source_used"] == "recipe, split by the model" and payload["data_quality_notes"] == ["a note"]
    assert payload["same_category_options"][0]["name"] == "Spread" and "not shown to be healthier" in payload["options_note"] and payload["recipe_swaps"][0]["replacement"] == "applesauce"


def test_a_claim_without_an_eu_opinion_says_so_explicitly():
    assert debate_eu_position("") == "No EU opinion or regulation could be retrieved for this subject (that does not mean none exists)."
    assert debate_eu_position("Titanium dioxide: banned (https://x)") == "Titanium dioxide: banned (https://x)"


def test_the_union_list_sentence_is_not_cut_at_the_dot_in_reg():
    summary = ("On the EU Union list of authorised additives (Reg. 1333/2008), approved in 34 food categories, with maximum levels in 252 uses. "
               "Reviews associate X with Y.")
    from ingredient_checker.agent import _eu_listing

    assert _eu_listing(summary) == "On the EU Union list of authorised additives (Reg. 1333/2008), approved in 34 food categories, with maximum levels in 252 uses."
    assert _eu_listing("On the EU Union list of authorised additives (Reg. 1333/2008), approved in 6 food categories. Other text.") == \
        "On the EU Union list of authorised additives (Reg. 1333/2008), approved in 6 food categories."
    assert _eu_listing("No strong evidence found.") == ""


def test_the_browser_payload_gives_each_option_its_reasons_and_survives_json():
    import json

    from ingredient_checker.agent import State
    from ingredient_checker.app import _serialize
    from ingredient_checker.models import Profile

    state = State(profile=Profile(), deps=None)
    findings = [IngredientFinding("E171", flags=[Flag("eu_banned", 1, "src")]), IngredientFinding("sugar", flags=[Flag("literature_concern", 2, "u", "Sugar is associated with diabetes.")])]
    state.product = ProductResult(IngredientList("pasted list", ["E171", "sugar"]), findings, alternatives=[Alternative("Clean", "1", [], 5)])
    out = json.loads(json.dumps(_serialize(state)))
    alt = out["product"]["alternatives"][0]
    assert alt["unresearched"] == []
    flag = out["product"]["findings"][1]["flags"][0]
    assert flag["design"] == "" and flag["population"] == ""
    assert alt["why"] == ["No flagged concerns", "No EU-banned additive"]  # five items is not shorter than the two-item original
