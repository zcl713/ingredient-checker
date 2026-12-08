"""Rank healthier options by the handoff's rule."""
from ingredient_checker.models import EU_CONCERNS, Candidate


def _concerns(candidate: Candidate) -> tuple[int, int, int]:
    eu = sum(f.kind in EU_CONCERNS for f in candidate.flags)
    lit = sum(f.kind == "literature_concern" and f.tier == 2 for f in candidate.flags)
    benefits = sum(f.kind == "benefit" for f in candidate.flags)
    # sorted ascending: fewer EU concerns, then fewer tier-2 concerns, then fewer unresearched ingredients, then MORE benefits
    return (eu, lit, candidate.uncertain, -benefits)


def rank(candidates: list[Candidate]) -> list[Candidate]:
    kept = [c for c in candidates if not any(f.kind == "profile_conflict" for f in c.flags)]
    return sorted(kept, key=_concerns)  # sorted() is stable: ties keep input order
