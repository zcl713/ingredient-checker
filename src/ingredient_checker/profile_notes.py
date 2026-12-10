"""The free-text notes in the Profile ("I don't like tomatoes", "lactose intolerant"), applied to a product's ingredients."""
import dataclasses

from ingredient_checker.llm import LLM, NoteConflicts
from ingredient_checker.models import Flag, IngredientFinding

_SYSTEM = (
    "You apply a person's own notes to a product's ingredient list. For each note, name every listed ingredient that is, or is "
    "made from, something the note rules out: a dislike, an intolerance, an avoidance or a habit. Judge by what the ingredient "
    "is: 'tomato concentrate' conflicts with 'I don't like tomatoes'; 'milk powder' and 'lactose' conflict with 'lactose "
    "intolerant'. Use ONLY ingredients from the list, written exactly as listed. If a note rules out nothing in the list, "
    "return nothing for it. Do not guess from a vague connection."
)


def apply_notes(findings: list[IngredientFinding], notes: str, llm: LLM) -> list[IngredientFinding]:
    """Findings with a profile conflict added wherever an ingredient clashes with a note. The input findings are not changed."""
    lines = [n.strip() for n in (notes or "").splitlines() if n.strip()]
    if not lines or not findings:
        return findings
    labels = {f.label_name.casefold(): f.label_name for f in findings}
    user = "Notes:\n" + "\n".join(f"- {n}" for n in lines) + "\n\nIngredients:\n" + "\n".join(f"- {name}" for name in labels.values())
    try:
        reading = llm.structured(_SYSTEM, user, NoteConflicts, effort="low")
    except Exception:  # noqa: BLE001 - a failed lookup must not stop the product check; the notes are simply not applied
        return findings
    extra: dict[str, list[Flag]] = {}
    for item in reading.items:
        key = item.ingredient.strip().casefold()
        if key in labels and item.note.strip():
            flag = Flag("profile_conflict", 0, "Profile: your note", f'Conflicts with your note: "{item.note.strip()}".')
            if flag not in extra.setdefault(key, []):
                extra[key].append(flag)
    return [dataclasses.replace(f, flags=list(f.flags) + extra[f.label_name.casefold()]) if f.label_name.casefold() in extra else f
            for f in findings]
