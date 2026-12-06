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
    tier: int  # 1 EU, 2 systematic review or meta-analysis, 3 single trial, 4 observational or animal
    source: str


@dataclass(frozen=True)
class Candidate:
    """A Product considered as a healthier option, with the Flags of all its Ingredients."""
    name: str
    flags: tuple[Flag, ...] = field(default_factory=tuple)
