"""Seam: matching. A Label name goes in, one official Ingredient comes out."""
import pytest

from ingredient_checker.matching import Matcher

# Independent source of truth: Open Food Facts additives taxonomy (en:e171 is titanium
# dioxide) and the Colour Index (CI 77891 is the same pigment).
RECORDS = [
    {"id": "en:e171", "names": ["E171", "Titanium dioxide", "CI 77891"]},
    {"id": "en:e951", "names": ["E951", "Aspartame"]},
]


@pytest.fixture
def matcher():
    return Matcher.from_records(RECORDS)


def test_e_number_resolves_to_its_ingredient(matcher):
    assert matcher.match("E171").id == "en:e171"


@pytest.mark.parametrize(
    "label_name",
    ["titanium dioxide", "TITANIUM DIOXIDE", "  Titanium  Dioxide ", "CI 77891", "ci77891", "E-171", "e 171", "E171"],
)
def test_messy_label_names_resolve_to_the_same_ingredient(matcher, label_name):
    assert matcher.match(label_name).id == "en:e171"


def test_a_typo_still_resolves(matcher):
    assert matcher.match("titanuim dioxide").id == "en:e171"


@pytest.mark.parametrize("label_name", ["salt", "sugar", "E172", "aspartame-free"])
def test_unknown_names_do_not_resolve(matcher, label_name):
    assert matcher.match(label_name) is None


def test_the_real_lookup_table_resolves_cosmetic_and_food_names():
    from ingredient_checker.matching import load_matcher

    real = load_matcher()
    for name in ["E171", "CI 77891", "titanium dioxide", "Oxyde de titane"]:
        found = real.match(name)
        assert found.id == "en:e171"
        assert found.props["efsa_doi_url"].startswith("http")  # every match carries its EFSA opinion
    assert real.match("aspartame").props["adi_mg_per_kg_bw"] == "40"


def test_real_table_e_numbers_resolve_even_when_the_taxonomy_name_is_odd():
    from ingredient_checker.matching import load_matcher

    real = load_matcher()
    # the taxonomy stores E202's display name as "E202 - 1K202" and E300's as "E300 - 3A300"
    assert real.match("E202").id == "en:e202"
    assert real.match("e300").id == "en:e300"
    assert real.match("potassium sorbate").id == "en:e202"


def test_a_name_missing_its_suffix_still_resolves_when_it_is_unambiguous():
    from ingredient_checker.matching import load_matcher

    real = load_matcher()
    assert real.match("sunset yellow").id == "en:e110"  # the table says "Sunset yellow FCF"
    assert real.match("sugar") is None  # a common word must not become an additive
