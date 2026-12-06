"""The 14 EU allergens (Regulation (EU) 1169/2011, Annex II), hard-coded, plus the
other Profile keyword lists. Keywords are matched as whole words, in a few languages
because Open Food Facts label text is often not English."""
import re

SOURCE = "Regulation (EU) 1169/2011, Annex II"

EU_ALLERGENS: dict[str, list[str]] = {
    "gluten": ["wheat", "rye", "barley", "oats", "spelt", "kamut", "gluten", "semolina", "blé", "seigle", "orge", "avoine", "weizen", "gerste", "roggen", "trigo", "cebada", "grano"],
    "crustaceans": ["crustacean", "shrimp", "prawn", "crab", "lobster", "crevette", "crabe", "homard", "garnele"],
    "eggs": ["egg", "eggs", "albumen", "albumin", "oeuf", "oeufs", "œuf", "œufs", "ei", "eier", "huevo"],
    "fish": ["fish", "anchovy", "anchovies", "cod", "salmon", "tuna", "poisson", "fisch", "pescado", "isinglass"],
    "peanuts": ["peanut", "peanuts", "groundnut", "arachide", "arachides", "erdnuss", "cacahuete"],
    "soy": ["soy", "soya", "soybean", "soybeans", "soja", "sojabohne"],
    "milk": ["milk", "whey", "casein", "caseinate", "lactose", "butter", "cream", "cheese", "yogurt", "yoghurt", "lait", "lactoserum", "lactosérum", "beurre", "crème", "fromage", "milch", "molke", "leche", "latte"],
    "nuts": ["hazelnut", "hazelnuts", "almond", "almonds", "walnut", "walnuts", "cashew", "cashews", "pecan", "pecans", "pistachio", "pistachios", "macadamia", "brazil nut", "brazil nuts", "noisette", "noisettes", "amande", "amandes", "noix", "haselnuss", "haselnüsse", "mandel", "avellana", "nocciola"],
    "celery": ["celery", "celeriac", "céleri", "sellerie", "apio"],
    "mustard": ["mustard", "moutarde", "senf", "mostaza"],
    "sesame": ["sesame", "sésame", "sesam", "sésamo"],
    "sulphites": ["sulphite", "sulphites", "sulfite", "sulfites", "sulphur dioxide", "sulfur dioxide", "metabisulphite", "metabisulfite", "sulfites"],
    "lupin": ["lupin", "lupine", "lupins"],
    "molluscs": ["mollusc", "molluscs", "mollusk", "squid", "oyster", "mussel", "snail", "calamar", "moule", "huître"],
}
SULPHITE_ADDITIVES = {f"en:e{n}" for n in range(220, 229)}  # E220-E228

# An EU "nuts" label means tree nuts. These phrases contain a nut word but are not tree nuts.
NOT_ALLERGENS = {"nuts": ["coconut", "noix de coco", "nutmeg", "noix de muscade", "water chestnut", "nut-free"], "milk": ["coconut milk", "lait de coco", "almond milk", "soy milk", "oat milk", "cocoa butter", "beurre de cacao", "shea butter", "peanut butter"]}

ANIMAL = ["milk", "whey", "casein", "caseinate", "lactose", "butter", "cream", "cheese", "yogurt", "yoghurt", "egg", "eggs", "albumen", "albumin", "honey", "gelatin", "gelatine", "beeswax", "carmine", "cochineal", "shellac", "lard", "tallow", "fish", "anchovy", "isinglass", "lait", "lactoserum", "lactosérum", "oeuf", "œuf", "miel", "gélatine", "milch", "molke"]
MEAT = ["gelatin", "gelatine", "lard", "tallow", "fish", "anchovy", "meat", "beef", "pork", "chicken", "rennet", "isinglass", "gélatine"]
SEED_OILS = ["sunflower oil", "rapeseed oil", "canola oil", "soybean oil", "soya oil", "corn oil", "maize oil", "cottonseed oil", "safflower oil", "grapeseed oil", "sesame oil", "huile de tournesol", "huile de colza", "huile de soja", "vegetable oil", "vegetable oils", "huile végétale", "sunflower", "rapeseed", "canola"]


def contains(label: str, words: list[str]) -> str | None:
    """Return the first word found as a whole word in label, else None."""
    text = label.casefold()
    for w in words:
        if re.search(rf"(?<!\w){re.escape(w.casefold())}(?:s|x|es)?(?!\w)", text):  # plurals count
            return w
    return None


def allergen_in(label: str, allergen: str) -> str | None:
    text = label.casefold()
    for phrase in NOT_ALLERGENS.get(allergen, []):
        text = text.replace(phrase.casefold(), " ")
    return contains(text, EU_ALLERGENS.get(allergen, []))
