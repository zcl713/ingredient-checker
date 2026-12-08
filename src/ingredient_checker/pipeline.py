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
from ingredient_checker.models import Candidate, IngredientFinding, IngredientList, Profile, unique_flags
from ingredient_checker.ranking import rank

MAX_EVIDENCE = 6  # ingredients researched per product, additives first
ALT_POOL = 4          # options considered before the best three are kept
MAX_ALT_EVIDENCE = 12 # new ingredients researched across all options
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
    researched = {f.label_name.casefold(): done[id(f)].flags for f in chosen}
    findings = [done.get(id(f), f) for f in findings]
    unresearched = [f.label_name for f in order[MAX_EVIDENCE:]]

    result = ProductResult(ilist, findings, unresearched=unresearched)
    if mode == "recipe" or ilist.source.startswith("recipe"):
        result.swaps = recipe_swaps(findings, profile, deps)
    elif ilist.category_tags:
        code = next((w for w in ilist.source.split() if w.isdigit() and len(w) >= 8), None)
        pool_ = suggest(ilist, profile, deps.off, deps.matcher, n=ALT_POOL, exclude_code=code, claims=deps.claims)
        result.alternatives = research_alternatives(pool_, researched, profile, deps)
        trace(f"Alternatives: {len(result.alternatives)} from category {ilist.category_tags[-1]}")
    return result


def research_alternatives(alts: list[Alternative], known: dict[str, list], profile: Profile, deps: Deps, n: int = 3) -> list[Alternative]:
    """Look the options' ingredients up in the same evidence as the checked product, then rank them again.
    `known` holds what that product's own ingredients already found, so sugar is never researched twice."""
    todo: dict[str, IngredientFinding] = {}
    for a in alts:
        for label in a.labels:
            key = label.casefold()
            if key in known or key in todo:
                continue
            f = flag_ingredients(IngredientList("option", [label]), profile, deps.matcher, deps.claims)[0]
            if _worth_researching(f):
                todo[key] = f
    chosen = sorted(todo.values(), key=lambda f: f.ingredient_id is None)[:MAX_ALT_EVIDENCE]

    def research(f: IngredientFinding) -> IngredientFinding:
        return find_evidence(f, deps.matcher.match(f.label_name), deps.opinions, deps.reviews, deps.llm)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(research, chosen))
    found = dict(known) | {f.label_name.casefold(): r.flags for f, r in zip(chosen, results)}
    skipped = set(todo) - {f.label_name.casefold() for f in chosen}
    updated = {}
    for a in alts:
        extra = [fl for label in a.labels for fl in found.get(label.casefold(), [])]
        updated[a.code] = Alternative(a.name, a.code, unique_flags(list(a.flags) + extra), a.ingredient_count, a.labels,
                                      [label for label in a.labels if label.casefold() in skipped])
    ranked = rank([Candidate(a.name, tuple(a.flags), a.code, len(a.unresearched)) for a in updated.values()])
    return [updated[c.code] for c in ranked[:n]]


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
