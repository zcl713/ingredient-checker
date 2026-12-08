"""Seam: alternatives. A Product and a Profile in, ranked healthier options out."""
from ingredient_checker.alternatives import suggest
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import IngredientList, Profile

MATCHER = load_matcher()


def product(code, name, text, allergens=()):
    return {"code": code, "product_name": name, "lang": "en", "ingredients_text": text, "allergens_tags": list(allergens), "categories_tags": ["en:spreads"]}


class FakeOFF:
    def __init__(self, items):
        self.items, self.asked = items, []

    def category(self, tag, n=20):
        self.asked.append(tag)
        return self.items


def test_conflicts_are_dropped_banned_additives_rank_last_and_the_original_is_excluded():
    items = [
        product("1", "has nuts", "sugar, hazelnuts", ["en:nuts"]),
        product("2", "has E171", "sugar, cocoa, E171"),
        product("3", "clean", "sugar, cocoa"),
        product("4", "the original", "sugar, palm oil"),
    ]
    original = IngredientList("t", ["sugar"], product_name="the original", category_tags=["en:spreads"])
    out = suggest(original, Profile(allergens=["nuts"]), FakeOFF(items), MATCHER, exclude_code="4")
    assert [a.name for a in out] == ["clean", "has E171"]


def test_no_category_means_no_alternatives_not_a_crash():
    out = suggest(IngredientList("t", ["sugar"]), Profile(), FakeOFF([]), MATCHER)
    assert out == []


def test_other_variants_of_the_same_product_are_not_offered_as_alternatives():
    items = [product("1", "Coca-Cola Original Taste", "water, sugar"), product("2", "COCA-COLA zero 500ml", "water, aspartame"),
             product("3", "Pepsi", "water, sugar"), product("4", "Nutella Biscuits", "sugar, flour")]
    original = IngredientList("t", ["water"], product_name="Coca-Cola Original", category_tags=["en:sodas"])
    out = suggest(original, Profile(), FakeOFF(items), MATCHER)
    names = [a.name for a in out]
    assert "Pepsi" in names and "Nutella Biscuits" in names
    assert not any("coca" in n.lower() for n in names)  # same brand and product line as the one being checked


def test_why_better_gives_short_reasons_taken_only_from_the_data():
    from ingredient_checker.alternatives import Alternative, why_better
    from ingredient_checker.models import Flag

    original = [Flag("eu_banned", 1, "src"), Flag("profile_conflict", 0, "src", "not vegan"), Flag("literature_concern", 2, "u", "Sugar is associated with diabetes.")]
    clean = Alternative("Clean", "1", [], 6)
    assert why_better(original, 12, clean) == ["No flagged concerns", "No EU-banned additive", "No conflict with your profile"]

    better = Alternative("Fortified", "2", [Flag("literature_concern", 2, "u", "x"), Flag("benefit", 1, "u", "Vitamin D contributes to the normal function of the immune system (EU-authorised claim; applies only to foods that meet its conditions of use)")], 9)
    reasons = why_better(original + [Flag("eu_concern", 1, "s")], 12, better)
    assert reasons[0] == "Fewer flagged concerns (1 vs 4)"
    assert any(r.startswith("EU-authorised claim: Vitamin D contributes to the normal function of the immune system") for r in reasons)
    assert len(reasons) <= 3

    assert why_better([], 5, Alternative("Same", "3", [], 5)) == ["No flagged concerns"]
    assert why_better([Flag("eu_concern", 1, "s")], 5, Alternative("Worse", "4", [Flag("eu_concern", 1, "s")], 5)) == ["Same category; not shown to be better on the checked flags"]


def test_a_flag_that_two_ingredients_share_is_listed_once_on_an_option():
    items = [product("2", "has E171", "sugar, E171, titanium dioxide")]
    out = suggest(IngredientList("t", ["sugar"], category_tags=["en:spreads"]), Profile(), FakeOFF(items), MATCHER)
    assert [f.kind for f in out[0].flags] == ["eu_banned"]
