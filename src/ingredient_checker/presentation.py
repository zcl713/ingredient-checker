"""What the browser shows for a product: a readable 'Product resolved' line and one takeaway line per ingredient."""
import re

from ingredient_checker.models import IngredientFinding, IngredientList

_BARCODE = re.compile(r"^Open Food Facts barcode (\d+) \((.*)\)$")
_BY_NAME = re.compile(r"^Open Food Facts, matched by name '(.*)' to (.*) \(barcode (\d+)\)$")


def resolved_label(ilist: IngredientList) -> str:
    source = ilist.source
    suffix = ""
    if source.startswith("photo: barcode read, "):
        source, suffix = source[len("photo: barcode read, "):], " · read from a photo"
    if m := _BARCODE.match(source):
        return f"{ilist.product_name or m.group(2)} · barcode {m.group(1)} · Open Food Facts{suffix}"
    if m := _BY_NAME.match(source):
        return f"{ilist.product_name or m.group(2)} · matched by name '{m.group(1)}' · barcode {m.group(3)} · Open Food Facts"
    if source == "pasted list":
        return "Pasted ingredient list"
    if source.startswith("recipe"):
        return "Recipe"
    if source.startswith("photo: label"):
        return "Photo of the label"
    return source


def row_takeaway(f: IngredientFinding) -> str:
    """The one line in the Evidence column. The flag cards hold the study-level detail, so this never repeats them."""
    if f.takeaway:
        return f.takeaway
    if any(x.kind == "eu_banned" for x in f.flags):
        return "No longer authorised as a food additive in the EU."
    claim = next((x.note.split(" (EU-authorised")[0] for x in f.flags if x.kind == "benefit" and x.tier == 1 and "(EU-authorised" in x.note), None)
    if claim:
        return claim.rstrip(".") + "."
    if f.summary.startswith("On the EU Union list"):
        return "On the EU list of authorised additives."
    if f.flags and all(x.kind == "profile_conflict" for x in f.flags):
        return ""
    if f.flags:
        return f.flags[0].note
    return "No strong evidence found."
