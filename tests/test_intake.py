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


class Translator:
    """Stands in for the model: translates the French list to English, item for item."""
    english = ["sugar", "palm oil", "hazelnuts", "fat-reduced cocoa", "skimmed milk powder", "whey powder", "emulsifiers: lecithins", "soya", "vanillin"]

    def structured(self, system, user, schema, effort="low", image=None):
        assert "Translate" in system
        return schema(ingredients=self.english)


def test_barcode_check_digit():
    assert valid_barcode("3017620422003")
    assert not valid_barcode("3017620422004")
    assert not valid_barcode("12345")


def test_barcode_uses_the_fuller_language_list_and_says_so():
    result = resolve("3017620422003", off=FakeOFF({"3017620422003": NUTELLA}), llm=Translator())
    assert result.source.startswith("Open Food Facts barcode 3017620422003")
    assert "hazelnuts" in result.label_names  # translated, so PubMed and the EU tables are searched in English
    assert len(result.label_names) == 9
    assert any("incomplete" in n for n in result.notes) and any("translated" in n for n in result.notes)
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
    assert split_ingredients("cocoa 7,4%, emulsifiers: lecithins (soy, sunflower), vanillin") == ["cocoa", "lecithins", "soy", "sunflower", "vanillin"]


def test_name_with_one_exact_match_is_used_and_stated():
    hits = [{"code": "1", "product_name": "Nutella"}]
    result = resolve("nutella", off=FakeOFF({"1": NUTELLA}, hits), llm=Translator())
    assert "matched by name" in result.source


def test_name_with_several_matches_asks_the_user_to_choose():
    hits = [{"code": str(i), "product_name": f"Nutella variant {i}"} for i in range(5)]
    result = resolve("nutella", off=FakeOFF({}, hits), llm=NoLLM())
    assert isinstance(result, NeedsChoice)
    assert len(result.options) == 3


def test_an_english_list_is_never_sent_to_the_model():
    english = dict(NUTELLA, ingredients_text="sugar, palm oil, hazelnuts, cocoa", ingredients_text_en="sugar, palm oil, hazelnuts, cocoa", ingredients_text_fr="")
    result = resolve("3017620422003", off=FakeOFF({"3017620422003": english}), llm=NoLLM())
    assert result.label_names == ["sugar", "palm oil", "hazelnuts", "cocoa"]


def test_sentence_claims_are_not_ingredients():
    assert split_ingredients("cocoa, vanillin. Sans gluten. Gluten free.") == ["cocoa", "vanillin"]


def test_functional_class_words_are_not_ingredients():
    from ingredient_checker.intake import split_ingredients

    assert split_ingredients("Carbonated water, sugar, colour: caramel E150d, acid: phosphoric acid, natural flavourings") == \
        ["Carbonated water", "sugar", "caramel E150d", "phosphoric acid", "natural flavourings"]
    assert split_ingredients("cocoa, emulsifiers: lecithins, vanillin") == ["cocoa", "lecithins", "vanillin"]
    assert split_ingredients("water, Colour (Caramel E150d), Acidity Regulator (E330)") == ["water", "Caramel E150d", "E330"]
    assert split_ingredients("sugar, citric acid, colouring foods") == ["sugar", "citric acid", "colouring foods"]  # real names stay


def test_a_translated_class_header_is_not_an_ingredient():
    from ingredient_checker.intake import _from_product

    product = {"product_name": "Cola", "ingredients_text_fr": "eau, couleur, acidifiant, sucre"}
    out = _from_product(product, "t", translate=lambda names: ["water", "Colour", "Acidulant", "sugar"])
    assert out.label_names == ["water", "sugar"]


def test_notes_name_the_language_in_words_and_a_contains_prefix_is_dropped():
    from ingredient_checker.intake import _best_text, split_ingredients

    product = {"ingredients_text_en": "water", "ingredients_text_es": "agua, azúcar, contiene cafeína"}
    _, lang, notes = _best_text(product)
    assert lang == "es" and "used the Spanish list (3 items)" in notes[0]
    assert split_ingredients("water, Contains caffeine, contient arôme, enthält Koffein") == ["water", "caffeine", "arôme", "Koffein"]
    assert split_ingredients("cocoa, contains") == ["cocoa", "contains"]  # a lone word is kept, nothing to strip

    from ingredient_checker.intake import _from_product
    out = _from_product({"ingredients_text_es": "agua, azúcar"}, "t", translate=lambda n: ["water", "sugar"])
    assert "translated from Spanish to English" in " ".join(out.notes)


def test_photos_and_recipes_are_no_longer_inputs():
    import pytest

    from ingredient_checker.intake import resolve

    with pytest.raises(TypeError):
        resolve("x", off=None, llm=None, image=b"bytes")
    with pytest.raises(TypeError):
        resolve("x", off=None, llm=None, mode="recipe")
    out = resolve("200 g flour, 2 eggs, 1 tbsp sugar", off=None, llm=None)  # a quantity list is just a pasted list now, never sent to a model
    assert out.source == "pasted list"


def test_processing_words_and_stray_letters_are_not_ingredients():
    from ingredient_checker.intake import split_ingredients

    assert split_ingredients("sugar, cocoa (dutched), salt") == ["sugar", "cocoa", "salt"]
    assert split_ingredients("flour, vitamins (A, C, E), iron") == ["flour", "Vitamin A", "Vitamin C", "Vitamin E", "iron"]
    assert split_ingredients("flour, vitamins A, C and E, zinc") == ["flour", "Vitamin A", "Vitamin C", "Vitamin E", "zinc"]
    assert split_ingredients("iron, E, zinc") == ["iron", "zinc"]  # a lone letter says nothing, and must never be searched


def test_egg_whites_and_whole_eggs_are_one_ingredient():
    from ingredient_checker.intake import split_ingredients

    assert split_ingredients("egg whites, flour, whole eggs") == ["eggs", "flour"]
    assert split_ingredients("egg yolk, sugar, egg whites") == ["eggs", "sugar"]
    assert split_ingredients("egg whites, flour") == ["egg whites", "flour"]  # a single mention stays as written


def test_a_genus_abbreviation_is_not_split_at_its_full_stop():
    from ingredient_checker.intake import split_ingredients

    assert split_ingredients("milk, live yogurt cultures (L. bulgaricus, S. thermophilus, L. acidophilus), salt") == [
        "milk", "live yogurt cultures", "L. bulgaricus", "S. thermophilus", "L. acidophilus", "salt"]
    assert split_ingredients("GRADE A MILK, LIVE ACTIVE YOGURT CULTURES (L. BULGARICUS, S. THERMOPHILUS, BIFIDUS, L. CASEI)") == [
        "GRADE A MILK", "LIVE ACTIVE YOGURT CULTURES", "L. BULGARICUS", "S. THERMOPHILUS", "BIFIDUS", "L. CASEI"]
    assert split_ingredients("water. sugar. salt") == ["water", "sugar", "salt"]  # a real full stop still ends an item


def test_footnote_asterisks_are_stripped_from_ingredient_names():
    assert split_ingredients("Sugar*, cocoa butter**, milk powder*") == ["Sugar", "cocoa butter", "milk powder"]
    assert split_ingredients("Organic sugar*, organic cocoa*. *Organic ingredients") == ["Organic sugar", "organic cocoa"]
