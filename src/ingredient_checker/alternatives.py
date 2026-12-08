"""Same-category options: products from Open Food Facts, ranked by the handoff's rule (fewer flagged concerns).

Candidates are judged with local checks only (no model call), so twenty candidates cost nothing.
"""
import re
from dataclasses import dataclass, field
from typing import Protocol

from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.intake import _from_product
from ingredient_checker.matching import Matcher
from ingredient_checker.models import Candidate, Flag, IngredientList, Profile, unique_flags
from ingredient_checker.ranking import rank


class CategorySource(Protocol):
    def category(self, category_tag: str, n: int = 20) -> list[dict]: ...


@dataclass
class Alternative:
    name: str
    code: str
    flags: list[Flag] = field(default_factory=list)
    ingredient_count: int = 0
    labels: list[str] = field(default_factory=list)        # the option's ingredient names, for researching them
    unresearched: list[str] = field(default_factory=list)  # ingredients that were not looked up in the evidence


_GENERIC_FIRST_WORDS = {"organic", "bio", "chocolate", "original", "classic", "natural", "fresh", "french", "italian", "creamy", "sugar", "white", "dark", "milk"}


def _words(name: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", name.casefold()).split()


def _same_product_line(original_name: str | None, candidate_name: str) -> bool:
    """'Coca-Cola Zero' is not an alternative to 'Coca-Cola Original': same maker, same line."""
    a, b = _words(original_name or ""), _words(candidate_name)
    if not a or not b:
        return False
    if " ".join(a) in " ".join(b) or " ".join(b) in " ".join(a):
        return True
    return a[0] == b[0] and len(a[0]) >= 4 and a[0] not in _GENERIC_FIRST_WORDS


def suggest(original: IngredientList, profile: Profile, off: CategorySource, matcher: Matcher,
            n: int = 3, exclude_code: str | None = None, claims: HealthClaims | None = None) -> list[Alternative]:
    candidates, info, labels = [], {}, {}
    for tag in reversed(original.category_tags[-3:]):  # most specific category first
        for product in off.category(tag, 20):
            code = product.get("code")
            if not code or code == exclude_code or code in info or not product.get("product_name"):
                continue
            if _same_product_line(original.product_name, product["product_name"]):
                continue
            ilist = _from_product(product, "candidate")
            if not ilist.label_names:
                continue
            flags = tuple(unique_flags(f for fd in flag_ingredients(ilist, profile, matcher, claims) for f in fd.flags))
            candidates.append(Candidate(product["product_name"], flags, code))
            labels[code] = ilist.label_names
        if len(candidates) >= 8:
            break
    return [Alternative(c.name, c.code, list(c.flags), len(labels[c.code]), labels[c.code]) for c in rank(candidates)[:n]]


def why_better(original_flags: list[Flag], original_count: int, alt: Alternative) -> list[str]:
    """Up to three short reasons an option ranks above the checked product, each read straight off the flags and counts."""
    risks = lambda flags: [f for f in flags if f.kind != "benefit"]
    before, after = risks(original_flags), risks(alt.flags)
    reasons = []
    if not after and alt.unresearched:
        reasons.append(f"No concerns found ({len(alt.unresearched)} ingredients not researched)")
    elif not after:
        reasons.append("No flagged concerns")
    elif len(after) < len(before):
        reasons.append(f"Fewer flagged concerns ({len(after)} vs {len(before)})")
    claim = next((f.note.split(" (EU-authorised")[0] for f in alt.flags if f.kind == "benefit" and f.tier == 1 and f.note), None)
    if claim:
        reasons.append(f"EU-authorised claim: {claim}"[:110])
    if any(f.kind == "eu_banned" for f in original_flags) and not any(f.kind == "eu_banned" for f in alt.flags):
        reasons.append("No EU-banned additive")
    if any(f.kind == "profile_conflict" for f in original_flags) and not any(f.kind == "profile_conflict" for f in alt.flags):
        reasons.append("No conflict with your profile")
    if 0 < alt.ingredient_count < original_count:
        reasons.append(f"Shorter ingredient list ({alt.ingredient_count} vs {original_count})")
    return reasons[:3] or ["Same category; not shown to be better on the checked flags"]
