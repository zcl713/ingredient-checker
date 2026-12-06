"""Build data/ingredients.sqlite, the local lookup table used for entity matching.

Source: the Open Food Facts additives taxonomy (ODbL). It carries, per E-number, the
EFSA evaluation title, the DOI of the EFSA opinion, the acceptable daily intake, and
vegan status. Run once:  python scripts/build_taxonomy.py
"""
import json
import re
import sqlite3
import urllib.request
from pathlib import Path

URL = "https://static.openfoodfacts.org/data/taxonomies/additives.json"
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
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM additives").fetchone()[0]
    print(f"wrote {OUT} with {count} additives")


if __name__ == "__main__":
    main()
