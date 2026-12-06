"""Advice-only guardrail. Check 1 is deterministic: it needs no model call."""
import re
from dataclasses import dataclass

# Directives aimed at the reader, and absolute verdicts. Descriptions of rules
# ("manufacturers must list allergens") are not matched: the subject has to be the user.
_DIRECTIVES = [
    r"\byou (?:should|must|ought to|have to|need to|shouldn'?t|mustn'?t)\b",
    r"\b(?:do not|don'?t) (?:buy|eat|use|consume|drink|take)\b",
    r"\b(?:definitely|certainly|absolutely) (?:safe|unsafe|skip|avoid|buy|harmful)\b",
    r"^\s*(?:definitely|certainly|absolutely)\b",
    r"\b(?:avoid|skip) (?:this|it|that)\b",
]
_PATTERN = re.compile("|".join(_DIRECTIVES), re.IGNORECASE | re.MULTILINE)

_FEEDBACK = (
    "Rewrite as advice, not an instruction or verdict: say what the evidence suggests "
    "or what conflicts with the user's profile. Matched: {match!r}."
)


@dataclass(frozen=True)
class GuardrailResult:
    ok: bool
    feedback: str = ""


def check_directives(reply: str) -> GuardrailResult:
    match = _PATTERN.search(reply)
    if match:
        return GuardrailResult(ok=False, feedback=_FEEDBACK.format(match=match.group(0)))
    return GuardrailResult(ok=True)
