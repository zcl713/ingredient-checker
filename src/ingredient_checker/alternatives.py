"""Healthier options: same-category products from Open Food Facts, ranked by the handoff's rule.

Candidates are judged with local checks only (no model call), so twenty candidates cost nothing.
"""
from dataclasses import dataclass, field
from typing import Protocol

from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.intake import _from_product
from ingredient_checker.matching import Matcher
from ingredient_checker.models import Candidate, Flag, IngredientList, Profile
from ingredient_checker.ranking import rank


class CategorySource(Protocol):
    def category(self, category_tag: str, n: int = 20) -> list[dict]: ...


@dataclass
class Alternative:
    name: str
    code: str
    flags: list[Flag] = field(default_factory=list)
    ingredient_count: int = 0


def suggest(original: IngredientList, profile: Profile, off: CategorySource, matcher: Matcher,
            n: int = 3, exclude_code: str | None = None, claims: HealthClaims | None = None) -> list[Alternative]:
    candidates, info = [], {}
    for tag in reversed(original.category_tags[-3:]):  # most specific category first
        for product in off.category(tag, 20):
            code = product.get("code")
            if not code or code == exclude_code or code in info or not product.get("product_name"):
                continue
            ilist = _from_product(product, "candidate")
            if not ilist.label_names:
                continue
            flags = tuple(f for fd in flag_ingredients(ilist, profile, matcher, claims) for f in fd.flags)
            candidates.append(Candidate(product["product_name"], flags, code))
            info[code] = len(ilist.label_names)
        if len(candidates) >= 8:
            break
    return [Alternative(c.name, c.code, list(c.flags), info[c.code]) for c in rank(candidates)[:n]]
