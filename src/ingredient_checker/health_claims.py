"""EU register of authorised nutrition and health claims: the source of EU-backed Benefit flags.

Only vitamins and minerals are matched: a label saying "pea protein" or "palm oil" must not pick up a
claim just because a word overlaps. Claims apply only to foods that meet the conditions of use, and the
Benefit's note says so.
"""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "ingredients.sqlite"

MINERALS = ["calcium", "iron", "zinc", "magnesium", "potassium", "iodine", "selenium", "copper", "manganese", "phosphorus", "chromium", "molybdenum", "fluoride"]
VITAMINS = ["vitamin a", "vitamin c", "vitamin d", "vitamin e", "vitamin k", "vitamin b6", "vitamin b12", "thiamin", "riboflavin", "niacin", "folate", "biotin", "pantothenic acid"]
# Chemical names that mean a vitamin on a label.
SYNONYMS = {"cholecalciferol": "vitamin d", "ergocalciferol": "vitamin d", "ascorbic acid": "vitamin c", "tocopherol": "vitamin e",
            "retinol": "vitamin a", "thiamine": "thiamin", "folic acid": "folate", "cyanocobalamin": "vitamin b12", "phylloquinone": "vitamin k",
            "pyridoxine": "vitamin b6", "nicotinamide": "niacin"}
# Salts used as preservatives, emulsifiers or the like: not a nutrient source.
NOT_A_NUTRIENT = re.compile(r"propionate|sorbate|benzoate|nitrite|nitrate|sulphite|sulfite|stearoyl|stearate|lactylate|phosphate", re.IGNORECASE)


@dataclass(frozen=True)
class HealthClaim:
    substance: str
    claim: str
    claim_type: str
    condition: str
    url: str


class HealthClaims:
    def __init__(self, claims: list[HealthClaim]):
        self._by_substance: dict[str, list[HealthClaim]] = {}
        for c in claims:
            self._by_substance.setdefault(c.substance.casefold(), []).append(c)

    @classmethod
    def load(cls, db_path: Path = DEFAULT_DB) -> "HealthClaims":
        db = sqlite3.connect(db_path)
        rows = db.execute("SELECT substance, claim, claim_type, condition_of_use, fip_url FROM health_claims").fetchall()
        db.close()
        return cls([HealthClaim(*r) for r in rows])

    def claims_for(self, label: str, limit: int = 2) -> list[HealthClaim]:
        text = label.casefold()
        if NOT_A_NUTRIENT.search(text):
            return []
        for chemical, vitamin in SYNONYMS.items():
            text = re.sub(rf"\b{re.escape(chemical)}\b", vitamin, text)
        text = re.sub(r"vitamin ([dek])\d\b", r"vitamin \1", text)  # vitamin D3 is vitamin D
        found = [t for t in VITAMINS + MINERALS if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text)]
        out = []
        for term in found:
            # general-function claims (Art. 13(1)) first: they are the established ones
            own = sorted(self._by_substance.get(term, []), key=lambda c: c.claim_type != "Art.13(1)")
            out += own
        return out[:limit]
