"""Seam: researching the ingredients of same-category options, so 'no flagged concerns' is not just 'not looked at'."""
from ingredient_checker.alternatives import Alternative, why_better
from ingredient_checker.evidence import Paper
from ingredient_checker.llm import LiteratureItem, LiteratureReading
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import Flag, Profile
from ingredient_checker.pipeline import Deps, research_alternatives

MATCHER = load_matcher()


class Opinions:
    def get(self, doi_url, name=None, e_number=None):
        return None


class Reviews:
    def __init__(self):
        self.terms = []

    def search(self, term, n=5):
        self.terms.append(term)
        return [Paper("111", "A review", "abstract")]


class LLM:
    def structured(self, system, user, schema, effort="low", image=None):
        return LiteratureReading(items=[LiteratureItem(pmid="111", direction="concern", summary="Reviews associate it with harm.")], takeaway="Associated with harm.")


def deps():
    return Deps(off=None, opinions=Opinions(), reviews=Reviews(), matcher=MATCHER, llm=LLM())


def test_options_are_researched_reusing_what_the_checked_product_already_found():
    d = deps()
    sugar_concern = Flag("literature_concern", 2, "https://pubmed.ncbi.nlm.nih.gov/37019448/", "Sugar is associated with harm.")
    known = {"sugar": [sugar_concern]}
    sweet = Alternative("Sweet soda", "1", [], 3, labels=["water", "sugar", "lemon juice"])
    plain = Alternative("Plain water", "2", [], 1, labels=["water"])
    out = research_alternatives([sweet, plain], known, Profile(), d, n=2)
    assert [a.name for a in out] == ["Plain water", "Sweet soda"]  # the option with concerns now ranks last
    sweet_out = out[1]
    assert sugar_concern in sweet_out.flags and any(f.kind == "literature_concern" and "harm" in f.note for f in sweet_out.flags)
    assert not any("sugar" in t for t in d.reviews.terms)  # sugar was already researched for the checked product
    assert any("lemon juice" in t for t in d.reviews.terms) and not any(t.startswith("water") for t in d.reviews.terms)
    assert out[0].flags == [] and out[0].unresearched == []


def test_ingredients_beyond_the_research_cap_are_listed_as_not_researched():
    d = deps()
    many = Alternative("Long list", "1", [], 9, labels=[f"fruit{i}" for i in range(15)])
    out = research_alternatives([many], {}, Profile(), d, n=1)
    assert len(d.reviews.terms) == 12 and len(out[0].unresearched) == 3


def test_why_better_does_not_claim_no_concerns_when_ingredients_were_not_looked_at():
    alt = Alternative("A", "1", [], 5, unresearched=["x", "y"])
    assert why_better([], 5, alt) == ["No concerns found (2 ingredients not researched)"]


def test_a_review_benefit_is_not_described_as_an_eu_claim():
    review = Flag("benefit", 2, "https://pubmed.ncbi.nlm.nih.gov/1/", "A meta-analysis found buffering supplements help athletes.")
    assert why_better([Flag("eu_concern", 1, "s")], 5, Alternative("A", "1", [review], 5)) == ["No flagged concerns", "Shorter ingredient list (5 vs 5)"][:1] + []
