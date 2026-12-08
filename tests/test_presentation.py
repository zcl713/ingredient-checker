"""Seam: what the browser is shown for a product: a readable 'Product resolved' line and a one-line takeaway per ingredient."""
from ingredient_checker.models import Flag, IngredientFinding, IngredientList
from ingredient_checker.presentation import resolved_label, row_takeaway


def test_resolved_label_reads_like_a_sentence_for_every_route():
    off = IngredientList("Open Food Facts barcode 830028009033 (Peppermint Sugar Free Mints)", ["xylitol"], product_name="Peppermint Sugar Free Mints")
    assert resolved_label(off) == "Peppermint Sugar Free Mints · barcode 830028009033 · Open Food Facts"
    by_name = IngredientList("Open Food Facts, matched by name 'nutella' to Nutella (barcode 3017620422003)", ["sugar"], product_name="Nutella")
    assert resolved_label(by_name) == "Nutella · matched by name 'nutella' · barcode 3017620422003 · Open Food Facts"
    assert resolved_label(IngredientList("pasted list", ["a"])) == "Pasted ingredient list"
    assert resolved_label(IngredientList("recipe, split by the model", ["a"])) == "Recipe"
    assert resolved_label(IngredientList("photo: label text read by the vision model", ["a"])) == "Photo of the label"
    photo = IngredientList("photo: barcode read, Open Food Facts barcode 5449000000996 (Coca-Cola Original)", ["a"], product_name="Coca-Cola Original")
    assert resolved_label(photo) == "Coca-Cola Original · barcode 5449000000996 · Open Food Facts · read from a photo"


def test_row_takeaway_prefers_the_model_sentence_then_eu_facts_then_says_nothing_found():
    lit = IngredientFinding("xylitol", flags=[Flag("benefit", 2, "u", "A long extracted sentence.")], takeaway="May help prevent dental caries in children and adolescents.", tier=2)
    assert row_takeaway(lit) == "May help prevent dental caries in children and adolescents."
    banned = IngredientFinding("E171", flags=[Flag("eu_banned", 1, "Reg")], tier=1)
    assert row_takeaway(banned) == "No longer authorised as a food additive in the EU."
    eu_claim = IngredientFinding("vitamin d", flags=[Flag("benefit", 1, "u", "Vitamin D contributes to the normal function of the immune system (EU-authorised claim; applies only to foods that meet its conditions of use)")], tier=1)
    assert row_takeaway(eu_claim) == "Vitamin D contributes to the normal function of the immune system."
    listed = IngredientFinding("citric acid", summary="On the EU Union list of authorised additives (Reg. 1333/2008), approved in 34 food categories.", tier=1)
    assert row_takeaway(listed) == "On the EU list of authorised additives."
    assert row_takeaway(IngredientFinding("salt", summary="No strong evidence found.")) == "No strong evidence found."
    assert row_takeaway(IngredientFinding("milk", flags=[Flag("profile_conflict", 0, "s", "not vegan")])) == ""
