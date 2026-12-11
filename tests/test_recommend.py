"""Seam: the recommendation gates, the handoff brief and the category search. No model; Open Food Facts is a fake.

An option is shown only if it is in the same category, fits the profile, has fewer flagged ingredients than the
original (as few, if the original is already healthy), and has no worse Nutri-Score or NOVA group."""
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import Flag, IngredientFinding, IngredientList, Profile
from ingredient_checker.pipeline import ProductResult
from ingredient_checker.recommend import (
    Candidate, Score, already_healthy, build_brief, find_candidates, gate, score, verify,
)

MATCHER = load_matcher()
PALM = Flag("literature_concern", 2, "https://pubmed.ncbi.nlm.nih.gov/1/", "Palm oil is associated with higher LDL.")
E171 = Flag("eu_banned", 1, "Reg. (EU) 2022/63")


def s(eu=0, review=0, profile=0, nutri=None, nova=None, researched=True):
    return Score(eu, review, profile, nutri, nova, researched=researched)


# --- gates 2-4 ---------------------------------------------------------------------------

def test_an_option_with_fewer_flagged_ingredients_passes():
    assert gate(s(review=2, nutri="e", nova=4), s(review=1, nutri="d", nova=4), healthy=False) == []


def test_an_option_with_as_many_flags_fails_unless_its_scores_are_better():
    assert gate(s(review=1, nutri="d"), s(review=1, nutri="d"), healthy=False)
    assert gate(s(review=1, nutri="d"), s(review=1, nutri="b"), healthy=False) == []


def test_an_already_healthy_original_only_needs_an_option_that_is_as_good():
    assert gate(s(nutri="a", nova=1), s(nutri="a", nova=1), healthy=True) == []
    assert gate(s(nutri="a", nova=1), s(review=1, nutri="a", nova=1), healthy=True)


def test_a_profile_conflict_always_fails():
    assert "conflicts with your profile" in gate(s(review=3), s(profile=1), healthy=False)


def test_worse_nutriscore_or_nova_fails_even_with_fewer_flags():
    assert any("Nutri-Score" in r for r in gate(s(review=2, nutri="c"), s(nutri="d"), healthy=False))
    assert any("NOVA" in r for r in gate(s(review=2, nova=3), s(nova=4), healthy=False))


def test_an_unknown_score_on_either_side_is_not_held_against_the_option():
    assert gate(s(review=1, nutri="c"), s(nutri=None), healthy=False) == []


def test_the_quick_local_check_cannot_see_review_concerns_so_it_does_not_apply_gate_3():
    assert gate(s(review=1), s(researched=False), healthy=False) == []


def test_already_healthy_means_no_flags_and_good_scores():
    assert already_healthy(s(nutri="a", nova=1)) and already_healthy(s())
    assert not already_healthy(s(review=1, nutri="a")) and not already_healthy(s(nutri="d"))


# --- the brief -----------------------------------------------------------------------------

NUTELLA = IngredientList("barcode", ["sugar", "palm oil", "hazelnuts"], "Nutella", code="009800895250", brand="Nutella",
                         categories=["en:breakfasts", "en:spreads", "en:sweet-spreads", "en:hazelnut-spreads"],
                         countries=["en:france", "en:united-states"], nutriscore="e", nova=4)
FINDINGS = [IngredientFinding("sugar"), IngredientFinding("palm oil", flags=[PALM]),
            IngredientFinding("hazelnuts", flags=[Flag("profile_conflict", 1, "EU allergen law", "EU allergen (nuts)")])]


def test_the_brief_names_the_category_what_to_beat_and_what_to_fit():
    b = build_brief(NUTELLA, FINDINGS, Profile(vegan=True, allergens=["nuts"]))
    assert b.category_tag == "en:hazelnut-spreads" and b.category_label == "hazelnut spreads"
    assert b.improve_on == ["palm oil"] and b.original.nutriscore == "e" and not b.already_healthy
    assert "vegan" in b.profile_summary and "no nuts" in b.profile_summary
    assert b.wider_tags == ["en:sweet-spreads"]  # 'spreads' and 'breakfasts' are too broad to mean the same kind of product
    assert b.country == "en:united-states"


def test_the_agent_may_pick_the_category_but_only_one_of_the_products_own_tags():
    assert build_brief(NUTELLA, FINDINGS, Profile(), category_tag="en:sweet-spreads").category_tag == "en:sweet-spreads"
    assert build_brief(NUTELLA, FINDINGS, Profile(), category_tag="en:pasta-sauces").category_tag == "en:hazelnut-spreads"


def test_a_pasted_list_has_no_category_so_there_is_no_brief():
    assert build_brief(IngredientList("pasted list", ["sugar"]), [], Profile()) is None


# --- the search ----------------------------------------------------------------------------

def product(code, name, text, brand="Other", nutri="d", nova=4, **extra):
    return {"code": code, "product_name": name, "brands": brand, "ingredients_text_en": text, "lang": "en",
            "categories_tags": ["en:spreads", "en:sweet-spreads", "en:hazelnut-spreads"], "countries_tags": ["en:united-states"],
            "nutriscore_grade": nutri, "nova_group": nova, **extra}


class FakeOFF:
    def __init__(self, by_tag):
        self.by_tag, self.asked = by_tag, []

    def category(self, tag, country=None, n=50):
        self.asked.append(tag)
        return self.by_tag.get(tag, [])


class Deps:
    def __init__(self, off):
        self.off, self.matcher, self.claims = off, MATCHER, None


def test_the_search_drops_the_original_its_own_product_line_unchecked_lists_and_profile_conflicts():
    brief = build_brief(NUTELLA, FINDINGS, Profile(vegan=True))
    off = FakeOFF({"en:hazelnut-spreads": [
        product("009800895250", "Nutella", "sugar, palm oil"),                         # the original
        product("1", "Nutella Biscuits", "flour, sugar", brand="Nutella"),             # same product line
        product("2", "No list", ""),                                                   # nothing to check
        product("3", "Milk spread", "sugar, skimmed milk powder, hazelnuts"),          # not vegan
        product("4", "Vegan hazelnut spread", "hazelnuts, sugar, cocoa", nutri="c"),
    ]})
    found, searched = find_candidates(brief, Profile(vegan=True), Deps(off))
    assert [c.code for c in found] == ["4"] and searched == ["en:hazelnut-spreads", "en:sweet-spreads"]


def test_the_search_widens_one_level_up_only_when_the_category_has_too_few_options():
    brief = build_brief(NUTELLA, FINDINGS, Profile())
    many = [product(str(i), f"Spread {i}", "hazelnuts, sugar") for i in range(10, 16)]
    off = FakeOFF({"en:hazelnut-spreads": many})
    find_candidates(brief, Profile(), Deps(off))
    assert off.asked == ["en:hazelnut-spreads"]


def test_verify_researches_each_candidate_and_applies_every_gate_again():
    brief = build_brief(NUTELLA, FINDINGS, Profile())
    good = IngredientList("barcode", ["hazelnuts", "cocoa"], "Good", code="4", nutriscore="c", nova=3)
    worse = IngredientList("barcode", ["sugar", "E171", "palm oil"], "Worse", code="5", nutriscore="e", nova=4)
    results = {"4": ProductResult(good, [IngredientFinding("hazelnuts"), IngredientFinding("cocoa")]),
               "5": ProductResult(worse, [IngredientFinding("sugar"), IngredientFinding("E171", flags=[E171]), IngredientFinding("palm oil", flags=[PALM])])}
    cands = [Candidate(c, r.ingredients.product_name, "", "en:hazelnut-spreads", r.ingredients, score([], r.ingredients, False)) for c, r in results.items()]
    options = verify(brief, cands, Profile(), lambda code: results[code])
    assert [(o.code, o.passed) for o in options] == [("4", True), ("5", False)]
    assert options[0].removed == ["palm oil"] and "more EU-flagged ingredients than the original" in options[1].reasons


def test_widening_follows_the_category_tree_not_other_tags_on_the_product():
    # Nutella also carries 'vegetable fats'; a wider search must go to the parent of hazelnut spreads, not there.
    ilist = IngredientList("barcode", ["sugar"], "Nutella", code="1", categories=["en:vegetable-fats", "en:spreads", "en:sweet-spreads", "en:hazelnut-spreads"])
    b = build_brief(ilist, [IngredientFinding("sugar", flags=[PALM])], Profile())
    assert b.category_tag == "en:hazelnut-spreads" and b.wider_tags == ["en:sweet-spreads"]


def test_the_product_name_catches_what_a_wrong_ingredient_list_misses():
    brief = build_brief(NUTELLA, FINDINGS, Profile(vegan=True, allergens=["peanuts"]))
    off = FakeOFF({"en:hazelnut-spreads": [
        product("1", "Wildflower Honey", "sugar"),            # the database lists only 'sugar'
        product("2", "Creamy Peanut Butter", "salt"),          # ditto, for a peanut allergy
        product("3", "Cocoa spread", "cocoa, sugar", nutri="c"),
    ]})
    found, _ = find_candidates(brief, Profile(vegan=True, allergens=["peanuts"]), Deps(off))
    assert [c.code for c in found] == ["3"]


def test_no_alternatives_for_a_product_with_nothing_flagged_that_fits_the_profile():
    clean = [IngredientFinding("tomatoes"), IngredientFinding("salt")]
    assert build_brief(NUTELLA, clean, Profile()) is None
    conflict = [IngredientFinding("hazelnuts", flags=[Flag("profile_conflict", 1, "EU allergen law", "EU allergen (nuts)")])]
    assert build_brief(NUTELLA, conflict, Profile(allergens=["nuts"])) is not None  # a profile conflict alone is enough


def test_a_dairy_product_with_a_garbled_ingredient_list_is_not_offered_to_a_vegan():
    # Seen live: 'SKYR NATUR' whose ingredient text was a photographed nutrition panel, vegan status unknown.
    from ingredient_checker.recommend import usable_list
    assert not usable_list(["Serviervorschlag -170974467 - Nährwerte tar LIDL 0/100 g 262 kJ/62 kcal", "2 g Fett"])
    assert usable_list(["oat base", "coconut oil", "live cultures"])
    brief = build_brief(NUTELLA, FINDINGS, Profile(vegan=True))
    skyr = product("1", "Skyr Natur", "cultured skimmed milk", categories_tags=["en:dairies", "en:yogurts"],
                   ingredients_analysis_tags=["en:vegan-status-unknown"])
    oat = product("2", "Oat yogurt", "oat base, coconut oil", categories_tags=["en:dairies", "en:yogurts", "en:plant-based-yogurts"],
                  ingredients_analysis_tags=["en:vegan"])
    found, _ = find_candidates(brief, Profile(vegan=True), Deps(FakeOFF({"en:hazelnut-spreads": [skyr, oat]})))
    assert [c.code for c in found] == ["2"]
