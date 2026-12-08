"""Seam: ranking the healthier options. The rule is fixed in the handoff:
1. drop profile conflicts; 2. fewer EU concerns first; 3. fewer tier-2 literature concerns;
benefits only break ties."""
from ingredient_checker.models import Candidate, Flag
from ingredient_checker.ranking import rank

EU = Flag("eu_restricted", tier=1, source="EU")
LIT = Flag("literature_concern", tier=2, source="PMID")
WEAK_LIT = Flag("literature_concern", tier=4, source="PMID")
CONFLICT = Flag("profile_conflict", tier=1, source="EU allergen list")
BENEFIT = Flag("benefit", tier=1, source="EU health claims")


def names(candidates):
    return [c.name for c in candidates]


def test_profile_conflicts_are_dropped():
    clean, conflicting = Candidate("clean"), Candidate("conflicting", (CONFLICT,))
    assert names(rank([conflicting, clean])) == ["clean"]


def test_eu_concerns_outrank_literature_concerns():
    # one EU concern is worse than one tier-2 literature concern: rule 2 comes before rule 3
    eu_flagged, lit_flagged = Candidate("eu", (EU,)), Candidate("lit", (LIT,))
    assert names(rank([eu_flagged, lit_flagged])) == ["lit", "eu"]


def test_fewer_concerns_rank_higher():
    two, one = Candidate("two", (EU, EU)), Candidate("one", (EU,))
    assert names(rank([two, one])) == ["one", "two"]


def test_only_tier_2_literature_counts():
    weak, none = Candidate("weak", (WEAK_LIT,)), Candidate("none")
    assert names(rank([weak, none])) == ["weak", "none"]  # equal: input order kept, tier 4 ignored


def test_benefits_only_break_ties():
    plain, benefit = Candidate("plain"), Candidate("benefit", (BENEFIT,))
    assert names(rank([plain, benefit])) == ["benefit", "plain"]
    # but a benefit never rescues a worse product
    worse = Candidate("worse", (EU, BENEFIT, BENEFIT))
    assert names(rank([worse, plain])) == ["plain", "worse"]


def test_an_option_with_unresearched_ingredients_does_not_beat_a_fully_researched_equal():
    sure, unsure = Candidate("sure", (), "1", 0), Candidate("unsure", (), "2", 5)
    assert names(rank([unsure, sure])) == ["sure", "unsure"]
    assert names(rank([Candidate("unsure", (), "2", 5), Candidate("concerned", (LIT,), "3", 0)])) == ["unsure", "concerned"]  # concerns still come first
