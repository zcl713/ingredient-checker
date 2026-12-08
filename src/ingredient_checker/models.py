"""Shared shapes for the domain: Flag, Finding, Candidate."""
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


@dataclass(frozen=True)
class Candidate:
    """A Product considered as a healthier option, with the Flags of all its Ingredients."""
    name: str
    flags: tuple[Flag, ...] = field(default_factory=tuple)
    code: str = ""  # barcode, when the candidate is a real Product
    uncertain: int = 0  # ingredients that were not looked up in the evidence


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
    category_tags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # data-quality warnings shown to the user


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
