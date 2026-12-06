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
