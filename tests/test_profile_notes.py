"""Seam: the free-text 'Anything else?' notes in the Profile. An ingredient that conflicts with a note is flagged like any other profile conflict."""
from ingredient_checker.llm import NoteConflict, NoteConflicts
from ingredient_checker.models import Flag, IngredientFinding
from ingredient_checker.profile_notes import apply_notes


class LLM:
    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.calls = items or [], fail, 0

    def structured(self, system, user, schema, effort="low", image=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        assert schema is NoteConflicts
        return NoteConflicts(items=self.items)


def findings():
    return [IngredientFinding("tomato concentrate"), IngredientFinding("sugar", flags=[Flag("literature_concern", 2, "u", "x")])]


def test_an_ingredient_that_conflicts_with_a_note_gets_a_profile_conflict_in_a_readable_sentence():
    llm = LLM([NoteConflict(note="I don't like tomatoes", ingredient="tomato concentrate")])
    out = apply_notes(findings(), "I don't like tomatoes", llm)
    flag = out[0].flags[0]
    assert flag.kind == "profile_conflict" and flag.tier == 0
    assert flag.note == 'Conflicts with your note: "I don\'t like tomatoes".'
    assert out[1].flags == findings()[1].flags  # an unrelated ingredient is untouched


def test_the_model_cannot_flag_an_ingredient_that_is_not_on_the_label():
    llm = LLM([NoteConflict(note="I don't like tomatoes", ingredient="basil")])
    assert all(not f.flags or f.flags[0].kind != "profile_conflict" for f in apply_notes(findings(), "I don't like tomatoes", llm))


def test_no_notes_means_no_model_call_and_a_failed_call_changes_nothing():
    llm = LLM()
    assert apply_notes(findings(), "  ", llm)[0].flags == [] and llm.calls == 0
    assert apply_notes(findings(), "I don't like tomatoes", LLM(fail=True))[0].flags == []


def test_the_original_findings_are_not_modified_so_a_cached_result_stays_clean():
    original = findings()
    apply_notes(original, "I don't like tomatoes", LLM([NoteConflict(note="I don't like tomatoes", ingredient="tomato concentrate")]))
    assert original[0].flags == []


def test_a_note_conflict_is_one_flag_even_if_the_model_repeats_itself():
    item = NoteConflict(note="I don't like tomatoes", ingredient="tomato concentrate")
    assert len(apply_notes(findings(), "I don't like tomatoes", LLM([item, item]))[0].flags) == 1
