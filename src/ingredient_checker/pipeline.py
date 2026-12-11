"""The product pipeline: normalize -> match and flag -> evidence."""
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.evidence import OpinionSource, ReviewSource, evidence_term, find_evidence
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.intake import NeedsChoice, OpenFoodFactsLike, resolve
from ingredient_checker.llm import LLM
from ingredient_checker.matching import Matcher
from ingredient_checker.profile_notes import apply_notes
from ingredient_checker.models import IngredientFinding, IngredientList, Profile

MAX_EVIDENCE = 30  # ingredients researched per product, additives first
SKIP = {"water", "aqua", "salt", "eau", "sel"}
# Too vague to have evidence of their own: a search for them only finds papers about something else.
GENERIC = {"natural flavor", "natural flavors", "natural flavour", "natural flavours", "flavor", "flavors", "flavour", "flavours", "artificial flavor",
           "artificial flavors", "artificial flavour", "artificial flavours", "spice", "spices", "seasoning", "seasonings", "colour", "color", "coloring", "colouring"}


@dataclass
class Deps:
    off: OpenFoodFactsLike
    opinions: OpinionSource
    reviews: ReviewSource
    matcher: Matcher
    llm: LLM
    claims: HealthClaims | None = None
    cache: dict = field(default_factory=dict)  # ingredient + profile -> researched finding, shared by every product checked


@dataclass
class ProductResult:
    ingredients: IngredientList
    findings: list[IngredientFinding]
    unresearched: list[str] = field(default_factory=list)


def _worth_researching(f: IngredientFinding) -> bool:
    label = f.label_name.casefold().strip()
    if len(label) < 3 or label in GENERIC:
        return False  # "E" is not an ingredient, and "natural flavor" has no evidence of its own
    return f.ingredient_id is not None or f.label_name.casefold() not in SKIP and not f.label_name.startswith("(")


def research_one(f: IngredientFinding, deps: Deps, profile: Profile) -> IngredientFinding:
    """Look one ingredient up in the evidence, once: the same ingredient in another product comes from the cache."""
    key = (f.label_name.casefold().strip(), json.dumps({k: v for k, v in asdict(profile).items() if k != "notes"}, sort_keys=True))  # the profile decides which flags it carries
    if key not in deps.cache:
        deps.cache[key] = find_evidence(f, deps.matcher.match(evidence_term(f.label_name)), deps.opinions, deps.reviews, deps.llm)
    return deps.cache[key]


def check_product(text: str | None, profile: Profile, deps: Deps, *, trace: Callable[[str], None] = lambda _: None) -> ProductResult | NeedsChoice:
    ilist = resolve(text, off=deps.off, llm=deps.llm)
    if isinstance(ilist, NeedsChoice):
        return ilist
    trace(f"Intake: {ilist.source} -> {len(ilist.label_names)} ingredients")
    findings = flag_ingredients(ilist, profile, deps.matcher, deps.claims)

    # Additives (which have an EFSA opinion pointer) first, then everything else, capped.
    order = sorted((f for f in findings if _worth_researching(f)), key=lambda f: f.ingredient_id is None)
    chosen = order[:MAX_EVIDENCE]

    def research(f: IngredientFinding) -> IngredientFinding:
        out = research_one(f, deps, profile)
        trace(f"Evidence: {f.label_name} -> tier {out.tier or 'none'}")
        return out

    with ThreadPoolExecutor(max_workers=6) as pool:
        done = dict(zip((id(f) for f in chosen), pool.map(research, chosen)))
    findings = [done.get(id(f), f) for f in findings]
    findings = apply_notes(findings, profile.notes, deps.llm)  # after the cached research, so a note never leaks into another user's cached result
    unresearched = [f.label_name for f in order[MAX_EVIDENCE:]]

    return ProductResult(ilist, findings, unresearched=unresearched)
