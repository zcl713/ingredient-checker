"""Flag each ingredient against the Profile and what the local EU tables already say."""
from ingredient_checker.allergens import (
    ANIMAL, MEAT, SEED_OILS, SOURCE as EU_ALLERGEN_LAW, SULPHITE_ADDITIVES, allergen_in, contains,
)
from ingredient_checker.evidence import evidence_term
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.matching import Matcher
from ingredient_checker.models import Flag, IngredientFinding, IngredientList, Profile, unique_flags

# Regulatory facts the OFF taxonomy does not carry.
EU_BANNED = {"en:e171": "Commission Regulation (EU) 2022/63 (titanium dioxide no longer authorised as a food additive)"}
OFF_SOURCE = "Open Food Facts additives taxonomy"


_EFSA_CAFFEINE = "https://efsa.europa.eu/en/efsajournal/pub/4102"
_EFSA_VITAMIN_A = "https://pmc.ncbi.nlm.nih.gov/articles/PMC11154838/"
_ECDC_LISTERIA = "https://www.ecdc.europa.eu/en/listeriosis/facts"
_WHO_ALCOHOL = "https://www.epicentro.iss.it/alcol_fetale/pdf/WHO-EURO-2026-10632-50404-83131-eng.pdf"
CAFFEINE = ["caffeine", "coffee", "guarana", "matcha", "tea", "yerba mate", "kola nut", "cola nut"]
ALCOHOL = ["alcohol", "ethanol", "wine", "beer", "rum", "brandy", "whisky", "whiskey", "vodka", "liqueur", "sake", "cider"]
VITAMIN_A = ["liver", "retinol", "retinyl", "vitamin a"]
RAW_MILK = ["unpasteurised", "unpasteurized", "raw milk"]


def _pregnancy_flags(label: str) -> list[Flag]:
    """Only what an ingredient list can show, each tied to the EU body (or WHO for alcohol) that says it."""
    flags = []
    if hit := contains(label, CAFFEINE):
        flags.append(Flag("profile_conflict", 1, _EFSA_CAFFEINE, f"Caffeine source ({hit}). EFSA found that caffeine intakes up to 200 mg a day from all sources raise no safety concern for pregnant women."))
    if hit := contains(label, VITAMIN_A):
        extra = " and advises women who are pregnant to avoid liver products" if hit == "liver" else ""
        flags.append(Flag("profile_conflict", 1, _EFSA_VITAMIN_A, f"Preformed vitamin A source ({hit}). EFSA's 2024 opinion sets an upper intake level of 3000 µg a day for pregnant women{extra}."))
    if hit := contains(label, RAW_MILK):
        flags.append(Flag("profile_conflict", 1, _ECDC_LISTERIA, "Made with unpasteurised milk. ECDC lists unpasteurised milk among the foods linked to listeria infection, which can harm the foetus in pregnancy."))
    if (hit := contains(label, ALCOHOL)) and "vinegar" not in label.casefold():
        flags.append(Flag("profile_conflict", 0, _WHO_ALCOHOL, f"Alcohol source ({hit}). WHO Europe states there is no known safe amount of alcohol in pregnancy."))
    return flags


def _profile_flags(label: str, additive_id: str | None, props: dict, profile: Profile) -> list[Flag]:
    flags = []
    for allergen in profile.allergens:
        hit = allergen_in(label, allergen)
        if not hit and allergen == "sulphites" and additive_id in SULPHITE_ADDITIVES:
            hit = label
        if hit:
            flags.append(Flag("profile_conflict", 1, EU_ALLERGEN_LAW, f"EU allergen ({allergen}): matched '{hit}'"))
    if profile.vegan and (contains(label, ANIMAL) or props.get("vegan") == "no"):
        flags.append(Flag("profile_conflict", 0, OFF_SOURCE, "Not vegan."))
    elif profile.vegetarian and (contains(label, MEAT) or props.get("vegetarian") == "no"):
        flags.append(Flag("profile_conflict", 0, OFF_SOURCE, "Not vegetarian."))
    if profile.seed_oil_free and contains(label, SEED_OILS):
        note = "unspecified vegetable oil, may be a seed oil" if "vegetable" in label.casefold() or "végétale" in label.casefold() else "seed oil"
        flags.append(Flag("profile_conflict", 0, "Profile: seed-oil-free", note))
    if profile.pregnant:
        flags += _pregnancy_flags(label)
    return flags


def _eu_flags(additive_id: str | None, props: dict) -> list[Flag]:
    flags = []
    if additive_id in EU_BANNED:
        flags.append(Flag("eu_banned", 1, EU_BANNED[additive_id]))
    elif props.get("overexposure_risk") in ("en:yes", "en:high", "yes", "high"):
        flags.append(Flag("eu_concern", 1, props.get("efsa_doi_url") or OFF_SOURCE, "EFSA noted a risk of exceeding the intake limit"))
    return flags


def _union_list(props: dict) -> tuple[str, list[str]]:
    """What the EU's own list of authorised additives says. Information, not a concern."""
    if not props.get("eu_listed"):
        return "", []
    text = f"On the EU Union list of authorised additives (Reg. 1333/2008), approved in {props['eu_categories']} food categories"
    if props.get("eu_max_levels"):
        text += f", with maximum levels in {props['eu_max_levels']} uses"
    return text + ".", [props["eu_fip_url"]] if props.get("eu_fip_url") else []


def _benefits(label: str, claims: HealthClaims | None) -> tuple[list[Flag], str]:
    if claims is None:
        return [], ""
    found = claims.claims_for(label)
    flags = [Flag("benefit", 1, c.url, f"{c.claim} (EU-authorised claim; applies only to foods that meet its conditions of use)") for c in found]
    return flags, ("EU-authorised health claim: " + " ".join(c.claim for c in found)) if found else ""


def flag_ingredients(ilist: IngredientList, profile: Profile, matcher: Matcher, claims: HealthClaims | None = None) -> list[IngredientFinding]:
    findings = []
    for label in ilist.label_names:
        ingredient = matcher.match(evidence_term(label))  # 'organic soy lecithin' is matched as 'soy lecithin'; the label keeps 'organic'
        aid = ingredient.id if ingredient else None
        props = ingredient.props if ingredient else {}
        listing, sources = _union_list(props)
        benefit_flags, benefit_text = _benefits(label, claims)
        flags = unique_flags(_eu_flags(aid, props) + _profile_flags(label, aid, props, profile) + benefit_flags)
        summary = " ".join(t for t in (listing, benefit_text) if t)
        sources = sources + [f.source for f in benefit_flags]
        tier = 1 if (listing or benefit_flags) else None
        findings.append(IngredientFinding(label, aid, ingredient.name if ingredient else None, flags, summary, tier, sources))
    # The database may declare allergens the (possibly incomplete) ingredient text lacks.
    covered = {f.note.split("(")[1].split(")")[0] for fd in findings for f in fd.flags if f.note.startswith("EU allergen (")}
    for allergen in profile.allergens:
        if allergen in ilist.allergens_declared and allergen not in covered:
            note = f"EU allergen ({allergen}): declared by the product database, not found in the ingredient text"
            findings.append(IngredientFinding(f"(declared allergen: {allergen})", flags=[Flag("profile_conflict", 1, EU_ALLERGEN_LAW, note)]))
    return findings
