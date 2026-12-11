"""Intake: whatever the user gives us becomes one clean IngredientList."""
import re
from dataclasses import dataclass
from typing import Protocol

from ingredient_checker.llm import LLM, IngredientNames
from ingredient_checker.models import IngredientList

OFF_ALLERGEN_IDS = {
    "en:gluten": "gluten", "en:crustaceans": "crustaceans", "en:eggs": "eggs", "en:fish": "fish",
    "en:peanuts": "peanuts", "en:soybeans": "soy", "en:milk": "milk", "en:nuts": "nuts",
    "en:celery": "celery", "en:mustard": "mustard", "en:sesame-seeds": "sesame",
    "en:sulphur-dioxide-and-sulphites": "sulphites", "en:lupin": "lupin", "en:molluscs": "molluscs",
}


class OpenFoodFactsLike(Protocol):
    def product(self, barcode: str) -> dict | None: ...
    def search(self, query: str, n: int = 5) -> list[dict]: ...


@dataclass
class NeedsChoice:
    """The name matched several products, so the user picks one."""
    options: list[dict]  # {"code", "product_name"}


def valid_barcode(text: str) -> bool:
    """GS1 check digit, so a mistyped barcode is caught instead of looked up."""
    if not re.fullmatch(r"\d{8}|\d{12,14}", text):
        return False
    digits = [int(c) for c in text]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


_STOP = re.compile(r"\b(may contain|contains traces|traces of|peut contenir|traces d'|kann spuren)\b.*$", re.IGNORECASE | re.DOTALL)
_CLAIM = re.compile(r"^(sans|without|free from|gluten[- ]free|vegan|vegetarian|sin|ohne)\b", re.IGNORECASE)  # label claims, not ingredients
_PREFIX = re.compile(r"^\s*(ingredients?|ingrédients?|zutaten|ingredientes)\s*:\s*", re.IGNORECASE)
_CONTAINS = re.compile(r"^(?:contains|contient|contiene|enth[äa]lt)\s*:?\s+(?=\S)", re.IGNORECASE)  # "Contains caffeine" is the ingredient caffeine
LANGUAGES = {"en": "English", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian", "nl": "Dutch", "pt": "Portuguese", "pl": "Polish",
             "sv": "Swedish", "da": "Danish", "fi": "Finnish", "nb": "Norwegian", "no": "Norwegian", "cs": "Czech", "ro": "Romanian", "el": "Greek",
             "hu": "Hungarian", "tr": "Turkish", "ca": "Catalan", "ru": "Russian", "ar": "Arabic", "ja": "Japanese", "zh": "Chinese"}


# "colour: caramel E150d" and "acidity regulator (E330)" name a function, not an ingredient; the substance after it is the ingredient.
_CLASS = (r"colou?rs?|colou?rings?|acids?|acidity regulators?|emulsifiers?|sweeteners?|preservatives?|antioxidants?|stabili[sz]ers?|"
          r"thickeners?|raising agents?|flavou?rings?|flavour enhancers?|gelling agents?|humectants?|anti-?caking agents?|firming agents?")
_CLASS_PREFIX = re.compile(rf"^(?:{_CLASS})\s*:\s*", re.IGNORECASE)
# Alone, these are only headers ("colour (caramel)"). "flavouring" and "sweetener" can be real ingredients, so they stay.
_CLASS_ONLY = re.compile(r"^(?:colou?rs?|colou?rings?|acids?|acidity regulators?|emulsifiers?|preservatives?|antioxidants?|stabili[sz]ers?|"
                         r"thickeners?|raising agents?|gelling agents?|humectants?|firming agents?|acidulants?)$", re.IGNORECASE)


# Processing words and stray letters that parentheses leave behind: "cocoa (dutched)", "vitamins (A, C, E)".
DESCRIPTORS = {"dutched", "alkalized", "alkalised", "roasted", "toasted", "ground", "unbleached", "bleached", "enriched", "fortified", "refined",
               "unrefined", "organic", "non-gmo", "raw", "dried", "powdered"}
_LETTERS = re.compile(r"[A-K](?:\s*(?:,|and|&)\s*[A-K])*", re.IGNORECASE)
_EGG_MODIFIERS = {"whole", "fresh", "dried", "dry", "powdered", "liquid", "pasteurized", "pasteurised"}


def _tidy(parts: list[str]) -> list[str]:
    out, vitamins = [], False
    for p in parts:
        if p.lstrip().startswith(("*", "†")):
            continue  # the footnote itself: '*Organic ingredients'
        p = re.sub(r"\s+", " ", p.replace("*", "").replace("†", "")).strip()  # footnote marks: 'sugar*', 'cocoa†'
        if not p:
            continue
        if re.fullmatch(r"vitamins?", p, re.IGNORECASE):
            vitamins = True  # "vitamins (A, C, E)": the letters that follow are the vitamins
            continue
        first = re.fullmatch(r"vitamins?\s+([A-K])", p, re.IGNORECASE)
        if first:
            out.append(f"Vitamin {first.group(1).upper()}")
            vitamins = True  # "vitamins A, C and E": the letters that follow are vitamins too
            continue
        if _LETTERS.fullmatch(p):
            if vitamins:
                out += [f"Vitamin {x.upper()}" for x in re.split(r"\s*(?:,|and|&)\s*", p, flags=re.IGNORECASE)]
            continue  # a lone letter says nothing on its own
        vitamins = False
        if p.casefold() not in DESCRIPTORS:
            out.append(p)
    return out


def _merge_eggs(parts: list[str]) -> list[str]:
    """Egg whites and whole eggs are one ingredient to a shopper, so they get one row."""
    def is_egg(p):
        words = [w for w in p.casefold().split() if w not in _EGG_MODIFIERS]
        return bool(re.fullmatch(r"eggs?( (whites?|yolks?))?", " ".join(words)))
    eggs = [i for i, p in enumerate(parts) if is_egg(p)]
    if len(eggs) < 2:
        return parts
    return [("eggs" if i == eggs[0] else p) for i, p in enumerate(parts) if i not in eggs[1:]]


def split_ingredients(text: str) -> list[str]:
    text = _PREFIX.sub("", text)
    text = _STOP.sub("", text)
    text = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", text)  # percentages, including decimal commas
    text = re.sub(r"[()\[\]{}]", ",", text)           # nested lists become flat items
    text = re.sub(r"\b([A-Za-z])\.\s+(?=[A-Za-z])", "\\1.\u00a7", text)  # "S. thermophilus" is one name: mark the gap so it does not split
    parts = (_CONTAINS.sub("", _CLASS_PREFIX.sub("", p.strip(" .;:\n\t"))).replace("\u00a7", " ") for p in re.split(r"[,;]|\.\s", text))  # a full stop ends an item too
    return _merge_eggs(_tidy([p for p in parts if p and not _CLAIM.match(p) and not _CLASS_ONLY.match(p)]))


def _best_text(product: dict) -> tuple[str, str, list[str]]:
    """Open Food Facts text is crowd-sourced and can be truncated in one language only."""
    notes = []
    texts = {k[len("ingredients_text_"):]: v for k, v in product.items()
             if k.startswith("ingredients_text_") and isinstance(v, str) and v.strip() and "allergens" not in k}
    if product.get("ingredients_text"):
        texts.setdefault(product.get("lang", "en"), product["ingredients_text"])
    if not texts:
        return "", "", ["The database has no ingredient list for this product."]
    english = texts.get("en", "")
    best_lang = max(texts, key=lambda k: len(split_ingredients(texts[k])))
    if best_lang != "en" and len(split_ingredients(texts[best_lang])) > len(split_ingredients(english)):
        notes.append(f"The English ingredient list looks incomplete ({len(split_ingredients(english))} items); used the {LANGUAGES.get(best_lang, best_lang)} list ({len(split_ingredients(texts[best_lang]))} items).")
    else:
        best_lang = "en" if english else best_lang
    return texts[best_lang], best_lang, notes


def _translator(llm: LLM):
    def translate(names: list[str]) -> list[str]:
        out = llm.structured(
            "Translate these food ingredient names to English, one output item per input item, same order. "
            "Keep E-numbers as they are.", chr(10).join(names), IngredientNames).ingredients
        return out if len(out) == len(names) else names  # never lose items to a bad translation
    return translate


def _from_product(product: dict, source: str, translate=None) -> IngredientList:
    text, lang, notes = _best_text(product)
    names = split_ingredients(text)
    if lang != "en" and translate and names:
        names = [n for n in translate(names) if not _CLASS_ONLY.match(n)]  # a translated header such as 'Colour' is not an ingredient
        notes = notes + [f"Ingredient names were translated from {LANGUAGES.get(lang, lang)} to English."]
    return IngredientList(
        source=source,
        label_names=names,
        product_name=product.get("product_name"),
        allergens_declared=[OFF_ALLERGEN_IDS[t] for t in product.get("allergens_tags", []) if t in OFF_ALLERGEN_IDS],
        notes=notes,
        **product_facts(product),
    )


def product_facts(product: dict) -> dict:
    """Category, country, brand and scores as Open Food Facts gives them; missing values stay empty."""
    grade = str(product.get("nutriscore_grade") or "").lower()
    try:
        nova = int(product.get("nova_group")) if product.get("nova_group") not in (None, "") else None
    except (TypeError, ValueError):
        nova = None
    return {"code": product.get("code") or None, "brand": (product.get("brands") or "").split(",")[0].strip(),
            "categories": [t for t in product.get("categories_tags", []) if isinstance(t, str)],
            "countries": [t for t in product.get("countries_tags", []) if isinstance(t, str)],
            "nutriscore": grade if grade in ("a", "b", "c", "d", "e") else None, "nova": nova if nova in (1, 2, 3, 4) else None}


def _by_barcode(barcode: str, off: OpenFoodFactsLike, llm: LLM | None = None) -> IngredientList:
    product = off.product(barcode)
    if not product:
        raise LookupError(f"Barcode {barcode} is not in Open Food Facts. Please try the product name or paste the ingredient list.")
    result = _from_product(product, f"Open Food Facts barcode {barcode} ({product.get('product_name', 'unnamed')})", _translator(llm) if llm else None)
    result.code = result.code or barcode
    return result


def _by_name(query: str, off: OpenFoodFactsLike, llm: LLM | None = None) -> IngredientList | NeedsChoice:
    hits = [h for h in off.search(query, 5) if h.get("code")]
    if not hits:
        raise LookupError(f"No product found for '{query}'. Please try another name, a barcode, or paste the ingredient list.")
    exact = [h for h in hits if h.get("product_name", "").casefold() == query.casefold()]
    chosen = exact[0] if len(exact) == 1 else hits[0] if len(hits) == 1 else None
    if chosen is None:
        return NeedsChoice([{"code": h["code"], "product_name": h.get("product_name", "")} for h in hits[:3]])
    result = _by_barcode(chosen["code"], off, llm)
    result.source = f"Open Food Facts, matched by name '{query}' to {chosen.get('product_name')} (barcode {chosen['code']})"
    return result


def resolve(text: str | None, *, off: OpenFoodFactsLike, llm: LLM) -> IngredientList | NeedsChoice:
    """Resolve a barcode, a product name or a pasted ingredient list into an IngredientList."""
    text = (text or "").strip()
    if not text:
        raise LookupError("Nothing to check. Send a barcode, a product name or an ingredient list.")
    if valid_barcode(text):
        return _by_barcode(text, off, llm)
    if re.fullmatch(r"\d{8,14}", text):
        raise LookupError(f"{text} does not look like a valid barcode (the check digit fails). Please re-type it.")
    if _PREFIX.match(text) or "," in text or ";" in text:
        return IngredientList("pasted list", split_ingredients(text))
    return _by_name(text, off, llm)
