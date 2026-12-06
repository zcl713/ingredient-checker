"""The product pipeline: normalize -> match and flag -> evidence -> alternatives."""
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ingredient_checker.alternatives import Alternative, suggest
from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.evidence import OpinionSource, ReviewSource, find_evidence
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.intake import NeedsChoice, OpenFoodFactsLike, resolve
from ingredient_checker.llm import LLM, Swaps
from ingredient_checker.matching import Matcher
from ingredient_checker.models import IngredientFinding, IngredientList, Profile

MAX_EVIDENCE = 6  # ingredients researched per product, additives first
SKIP = {"water", "aqua", "salt", "eau", "sel"}


@dataclass
class Deps:
    off: OpenFoodFactsLike
    opinions: OpinionSource
    reviews: ReviewSource
    matcher: Matcher
    llm: LLM
    claims: HealthClaims | None = None


@dataclass
class ProductResult:
    ingredients: IngredientList
    findings: list[IngredientFinding]
    alternatives: list[Alternative] = field(default_factory=list)
    swaps: list[dict] = field(default_factory=list)
    unresearched: list[str] = field(default_factory=list)


def _worth_researching(f: IngredientFinding) -> bool:
    return f.ingredient_id is not None or f.label_name.casefold() not in SKIP and not f.label_name.startswith("(")


def check_product(text: str | None, profile: Profile, deps: Deps, *, image: bytes | None = None,
                  mode: str = "auto", trace: Callable[[str], None] = lambda _: None) -> ProductResult | NeedsChoice:
    ilist = resolve(text, off=deps.off, llm=deps.llm, image=image, mode=mode)
    if isinstance(ilist, NeedsChoice):
        return ilist
    trace(f"Intake: {ilist.source} -> {len(ilist.label_names)} ingredients")
    findings = flag_ingredients(ilist, profile, deps.matcher, deps.claims)

    # Additives (which have an EFSA opinion pointer) first, then everything else, capped.
    order = sorted((f for f in findings if _worth_researching(f)), key=lambda f: f.ingredient_id is None)
    chosen = order[:MAX_EVIDENCE]

    def research(f: IngredientFinding) -> IngredientFinding:
        ingredient = deps.matcher.match(f.label_name)
        out = find_evidence(f, ingredient, deps.opinions, deps.reviews, deps.llm)
        trace(f"Evidence: {f.label_name} -> tier {out.tier or 'none'}")
        return out

    with ThreadPoolExecutor(max_workers=4) as pool:
        done = dict(zip((id(f) for f in chosen), pool.map(research, chosen)))
    findings = [done.get(id(f), f) for f in findings]
    unresearched = [f.label_name for f in order[MAX_EVIDENCE:]]

    result = ProductResult(ilist, findings, unresearched=unresearched)
    if mode == "recipe" or ilist.source.startswith("recipe"):
        result.swaps = recipe_swaps(findings, profile, deps)
    elif ilist.category_tags:
        code = next((w for w in ilist.source.split() if w.isdigit() and len(w) >= 8), None)
        result.alternatives = suggest(ilist, profile, deps.off, deps.matcher, exclude_code=code, claims=deps.claims)
        trace(f"Alternatives: {len(result.alternatives)} from category {ilist.category_tags[-1]}")
    return result


def recipe_swaps(findings: list[IngredientFinding], profile: Profile, deps: Deps) -> list[dict]:
    """Propose substitutes for flagged ingredients, and keep only those that pass the same flag check."""
    problems = [f.label_name for f in findings if any(fl.kind != "benefit" for fl in f.flags)]
    if not problems:
        return []
    ask = deps.llm.structured(
        "Suggest one common culinary substitute for each flagged recipe ingredient. It must respect the user's profile "
        f"({profile}). Plain ingredient names only. Use advice-only language in `why`.",
        "Flagged ingredients: " + ", ".join(problems), Swaps)
    kept = []
    for swap in ask.swaps:
        check = flag_ingredients(IngredientList("swap", [swap.replacement]), profile, deps.matcher)
        if not any(fl.kind in ("profile_conflict", "eu_banned") for fd in check for fl in fd.flags):
            kept.append({"original": swap.original, "replacement": swap.replacement, "why": swap.why})
    return kept
