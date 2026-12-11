"""Build data/category_parents.json from the Open Food Facts category taxonomy: each English category tag and its
English parent tags. The recommendation search uses it to widen a search one step up the category tree.

    python scripts/build_categories.py            # downloads the taxonomy (about 5 MB)
    python scripts/build_categories.py FILE.json  # uses a copy you already have
"""
import json
import sys
from pathlib import Path

import httpx

URL = "https://static.openfoodfacts.org/data/taxonomies/categories.json"
OUT = Path(__file__).resolve().parents[1] / "data" / "category_parents.json"


def main() -> None:
    if len(sys.argv) > 1:
        taxonomy = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        taxonomy = httpx.get(URL, headers={"User-Agent": "IngredientChecker/0.1 (student project)"}, timeout=120, follow_redirects=True).json()
    parents = {tag: [p for p in entry.get("parents", []) if p.startswith("en:")]
               for tag, entry in taxonomy.items() if tag.startswith("en:")}
    parents = {t: ps for t, ps in parents.items() if ps}
    OUT.write_text(json.dumps(parents, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"{len(parents)} categories with a parent -> {OUT}")


if __name__ == "__main__":
    main()
