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
