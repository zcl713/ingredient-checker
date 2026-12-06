"""Build data/ingredients.sqlite, the local lookup tables.

Sources (all public, no key needed):
- Open Food Facts additives taxonomy (ODbL): per E-number, the EFSA evaluation title, the DOI of the
  EFSA opinion, the acceptable daily intake, and vegan status. Used for entity matching.
- EU DG SANTE data platform (api.datalake.sante.service.ec.europa.eu): the Union list of food additives
  (Reg. 1333/2008), the register of authorised health claims, and the 14 allergens (Reg. 1169/2011).

Run once:  python scripts/build_taxonomy.py
"""
import json
import re
import sqlite3
import urllib.request
from collections import defaultdict
from pathlib import Path

URL = "https://static.openfoodfacts.org/data/taxonomies/additives.json"
EU = "https://api.datalake.sante.service.ec.europa.eu"
OUT = Path(__file__).resolve().parents[1] / "data" / "ingredients.sqlite"
LANGS = ("en", "fr", "de", "es", "it", "nl", "pt")

# Colour Index (INCI) names printed on cosmetics for the same pigments. Source: the
# Colour Index International; each pair is the same substance as the E-number.
CI_ALIASES = {
    "en:e171": ["CI 77891"], "en:e102": ["CI 19140"], "en:e110": ["CI 15985"],
    "en:e129": ["CI 16035"], "en:e133": ["CI 42090"], "en:e120": ["CI 75470", "cochineal", "carmine"],
    "en:e100": ["CI 75300"], "en:e172": ["CI 77491", "CI 77492", "CI 77499"],
}


def first(prop: dict | None) -> str | None:
    return (prop or {}).get("en")


def fetch_lines(path: str) -> list[dict]:
    req = urllib.request.Request(f"{EU}{path}", headers={"User-Agent": "IngredientChecker/0.1 (student project)"})
    text = urllib.request.urlopen(req, timeout=180).read().decode("utf-8")
    if text.lstrip().startswith("{") and '"value"' in text[:20]:
        return json.loads(text)["value"]
    return [json.loads(line) for line in text.splitlines() if line.strip()]  # the download endpoints return JSON lines


def expand_codes(raw: str) -> list[str]:
    """'E 249 - 250' covers E249 and E250; 'E 951' is one code; 'Group II' is skipped."""
    raw = raw.strip()
    m = re.fullmatch(r"E\s?(\d+)\s*-\s*(\d+)", raw)
    if m:
        return [f"E{n}" for n in range(int(m.group(1)), int(m.group(2)) + 1)]
    if re.fullmatch(r"E\s?\d+\s?[A-Za-z]*", raw):
        return [re.sub(r"\s+", "", raw).upper()]
    return []


def strip_html(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", text or "")).strip()


def build_eu_tables(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE eu_additive_uses (e_number TEXT PRIMARY KEY, name TEXT, food_categories INTEGER,
            with_max_level INTEGER, quantum_satis INTEGER, fip_url TEXT, legislation TEXT);
        CREATE TABLE health_claims (substance TEXT, claim TEXT, claim_type TEXT, condition_of_use TEXT, fip_url TEXT);
        CREATE TABLE eu_allergens (name TEXT, conditions TEXT);
    """)
    agg = defaultdict(lambda: {"cats": set(), "ml": 0, "qs": 0, "name": "", "url": ""})
    for r in fetch_lines("/food-additives/download?format=json&api-version=v2.0"):
        for code in expand_codes(r.get("additive_e_code") or ""):
            a = agg[code]
            a["name"] = a["name"] or strip_html(r.get("additive_name"))
            a["url"] = a["url"] or r.get("fip_url") or ""
            if r.get("food_category"):
                a["cats"].add(r["food_category"])
            a["ml"] += r.get("restriction_type") == "ML"
            a["qs"] += r.get("restriction_type") == "quantum satis"
    db.executemany("INSERT INTO eu_additive_uses VALUES (?,?,?,?,?,?,?)", [
        (c, a["name"], len(a["cats"]), a["ml"], a["qs"], a["url"], "Regulation (EC) No 1333/2008, Annex II") for c, a in agg.items()])
    claims = [r for r in fetch_lines("/health-claims/download-eu-register?format=json&api-version=v2.0") if r.get("claim_status") == "Authorised"]
    db.executemany("INSERT INTO health_claims VALUES (?,?,?,?,?)", [
        (strip_html(r.get("nutrient_subst_food_no_html") or r.get("nutrient_subst_food")), strip_html(r.get("claim")),
         r.get("claim_type"), strip_html(r.get("condition_of_use"))[:400], r.get("fip_url")) for r in claims])
    allergens = {}
    for r in fetch_lines("/food-allergens/details?format=json&api-version=v1.0"):
        allergens.setdefault(strip_html(r["ALLERGEN_NAME"]), strip_html(r.get("CONDITIONS_OF_USE"))[:300])
    db.executemany("INSERT INTO eu_allergens VALUES (?,?)", list(allergens.items()))
    print(f"EU tables: {len(agg)} additive codes, {len(claims)} authorised health claims, {len(allergens)} allergens")


def main() -> None:
    req = urllib.request.Request(URL, headers={"User-Agent": "IngredientChecker/0.1 (student project)"})
    taxonomy = json.load(urllib.request.urlopen(req, timeout=60))
    OUT.parent.mkdir(exist_ok=True)
    OUT.unlink(missing_ok=True)
    db = sqlite3.connect(OUT)
    db.executescript("""
        CREATE TABLE additives (id TEXT PRIMARY KEY, e_number TEXT, name TEXT, additive_class TEXT,
            vegan TEXT, vegetarian TEXT, efsa_title TEXT, efsa_doi_url TEXT, adi_mg_per_kg_bw TEXT,
            overexposure_risk TEXT);
        CREATE TABLE aliases (alias TEXT, additive_id TEXT);
        CREATE INDEX aliases_alias ON aliases(alias);
    """)
    for tag, rec in taxonomy.items():
        names = rec.get("name", {})
        e_number = tag.split(":")[1].upper()  # the "xx" display name is sometimes "E202 - 1K202"
        pretty = re.sub(r"^E\s?\d+\w*\s*[-–]\s*", "", names.get("en", ""))
        db.execute("INSERT INTO additives VALUES (?,?,?,?,?,?,?,?,?,?)", (
            tag, e_number, pretty or e_number, first(rec.get("additives_classes")),
            first(rec.get("vegan")), first(rec.get("vegetarian")), first(rec.get("efsa_evaluation")),
            first(rec.get("efsa_evaluation_url")), first(rec.get("efsa_evaluation_adi")),
            first(rec.get("efsa_evaluation_overexposure_risk")),
        ))
        aliases = {e_number}
        for lang in LANGS:
            n = re.sub(r"^E\s?\d+\w*\s*[-–]\s*", "", names.get(lang, ""))
            if n:
                aliases.add(n)
        aliases.update(CI_ALIASES.get(tag, []))
        db.executemany("INSERT INTO aliases VALUES (?,?)", [(a, tag) for a in aliases])
    build_eu_tables(db)
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM additives").fetchone()[0]
    print(f"wrote {OUT} with {count} additives")


if __name__ == "__main__":
    main()
