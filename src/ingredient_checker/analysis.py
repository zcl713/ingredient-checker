"""Flag each ingredient against the Profile and what the local EU tables already say."""
from ingredient_checker.allergens import (
    ANIMAL, MEAT, SEED_OILS, SOURCE as EU_ALLERGEN_LAW, SULPHITE_ADDITIVES, allergen_in, contains,
)
from ingredient_checker.matching import Matcher
from ingredient_checker.models import Flag, IngredientFinding, IngredientList, Profile

# Regulatory facts the OFF taxonomy does not carry.
EU_BANNED = {"en:e171": "Commission Regulation (EU) 2022/63 (titanium dioxide no longer authorised as a food additive)"}
OFF_SOURCE = "Open Food Facts additives taxonomy"


def _profile_flags(label: str, additive_id: str | None, props: dict, profile: Profile) -> list[Flag]:
    flags = []
    for allergen in profile.allergens:
        hit = allergen_in(label, allergen)
        if not hit and allergen == "sulphites" and additive_id in SULPHITE_ADDITIVES:
            hit = label
        if hit:
            flags.append(Flag("profile_conflict", 1, EU_ALLERGEN_LAW, f"EU allergen ({allergen}): matched '{hit}'"))
    if profile.vegan and (contains(label, ANIMAL) or props.get("vegan") == "no"):
        flags.append(Flag("profile_conflict", 0, OFF_SOURCE, "not vegan"))
    elif profile.vegetarian and (contains(label, MEAT) or props.get("vegetarian") == "no"):
        flags.append(Flag("profile_conflict", 0, OFF_SOURCE, "not vegetarian"))
    if profile.seed_oil_free and contains(label, SEED_OILS):
        note = "unspecified vegetable oil, may be a seed oil" if "vegetable" in label.casefold() or "végétale" in label.casefold() else "seed oil"
        flags.append(Flag("profile_conflict", 0, "Profile: seed-oil-free", note))
    return flags


def _eu_flags(additive_id: str | None, props: dict) -> list[Flag]:
    flags = []
    if additive_id in EU_BANNED:
        flags.append(Flag("eu_banned", 1, EU_BANNED[additive_id]))
    elif props.get("overexposure_risk") in ("en:yes", "en:high", "yes", "high"):
        flags.append(Flag("eu_concern", 1, props.get("efsa_doi_url") or OFF_SOURCE, "EFSA noted a risk of exceeding the intake limit"))
    return flags


def flag_ingredients(ilist: IngredientList, profile: Profile, matcher: Matcher) -> list[IngredientFinding]:
    findings = []
    for label in ilist.label_names:
        ingredient = matcher.match(label)
        aid = ingredient.id if ingredient else None
        props = ingredient.props if ingredient else {}
        flags = _eu_flags(aid, props) + _profile_flags(label, aid, props, profile)
        findings.append(IngredientFinding(label, aid, ingredient.name if ingredient else None, flags))
    # The database may declare allergens the (possibly incomplete) ingredient text lacks.
    covered = {f.note.split("(")[1].split(")")[0] for fd in findings for f in fd.flags if f.note.startswith("EU allergen (")}
    for allergen in profile.allergens:
        if allergen in ilist.allergens_declared and allergen not in covered:
            note = f"EU allergen ({allergen}): declared by the product database, not found in the ingredient text"
            findings.append(IngredientFinding(f"(declared allergen: {allergen})", flags=[Flag("profile_conflict", 1, EU_ALLERGEN_LAW, note)]))
    return findings
