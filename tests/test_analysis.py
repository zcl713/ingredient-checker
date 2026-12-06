"""Seam: analysis. A clean ingredient list and a Profile go in; flagged Findings come out."""
import pytest

from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import IngredientList, Profile


@pytest.fixture(scope="module")
def matcher():
    return load_matcher()


def flags_by_label(findings, kind=None):
    return {f.label_name: [x.kind for x in f.flags if kind in (None, x.kind)] for f in findings}


def test_nut_allergy_flags_hazelnuts_only(matcher):
    ilist = IngredientList("test", ["sugar", "hazelnuts", "cocoa"])
    out = flag_ingredients(ilist, Profile(allergens=["nuts"]), matcher)
    assert flags_by_label(out, "profile_conflict") == {"sugar": [], "hazelnuts": ["profile_conflict"], "cocoa": []}


def test_coconut_is_not_an_eu_tree_nut(matcher):
    ilist = IngredientList("test", ["noix de coco", "coconut milk"])
    out = flag_ingredients(ilist, Profile(allergens=["nuts"]), matcher)
    assert flags_by_label(out, "profile_conflict")["noix de coco"] == []


def test_vegan_flags_animal_ingredients_including_hidden_names(matcher):
    ilist = IngredientList("test", ["sugar", "skimmed milk powder", "E120", "whey"])
    out = flags_by_label(flag_ingredients(ilist, Profile(vegan=True), matcher), "profile_conflict")
    assert out == {"sugar": [], "skimmed milk powder": ["profile_conflict"], "E120": ["profile_conflict"], "whey": ["profile_conflict"]}


def test_database_declared_allergen_is_flagged_even_when_the_list_is_incomplete(matcher):
    # Open Food Facts listed only "sugar, palm oil" for this product, but declares nuts.
    ilist = IngredientList("test", ["sugar", "palm oil"], allergens_declared=["nuts"])
    out = flag_ingredients(ilist, Profile(allergens=["nuts"]), matcher)
    assert any(f.flags and f.flags[0].kind == "profile_conflict" for f in out)


def test_seed_oil_free_profile_flags_sunflower_oil(matcher):
    ilist = IngredientList("test", ["sunflower oil", "olive oil"])
    out = flags_by_label(flag_ingredients(ilist, Profile(seed_oil_free=True), matcher), "profile_conflict")
    assert out == {"sunflower oil": ["profile_conflict"], "olive oil": []}


def test_a_banned_additive_is_flagged_with_its_regulation(matcher):
    out = flag_ingredients(IngredientList("test", ["E171"]), Profile(), matcher)
    flag = out[0].flags[0]
    assert (flag.kind, flag.tier) == ("eu_banned", 1)
    assert "2022/63" in flag.source


def test_an_unproblematic_additive_gets_no_local_flags(matcher):
    out = flag_ingredients(IngredientList("test", ["aspartame"]), Profile(), matcher)
    assert out[0].flags == [] and out[0].name == "Aspartame"


def test_plural_animal_ingredients_are_caught():
    from ingredient_checker.allergens import ANIMAL, contains

    assert contains("Mélange de miels biologiques", ANIMAL) == "miel"
    assert contains("free-range eggs", ANIMAL) == "egg"
    assert contains("milkshake", ANIMAL) is None  # still whole words only
