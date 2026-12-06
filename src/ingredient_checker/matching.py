"""Map messy Label names onto one official Ingredient record."""
import difflib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Ingredient:
    id: str
    name: str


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
            ingredient = Ingredient(id=rec["id"], name=rec["names"][0])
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
        return self._by_name[close[0]] if close else None
