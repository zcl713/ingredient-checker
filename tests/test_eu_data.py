"""EU data platform tables: the Union list of additives, authorised health claims, the 14 allergens."""
import sqlite3

import pytest

from ingredient_checker.allergens import EU_ALLERGENS
from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.matching import DEFAULT_DB, load_matcher
from ingredient_checker.models import IngredientList, Profile

MATCHER = load_matcher()
CLAIMS = HealthClaims.load()


def test_nitrites_are_on_the_union_list_through_a_code_range():
    # the EU file lists them as one entry, "E 249 - 250"
    assert MATCHER.match("E250").props["eu_listed"]
    assert MATCHER.match("E249").props["eu_listed"]


def test_titanium_dioxide_is_absent_from_the_union_list():
    assert not MATCHER.match("E171").props["eu_listed"]


def test_an_additive_finding_states_its_eu_listing_with_a_source():
    out = flag_ingredients(IngredientList("t", ["aspartame"]), Profile(), MATCHER, CLAIMS)[0]
    assert "Union list" in out.summary and "34 food categories" in out.summary
    assert any("food-feed-portal" in s for s in out.sources)
    assert out.tier == 1 and out.flags == []  # information, not a concern


@pytest.mark.parametrize("label", ["vitamin D", "Vitamin D3", "cholecalciferol", "calcium carbonate"])
def test_vitamins_and_minerals_get_an_eu_authorised_benefit(label):
    out = flag_ingredients(IngredientList("t", [label]), Profile(), MATCHER, CLAIMS)[0]
    benefits = [f for f in out.flags if f.kind == "benefit"]
    assert benefits and all(f.tier == 1 and f.source.startswith("http") for f in benefits)
    assert len(benefits) <= 2


@pytest.mark.parametrize("label", ["sugar", "pea protein", "palm oil", "natural flavouring"])
def test_everything_else_gets_no_invented_benefit(label):
    out = flag_ingredients(IngredientList("t", [label]), Profile(), MATCHER, CLAIMS)[0]
    assert not [f for f in out.flags if f.kind == "benefit"]


def test_our_hard_coded_allergens_match_the_official_annex_ii_list():
    official = [r[0] for r in sqlite3.connect(DEFAULT_DB).execute("SELECT name FROM eu_allergens")]
    assert len(official) == 14 == len(EU_ALLERGENS)
    for allergen_id in EU_ALLERGENS:
        # every id we use is named somewhere in exactly one official entry
        needle = {"gluten": "gluten", "soy": "soybeans", "nuts": "nuts, namely", "sulphites": "sulphur dioxide"}.get(allergen_id, allergen_id)
        assert sum(needle in name.lower() for name in official) == 1, allergen_id
