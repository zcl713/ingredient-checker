"""Map messy Label names onto one official Ingredient record."""
import difflib
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Ingredient:
    id: str
    name: str
    props: dict = field(default_factory=dict, compare=False, hash=False)


def _key(name: str) -> str:
    """Case, spacing and punctuation never change which ingredient a name means."""
    return re.sub(r"[^0-9a-z]", "", name.casefold())


class Matcher:
    def __init__(self, by_name: dict[str, Ingredient]):
        self._by_name = by_name

    @classmethod
    def from_records(cls, records: list[dict]) -> "Matcher":
        by_name = {}
        for rec in records:
            ingredient = Ingredient(id=rec["id"], name=rec["names"][0], props=rec.get("props", {}))
            for name in rec["names"]:
                by_name[_key(name)] = ingredient
        return cls(by_name)

    def match(self, label_name: str) -> Ingredient | None:
        key = _key(label_name)
        if key in self._by_name:
            return self._by_name[key]
        # A typo is close to one known name. Short keys such as E-numbers are never fuzzy:
        # E172 is one character from E171 but a different ingredient.
        if len(key) < 8:
            return None
        close = difflib.get_close_matches(key, self._by_name, n=1, cutoff=0.9)
        if close:
            return self._by_name[close[0]]
        # "sunset yellow" for "Sunset yellow FCF": a long enough prefix of exactly one ingredient's name
        starts = {self._by_name[k].id: self._by_name[k] for k in self._by_name if k.startswith(key)}
        return next(iter(starts.values())) if len(starts) == 1 else None


DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "ingredients.sqlite"


def load_matcher(db_path: Path = DEFAULT_DB) -> Matcher:
    """Build a Matcher from the local lookup table made by scripts/build_taxonomy.py."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    records = {}
    for row in db.execute("SELECT * FROM additives"):
        records[row["id"]] = {"id": row["id"], "names": [row["name"]], "props": dict(row)}
    for alias, additive_id in db.execute("SELECT alias, additive_id FROM aliases"):
        records[additive_id]["names"].append(alias)
    db.close()
    return Matcher.from_records(list(records.values()))
