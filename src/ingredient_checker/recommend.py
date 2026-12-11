"""Product recommendations: same category, and better than (or, for an already healthy product, as good as) the original.

The agents decide which category to search and which candidates look like the same kind of product. Everything that
decides whether an option may be shown is code here, so it can be tested and cannot be talked round:

  Gate 1  same category: the option comes from a search on the original's own Open Food Facts category tag.
  Gate 2  fits the profile: no profile conflict (allergens, vegan, seed oils, pregnancy, the user's notes).
  Gate 3  fewer flagged ingredients than the original; the same number is enough if the original is already healthy.
  Gate 4  Nutri-Score and NOVA group no worse than the original's, when both are known.
"""
import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ingredient_checker.analysis import flag_ingredients
from ingredient_checker.intake import NeedsChoice, _from_product
from ingredient_checker.models import EU_CONCERNS, IngredientFinding, IngredientList, Profile

MAX_VERIFIED = 3   # options researched in full; each one is a whole product check
WIDEN_LEVELS = 2   # how many steps up the category tree the search may go when the specific category has too few options
# Category tags too broad to mean "the same kind of product".
TOO_BROAD = {"en:plant-based-foods-and-beverages", "en:plant-based-foods", "en:beverages", "en:foods", "en:groceries",
             "en:snacks", "en:sweet-snacks", "en:salty-snacks", "en:breakfasts", "en:dairies", "en:meals", "en:condiments",
             "en:sauces", "en:spreads", "en:desserts", "en:frozen-foods", "en:canned-foods", "en:fermented-foods",
             "en:fermented-milk-products", "en:cereals-and-potatoes", "en:fruits-and-vegetables-based-foods",
             "en:beverages-and-beverages-preparations", "en:non-alcoholic-beverages", "en:dried-products", "en:farming-products"}
GRADES = "abcde"
DAIRY_CATEGORIES = {"en:dairies", "en:milks", "en:yogurts", "en:cheeses", "en:fermented-milk-products", "en:dairy-desserts", "en:creams", "en:butters"}
PARENTS_FILE = Path(__file__).resolve().parents[2] / "data" / "category_parents.json"  # built by scripts/build_categories.py


@lru_cache(maxsize=1)
def _parents() -> dict[str, list[str]]:
    return json.loads(PARENTS_FILE.read_text(encoding="utf-8")) if PARENTS_FILE.exists() else {}


def ancestors(tag: str, parents: dict[str, list[str]] | None = None) -> list[str]:
    """The category's parents, grandparents and so on in the Open Food Facts taxonomy, nearest first."""
    parents = _parents() if parents is None else parents
    out, frontier = [], [tag]
    while frontier:
        nxt = []
        for t in frontier:
            for p in parents.get(t, []):
                if p not in out and p != tag:
                    out.append(p)
                    nxt.append(p)
        frontier = nxt
    return out


@dataclass(frozen=True)
class Score:
    """What gates 2-4 compare. `researched` is False for the quick local check, which cannot see review concerns yet."""
    eu: int                 # ingredients with an EU flag (banned, restricted, EFSA concern)
    review: int             # ingredients with a systematic-review concern
    profile: int            # ingredients that conflict with the profile
    nutriscore: str | None
    nova: int | None
    flagged: tuple[str, ...] = ()  # names of the ingredients behind eu + review
    researched: bool = True

    @property
    def flags(self) -> int:
        return self.eu + self.review


def score(findings: list[IngredientFinding], ilist: IngredientList, researched: bool = True) -> Score:
    eu, review, profile, flagged = 0, 0, 0, []
    for f in findings:
        kinds = {x.kind for x in f.flags}
        if kinds & EU_CONCERNS:
            eu += 1
        elif "literature_concern" in kinds:
            review += 1
        if kinds & (EU_CONCERNS | {"literature_concern"}):
            flagged.append(f.label_name)
        if "profile_conflict" in kinds:
            profile += 1
    return Score(eu, review, profile, ilist.nutriscore, ilist.nova, tuple(flagged), researched)


def needs_alternatives(s: Score) -> bool:
    """Alternatives are only proposed when something is wrong: a flagged ingredient or a conflict with the profile."""
    return s.flags > 0 or s.profile > 0


def already_healthy(s: Score) -> bool:
    """No flagged ingredient, and the scores (when known) are in the good half: Nutri-Score A or B, NOVA 1 or 2."""
    return s.flags == 0 and s.nutriscore in (None, "a", "b") and s.nova in (None, 1, 2)


def _worse(a, b, order=None) -> bool:
    """True when a is worse than b; unknown on either side is never 'worse'."""
    if a is None or b is None:
        return False
    return (order.index(a) > order.index(b)) if order else a > b


def _better(a, b, order=None) -> bool:
    if a is None or b is None:
        return False
    return (order.index(a) < order.index(b)) if order else a < b


def gate(original: Score, option: Score, healthy: bool) -> list[str]:
    """Why an option may not be recommended; an empty list means it passes gates 2-4."""
    reasons = []
    if option.profile:
        reasons.append("conflicts with your profile")
    if option.eu > original.eu:
        reasons.append("more EU-flagged ingredients than the original")
    if _worse(option.nutriscore, original.nutriscore, GRADES):
        reasons.append(f"worse Nutri-Score ({option.nutriscore.upper()} vs {original.nutriscore.upper()})")
    if _worse(option.nova, original.nova):
        reasons.append(f"more processed (NOVA {option.nova} vs {original.nova})")
    if option.researched:
        fewer = option.flags < original.flags
        same_but_better_scores = option.flags == original.flags and (_better(option.nutriscore, original.nutriscore, GRADES) or _better(option.nova, original.nova))
        if healthy and option.flags > original.flags:
            reasons.append("more flagged ingredients than the original")
        elif not healthy and not (fewer or same_but_better_scores):
            reasons.append("not fewer flagged ingredients than the original, and no better scores")
    return reasons


@dataclass
class Brief:
    """What the product agent hands to the recommendation agent."""
    category_tag: str
    category_label: str
    original_code: str | None
    original_name: str
    original_brand: str
    original: Score
    already_healthy: bool
    improve_on: list[str]            # the original's flagged ingredients the options should not have
    profile_summary: list[str]       # what the option must fit, in words
    wider_tags: list[str] = field(default_factory=list)
    country: str | None = None


def _label(tag: str) -> str:
    return tag.split(":", 1)[-1].replace("-", " ")


def _specific_tags(tags: list[str]) -> list[str]:
    return [t for t in tags if t.startswith("en:") and t not in TOO_BROAD]


def _profile_words(profile: Profile) -> list[str]:
    words = [w for w, on in (("vegan", profile.vegan), ("vegetarian", profile.vegetarian), ("seed-oil-free", profile.seed_oil_free), ("pregnancy", profile.pregnant)) if on]
    words += [f"no {a}" for a in profile.allergens]
    if profile.notes:
        words.append(f"notes: {profile.notes}")
    return words


def most_specific(tags: list[str], parents: dict[str, list[str]] | None = None) -> str:
    """The tag with the longest line of ancestors that is not itself an ancestor of another tag on the product."""
    above = {a for t in tags for a in ancestors(t, parents)}
    leaves = [t for t in tags if t not in above] or tags
    return max(leaves, key=lambda t: (len(ancestors(t, parents)), tags.index(t)))


def build_brief(ilist: IngredientList, findings: list[IngredientFinding], profile: Profile, category_tag: str | None = None,
                category_label: str | None = None) -> Brief | None:
    """The handoff brief. The agent may choose the category; code checks the choice is one of the product's own tags.
    When the category has too few options, the search widens to its parents in the category tree, never to an unrelated tag."""
    tags = _specific_tags(ilist.categories)
    if not tags:
        return None
    if not needs_alternatives(score(findings, ilist)):
        return None  # nothing flagged and it fits the profile: no alternatives
    chosen = category_tag if category_tag in tags else most_specific(tags)
    wider = [a for a in ancestors(chosen) if a.startswith("en:") and a not in TOO_BROAD][:WIDEN_LEVELS]
    original = score(findings, ilist)
    country = "en:united-states" if "en:united-states" in ilist.countries else (ilist.countries[0] if ilist.countries else None)
    label = category_label if category_label and " " in category_label.strip() else _label(chosen)  # the agent may pass the raw tag
    return Brief(chosen, label, ilist.code, ilist.product_name or "the original", ilist.brand, original,
                 already_healthy(original), list(original.flagged), _profile_words(profile), wider, country)


@dataclass
class Candidate:
    code: str
    name: str
    brand: str
    category_tag: str
    ilist: IngredientList
    quick: Score


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (name or "").casefold())}


def _same_line(product: dict, brief: Brief) -> bool:
    """Another size or flavour of the original: same brand and a shared name word ('Nutella', 'Nutella B-ready')."""
    brand = (product.get("brands") or "").split(",")[0].strip().casefold()
    return bool(brief.original_brand) and brand == brief.original_brand.casefold() and bool(_words(product.get("product_name", "")) & _words(brief.original_name))


def _off_profile_conflict(product: dict, profile: Profile) -> bool:
    """What the database itself declares (allergen and trace tags, its vegan or vegetarian analysis), and the product's
    name: crowd-sourced ingredient lists can be wrong ('Wildflower Honey' listed as 'sugar'), the name rarely is."""
    from ingredient_checker.allergens import ANIMAL, MEAT, allergen_in, contains
    from ingredient_checker.intake import OFF_ALLERGEN_IDS
    declared = {OFF_ALLERGEN_IDS[t] for t in product.get("allergens_tags", []) + product.get("traces_tags", []) if t in OFF_ALLERGEN_IDS}
    analysis = set(product.get("ingredients_analysis_tags", []))
    name = product.get("product_name") or ""
    cats = set(product.get("categories_tags", []))
    # 'Oat yogurt' and 'almond milk' use dairy words for plant products: the name check skips products tagged or named as plant-based.
    plant = any("plant-based" in c or "vegan" in c for c in cats) or "en:vegan" in analysis or bool(_PLANT_NAME.search(name))
    if declared & set(profile.allergens) or (not plant and any(allergen_in(name, a) for a in profile.allergens)):
        return True
    # A dairy category is dairy unless the product is plant-based ('Skyr' with a garbled ingredient list).
    dairy = not plant and any(c in DAIRY_CATEGORIES or any(a in DAIRY_CATEGORIES for a in ancestors(c)) for c in cats)
    if dairy and (profile.vegan or "milk" in profile.allergens):
        return True
    # When the profile depends on it, an unknown vegan or vegetarian status means the product cannot be checked.
    if profile.vegan and ("en:non-vegan" in analysis or "en:vegan-status-unknown" in analysis or (not plant and contains(name, ANIMAL))):
        return True
    return bool(profile.vegetarian and ("en:non-vegetarian" in analysis or "en:vegetarian-status-unknown" in analysis or contains(name, MEAT)))


_PLANT_NAME = re.compile(r"\b(?:oat|almond|soy|soya|coconut|cashew|rice|pea|plant[- ]based|vegan|dairy[- ]free)\b", re.IGNORECASE)
_NUTRITION_PANEL = re.compile(r"\b(?:kcal|kj|energy|energie|nutrition|nährwerte|valeurs nutritionnelles|%\s*ri|per 100\s*g|serving size)\b", re.IGNORECASE)


def usable_list(names: list[str]) -> bool:
    """An ingredient list that is really a photographed nutrition panel, or mostly numbers, cannot be checked."""
    if not names or any(_NUTRITION_PANEL.search(n) for n in names):
        return False
    numeric = sum(1 for n in names if sum(ch.isdigit() for ch in n) > len(n) / 3)
    return numeric <= len(names) / 3


def find_candidates(brief: Brief, profile: Profile, deps, limit: int = 6, trace: Callable[[str], None] = lambda _: None) -> tuple[list[Candidate], list[str]]:
    """Search the original's category (widening up the tree if needed) and keep the options that pass a quick local check.
    Returns the candidates, best first, and the category tags searched."""
    seen, out, searched = {brief.original_code}, [], []
    for tag in [brief.category_tag] + brief.wider_tags:
        searched.append(tag)
        products = deps.off.category(tag, brief.country)
        trace(f"Recommendation search: {tag} ({brief.country or 'any country'}) -> {len(products)} products")
        for p in products:
            code = str(p.get("code") or "")
            if not code or code in seen or _same_line(p, brief) or _off_profile_conflict(p, profile):
                continue
            seen.add(code)
            ilist = _from_product(p, f"Open Food Facts barcode {code} ({p.get('product_name', 'unnamed')})")
            if not usable_list(ilist.label_names) or (ilist.notes and "no ingredient list" in ilist.notes[0]):
                continue  # never recommend something whose ingredients cannot be checked
            quick = score(flag_ingredients(ilist, profile, deps.matcher, deps.claims), ilist, researched=False)
            if gate(brief.original, quick, brief.already_healthy):
                continue
            out.append(Candidate(code, ilist.product_name or "unnamed", ilist.brand, tag, ilist, quick))
        if len(out) >= limit:
            break
    rank = lambda c: (c.quick.eu, GRADES.index(c.quick.nutriscore) if c.quick.nutriscore else 2.5, c.quick.nova or 2.5, len(c.ilist.label_names))
    return sorted(out, key=rank)[:limit], searched


@dataclass
class Option:
    code: str
    name: str
    brand: str
    category_tag: str
    score: Score
    removed: list[str]     # the original's flagged ingredients this option does not have
    remaining: list[str]   # flagged ingredients this option still has
    passed: bool
    reasons: list[str]     # why it failed, when it did


@dataclass
class Recommendations:
    brief: Brief
    options: list[Option]            # passed every gate, best first
    rejected: list[Option] = field(default_factory=list)
    searched: list[str] = field(default_factory=list)
    note: str = ""


def verify(brief: Brief, candidates: list[Candidate], profile: Profile, check_product, trace: Callable[[str], None] = lambda _: None) -> list[Option]:
    """Research each candidate in full (the same product check the original had) and apply every gate again."""
    def one(c: Candidate) -> Option:
        result = check_product(c.code)
        if isinstance(result, NeedsChoice) or result is None:
            return Option(c.code, c.name, c.brand, c.category_tag, c.quick, [], [], False, ["could not be checked"])
        s = score(result.findings, result.ingredients)
        reasons = gate(brief.original, s, brief.already_healthy)
        theirs = {n.casefold() for n in s.flagged}
        removed = [n for n in brief.original.flagged if n.casefold() not in theirs]
        trace(f"Recommendation check: {c.name} -> {'passes' if not reasons else '; '.join(reasons)}")
        return Option(c.code, c.name, c.brand, c.category_tag, s, removed, list(s.flagged), not reasons, reasons)

    with ThreadPoolExecutor(max_workers=MAX_VERIFIED) as pool:
        options = list(pool.map(one, candidates[:MAX_VERIFIED]))
    return sorted(options, key=lambda o: (not o.passed, o.score.flags, GRADES.index(o.score.nutriscore) if o.score.nutriscore else 2.5, o.score.nova or 2.5))


def option_dict(o: Option) -> dict:
    return {"code": o.code, "name": o.name, "brand": o.brand, "category": _label(o.category_tag), "nutriscore": o.score.nutriscore,
            "nova": o.score.nova, "flagged_ingredients": list(o.score.flagged), "removed_vs_original": o.removed,
            "fits_profile": o.score.profile == 0, "passed_all_checks": o.passed, "why_not": o.reasons}


def brief_dict(b: Brief) -> dict:
    return {"category": b.category_label, "category_tag": b.category_tag, "original": b.original_name,
            "original_flagged_ingredients": list(b.original.flagged), "original_nutriscore": b.original.nutriscore,
            "original_nova": b.original.nova, "already_healthy": b.already_healthy, "must_fit": b.profile_summary,
            "rule": ("as healthy as the original (it is already healthy)" if b.already_healthy
                     else "fewer flagged ingredients than the original, or as few with a better Nutri-Score or NOVA group")}
