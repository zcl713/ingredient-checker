"""Seam: researching one ingredient: vague names are skipped, and each ingredient is looked up once."""
from ingredient_checker.evidence import Paper
from ingredient_checker.llm import LiteratureItem, LiteratureReading
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import Profile
from ingredient_checker.pipeline import Deps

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


def test_vague_or_tiny_labels_are_not_searched_and_each_ingredient_is_looked_up_once():
    from ingredient_checker.models import IngredientFinding
    from ingredient_checker.pipeline import _worth_researching, research_one

    assert not any(_worth_researching(IngredientFinding(n)) for n in ["E", "Natural Flavor", "natural flavours", "spices", "(declared allergen: milk)"])
    assert _worth_researching(IngredientFinding("sugar"))
    d = deps()
    first = research_one(IngredientFinding("sugar"), d, Profile())
    again = research_one(IngredientFinding("Sugar"), d, Profile())
    assert again is first and len(d.reviews.terms) == 1  # the second lookup came from the cache
    research_one(IngredientFinding("sugar"), d, Profile(vegan=True))
    assert len(d.reviews.terms) == 2  # a different profile can flag differently, so it is looked up again
