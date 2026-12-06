"""Check that every data source the agent depends on is reachable from this machine.

Prints PASS/FAIL per source with a short detail. Standard library only, so it runs
anywhere (your laptop, or Cloud Run) before the app's dependencies are installed.

    python scripts/check_sources.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "IngredientChecker/0.1 (student project)"
TIMEOUT = 30


def get(url: str, headers: dict | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def get_json(url: str) -> dict:
    status, body = get(url)
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    return json.loads(body)


# Each check returns a short detail string, or raises to fail.

def off_barcode():
    d = get_json("https://world.openfoodfacts.org/api/v2/product/3017620422003"
                 "?fields=code,product_name,ingredients_text,allergens_tags")
    p = d["product"]
    assert p.get("ingredients_text"), "no ingredients_text"
    return f"{p.get('product_name')!r}, {len(p['ingredients_text'])} chars of ingredients"


def off_category_search():
    d = get_json("https://world.openfoodfacts.org/api/v2/search"
                 "?categories_tags_en=chocolates&page_size=2&fields=code,product_name")
    assert d["products"], "no products"
    return f"{d['count']} products in category"


def off_text_search():
    # search-a-licious: the free-text search the v2 API lacks
    d = get_json("https://search.openfoodfacts.org/search?q=nutella&page_size=2&fields=code,product_name")
    hits = d.get("hits", [])
    assert hits, "no hits"
    return f"{len(hits)} hits, first {hits[0].get('product_name')!r}"


def off_additives_taxonomy():
    status, body = get("https://static.openfoodfacts.org/data/taxonomies/additives.json")
    assert status == 200, f"HTTP {status}"
    d = json.loads(body)
    assert "en:e171" in d, "en:e171 missing"
    return f"{len(d)} additives, E171 present"


def obf_search():
    d = get_json("https://world.openbeautyfacts.org/api/v2/search?page_size=1&fields=code,product_name,ingredients_text")
    return f"{d['count']} cosmetic products"


def pubmed():
    term = urllib.parse.quote("seed oils AND (systematic[sb] OR meta-analysis[pt])")
    d = get_json(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmode=json&retmax=3&term={term}")
    r = d["esearchresult"]
    assert r["idlist"], "no PMIDs"
    return f"{r['count']} reviews, e.g. PMID {r['idlist'][0]}"


def europepmc_search():
    q = urllib.parse.quote('"titanium dioxide" AND JOURNAL:"EFSA J" AND OPEN_ACCESS:y')
    d = get_json(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={q}&format=json&pageSize=3&resultType=lite")
    hits = d["resultList"]["result"]
    assert hits, "no EFSA opinions found"
    return f"{d['hitCount']} hits, first {hits[0].get('title', '')[:60]!r}"


def europepmc_fulltext():
    status, body = get("https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8101360/fullTextXML")
    assert status == 200, f"HTTP {status}"
    return f"{len(body) // 1024} KB of JATS XML (EFSA E171 opinion)"


def eu_food_allergens():
    # The EU data platform needs no key or sign-up.
    d = get_json("https://api.datalake.sante.service.ec.europa.eu/food-allergens/details?format=json&api-version=v1.0")
    return f"{len(d['value'])} rows (Annex II of Reg. 1169/2011)"


def eu_health_claims():
    status, body = get("https://api.datalake.sante.service.ec.europa.eu/health-claims/download-eu-register?format=json&api-version=v2.0")
    assert status == 200, f"HTTP {status}"
    return f"{len(body) // 1024} KB, {body.count(b'Authorised')} 'Authorised' mentions"


def zenodo_openfoodtox():
    d = get_json("https://zenodo.org/api/records/19388272")
    files = [f["key"] for f in d.get("files", [])]
    return f"{d['metadata']['title']!r}, {len(files)} files"


def wikidata():
    d = get_json("https://www.wikidata.org/w/api.php?action=wbsearchentities&search=titanium%20dioxide&language=en&format=json&limit=1")
    assert d.get("search"), "no result"
    return d["search"][0]["id"]


CHECKS = [
    ("Open Food Facts: barcode lookup", off_barcode, True),
    ("Open Food Facts: category search (alternatives)", off_category_search, True),
    ("Open Food Facts: text search (search-a-licious)", off_text_search, True),
    ("Open Food Facts: additives taxonomy (E-numbers)", off_additives_taxonomy, True),
    ("Open Beauty Facts: search", obf_search, False),
    ("PubMed E-utilities", pubmed, True),
    ("Europe PMC: EFSA opinion search", europepmc_search, True),
    ("Europe PMC: EFSA opinion full text", europepmc_fulltext, True),
    ("Zenodo: OpenFoodTox record", zenodo_openfoodtox, False),
    ("Wikidata: entity search", wikidata, False),
    ("EU data platform: food allergens", eu_food_allergens, True),
    ("EU data platform: health claims register", eu_health_claims, True),
]


def main() -> int:
    required_failed = 0
    for name, fn, required in CHECKS:
        t = time.time()
        try:
            detail = fn()
            status = "PASS"
        except Exception as e:  # noqa: BLE001 - report any failure, keep going
            detail, status = f"{type(e).__name__}: {e}", "FAIL"
            if required:
                required_failed += 1
        tag = "" if required else " (optional)"
        print(f"[{status}] {name}{tag} - {detail} [{time.time() - t:.1f}s]")
        time.sleep(0.4)  # stay well under the hosts' rate limits
    print(f"\n{required_failed} required source(s) failed")
    return 1 if required_failed else 0


if __name__ == "__main__":
    sys.exit(main())
