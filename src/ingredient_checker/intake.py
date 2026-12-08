"""Intake: whatever the user gives us becomes one clean IngredientList."""
import re
from dataclasses import dataclass
from typing import Protocol

from ingredient_checker.llm import LLM, LabelReading, RecipeIngredients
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
    """GS1 check digit, so a misread photo is caught instead of looked up."""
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


def split_ingredients(text: str) -> list[str]:
    text = _PREFIX.sub("", text)
    text = _STOP.sub("", text)
    text = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", text)  # percentages, including decimal commas
    text = re.sub(r"[()\[\]{}]", ",", text)           # nested lists become flat items
    parts = (_CONTAINS.sub("", _CLASS_PREFIX.sub("", p.strip(" .;:\n\t"))) for p in re.split(r"[,;]|\.\s", text))  # a full stop ends an item too
    return [p for p in parts if p and not _CLAIM.match(p) and not _CLASS_ONLY.match(p)]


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
            "Keep E-numbers as they are.", chr(10).join(names), RecipeIngredients).ingredients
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
        category_tags=product.get("categories_tags", []),
        notes=notes,
    )


def _by_barcode(barcode: str, off: OpenFoodFactsLike, llm: LLM | None = None) -> IngredientList:
    product = off.product(barcode)
    if not product:
        raise LookupError(f"Barcode {barcode} is not in Open Food Facts. Please paste the ingredient list or send a photo of the label.")
    return _from_product(product, f"Open Food Facts barcode {barcode} ({product.get('product_name', 'unnamed')})", _translator(llm) if llm else None)


def _by_name(query: str, off: OpenFoodFactsLike, llm: LLM | None = None) -> IngredientList | NeedsChoice:
    hits = [h for h in off.search(query, 5) if h.get("code")]
    if not hits:
        raise LookupError(f"No product found for '{query}'. Please paste the ingredient list or send a photo.")
    exact = [h for h in hits if h.get("product_name", "").casefold() == query.casefold()]
    chosen = exact[0] if len(exact) == 1 else hits[0] if len(hits) == 1 else None
    if chosen is None:
        return NeedsChoice([{"code": h["code"], "product_name": h.get("product_name", "")} for h in hits[:3]])
    result = _by_barcode(chosen["code"], off, llm)
    result.source = f"Open Food Facts, matched by name '{query}' to {chosen.get('product_name')} (barcode {chosen['code']})"
    return result


_RECIPE = re.compile(r"\b\d+\s?(?:g|kg|ml|l|cups?|tbsp|tsp|oz|lb|cloves?)\b", re.IGNORECASE)


def resolve(text: str | None, *, off: OpenFoodFactsLike, llm: LLM, image: bytes | None = None, mode: str = "auto") -> IngredientList | NeedsChoice:
    """Resolve a barcode, product name, pasted list, recipe, or photo into an IngredientList."""
    if image is not None:
        reading = llm.structured(
            "Read this food or drink product photo. Return the barcode digits if a barcode is visible, "
            "the ingredient list text if a label is visible, and the product name and brand if you can see them. "
            "Use null for anything you cannot read. Never guess digits.",
            "What does this photo show?", LabelReading, image=image)
        if reading.barcode and valid_barcode(reading.barcode):
            result = _by_barcode(reading.barcode, off, llm)
            result.source = "photo: barcode read, " + result.source
            return result
        if reading.ingredients_text:
            return IngredientList("photo: label text read by the vision model", split_ingredients(reading.ingredients_text), reading.product_name)
        if reading.product_name:
            return _by_name(reading.product_name, off, llm)
        raise LookupError("I could not read a barcode, label, or product name in that photo. Try a clearer photo, or paste the ingredients.")

    text = (text or "").strip()
    if not text:
        raise LookupError("Nothing to check. Send a barcode, product name, ingredient list, recipe, or photo.")
    if valid_barcode(text):
        return _by_barcode(text, off, llm)
    if re.fullmatch(r"\d{8,14}", text):
        raise LookupError(f"{text} does not look like a valid barcode (the check digit fails). Please re-type it or send a photo.")
    if mode == "recipe" or (mode == "auto" and (len(_RECIPE.findall(text)) >= 2 or text.count("\n") >= 3)):
        out = llm.structured("Extract the ingredients from this recipe as plain ingredient names, without quantities or preparation words.", text, RecipeIngredients)
        return IngredientList("recipe, split by the model", out.ingredients)
    if _PREFIX.match(text) or "," in text or ";" in text:
        return IngredientList("pasted list", split_ingredients(text))
    return _by_name(text, off, llm)
