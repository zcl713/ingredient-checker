"""Seam: intake. Any way of naming a Product comes out as one clean IngredientList."""
import pytest

from ingredient_checker.intake import NeedsChoice, resolve, split_ingredients, valid_barcode

# Real shape of Open Food Facts data for 3017620422003: the English text is truncated,
# the French text is the full list.
NUTELLA = {
    "code": "3017620422003", "product_name": "Nutella", "lang": "en",
    "ingredients_text": "sugar, palm oil", "ingredients_text_en": "sugar, palm oil",
    "ingredients_text_fr": "Sucre, huile de palme, NOISETTES 13%, cacao maigre 7,4%, LAIT écrémé en poudre 6,6%, LACTOSERUM en poudre, émulsifiants: lécithines [SOJA), vanilline.",
    "allergens_tags": ["en:milk", "en:nuts", "en:soybeans"], "categories_tags": ["en:spreads", "en:chocolate-spreads"],
}


class FakeOFF:
    def __init__(self, products=None, hits=None):
        self.products, self.hits = products or {}, hits or []

    def product(self, barcode):
        return self.products.get(barcode)

    def search(self, query, n=5):
        return self.hits


class NoLLM:
    def structured(self, *a, **k):
        raise AssertionError("this route must not call the model")


def test_barcode_check_digit():
    assert valid_barcode("3017620422003")
    assert not valid_barcode("3017620422004")
    assert not valid_barcode("12345")


def test_barcode_uses_the_fuller_language_list_and_says_so():
    result = resolve("3017620422003", off=FakeOFF({"3017620422003": NUTELLA}), llm=NoLLM())
    assert result.source.startswith("Open Food Facts barcode 3017620422003")
    assert "hazelnuts" in " ".join(result.label_names).lower() or "noisettes" in " ".join(result.label_names).lower()
    assert len(result.label_names) >= 7
    assert any("incomplete" in n for n in result.notes)
    assert result.allergens_declared == ["milk", "nuts", "soy"]
    assert result.product_name == "Nutella"


def test_unknown_barcode_asks_for_another_route():
    with pytest.raises(LookupError, match="paste"):
        resolve("3017620422003", off=FakeOFF(), llm=NoLLM())


def test_pasted_list_is_split_and_cleaned():
    result = resolve("Ingredients: Water, sugar (cane), E330 (citric acid), flavouring 2%. May contain traces of nuts.", off=FakeOFF(), llm=NoLLM())
    assert result.source == "pasted list"
    assert result.label_names == ["Water", "sugar", "cane", "E330", "citric acid", "flavouring"]


def test_split_handles_nested_commas_and_percentages():
    assert split_ingredients("cocoa 7,4%, emulsifiers: lecithins (soy, sunflower), vanillin") == ["cocoa", "emulsifiers: lecithins", "soy", "sunflower", "vanillin"]


def test_name_with_one_exact_match_is_used_and_stated():
    hits = [{"code": "1", "product_name": "Nutella"}]
    result = resolve("nutella", off=FakeOFF({"1": NUTELLA}, hits), llm=NoLLM())
    assert "matched by name" in result.source


def test_name_with_several_matches_asks_the_user_to_choose():
    hits = [{"code": str(i), "product_name": f"Nutella variant {i}"} for i in range(5)]
    result = resolve("nutella", off=FakeOFF({}, hits), llm=NoLLM())
    assert isinstance(result, NeedsChoice)
    assert len(result.options) == 3
