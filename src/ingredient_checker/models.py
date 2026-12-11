"""Shared shapes for the domain: Flag, Finding, Profile."""
from dataclasses import dataclass, field
from typing import Literal

FlagKind = Literal[
    "profile_conflict", "eu_banned", "eu_restricted", "eu_concern",
    "literature_concern", "benefit",
]
EU_CONCERNS = {"eu_banned", "eu_restricted", "eu_concern"}


@dataclass(frozen=True)
class Flag:
    kind: FlagKind
    tier: int  # 1 EU, 2 systematic review or meta-analysis, 3 single trial, 4 observational or animal; 0 = a Profile fact, not evidence
    source: str
    note: str = ""
    design: str = ""      # 'Meta-analysis', 'Systematic review'... for a literature flag
    population: str = ""  # who was studied, when the review is limited to a group


def unique_flags(flags) -> list:
    """The same flag (kind, tier, source, note) is shown once, in the order first met."""
    seen, out = set(), []
    for f in flags:
        key = (f.kind, f.tier, f.source, f.note)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


@dataclass
class Profile:
    """The user's saved constraints, edited in the Profile panel and sent with every request."""
    vegan: bool = False
    vegetarian: bool = False
    allergens: list[str] = field(default_factory=list)  # ids from allergens.EU_ALLERGENS
    seed_oil_free: bool = False
    pregnant: bool = False
    notes: str = ""


@dataclass
class IngredientList:
    """One clean list, whichever way the user gave the Product."""
    source: str  # which route produced it, always shown to the user
    label_names: list[str]
    product_name: str | None = None
    allergens_declared: list[str] = field(default_factory=list)  # EU allergen ids the database lists
    notes: list[str] = field(default_factory=list)  # data-quality warnings shown to the user
    # What the database says about the product itself (empty for a pasted list). The recommendation search needs these.
    code: str | None = None
    brand: str = ""
    categories: list[str] = field(default_factory=list)  # Open Food Facts category tags, general to specific
    countries: list[str] = field(default_factory=list)   # where it is sold, e.g. en:united-states
    nutriscore: str | None = None  # a (best) to e
    nova: int | None = None        # 1 unprocessed to 4 ultra-processed


@dataclass
class IngredientFinding:
    """A Finding for one Ingredient: its Flags and a plain-words summary."""
    label_name: str
    ingredient_id: str | None = None
    name: str | None = None
    flags: list[Flag] = field(default_factory=list)
    summary: str = ""
    tier: int | None = None  # strongest Evidence tier found, None if nothing strong exists
    sources: list[str] = field(default_factory=list)
    takeaway: str = ""  # one plain sentence for the table's Evidence column
