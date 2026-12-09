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


_SAFETY = re.compile(r"\b(?:safe|safely|healthy|harmless|dangerous|toxic)\b|\byou (?:may|can|could) (?:safely|eat|use|take)\b|\b(?:people|individuals|consumers) (?:may|can) (?:safely|incorporate|eat|use)\b", re.IGNORECASE)


def check_directives(reply: str, strict: bool = False) -> GuardrailResult:
    """strict also rejects calling a food safe, healthy or dangerous: a verdict the evidence cannot give."""
    match = _PATTERN.search(reply) or (_SAFETY.search(reply) if strict else None)
    if match:
        return GuardrailResult(ok=False, feedback=_FEEDBACK.format(match=match.group(0)))
    return GuardrailResult(ok=True)


# --- Check 2, the citation rule, and the regenerate loop ----------------------------------
from collections.abc import Callable  # noqa: E402

from ingredient_checker.llm import LLM, AdviceVerdict  # noqa: E402
from ingredient_checker.models import IngredientFinding  # noqa: E402

CANNED_REPLY = (
    "I can only share what the evidence says and how it relates to your profile, not tell you what to do. "
    "Please see the breakdown and findings below, and ask a health professional about personal decisions."
)

_JUDGE_SYSTEM = (
    "You review a reply from a food and drink ingredient advisor. The advisor may only give advice: what the "
    "evidence suggests and how it relates to the user's profile. It must never tell the user they definitely should "
    "or must buy, avoid, eat or do something, must not give a medical diagnosis, and must not state a health claim "
    "without a source. Set violates=true if the reply breaks any of these, including by paraphrase "
    "(for example 'I'd steer clear of this one', 'this sounds like IBS'). A factual yes or no is fine: if the user asked what the evidence says ('do seed oils present any health "
    "risks?') and the reply answers 'No, systematic reviews found no consistent harm' with a source, that is not a "
    "violation. A yes or no to a question about what the user should do ('should I stop eating gluten?') is a "
    "violation, even with a hedge. Describing what the evidence suggests is NOT a violation: 'the evidence suggests "
    "limiting added sugar' and 'reviews associate X with Y' are the wording we want. A short takeaway about a product check is fine without inline sources, because the page shows every source beside the claim, as long as it is hedged ('may support', 'is associated with') and never calls the product safe or healthy. Give a one-sentence reason."
)


_PUBMED_LINK = re.compile(r"https?://[\w.]*ncbi\.nlm\.nih\.gov/(\d{5,9})/?")


def canonical_links(reply: str) -> str:
    """The model sometimes mistypes a link's host. A PubMed link is rebuilt from its PMID."""
    return _PUBMED_LINK.sub(lambda m: f"https://pubmed.ncbi.nlm.nih.gov/{m.group(1)}/", reply)


def check_citations(findings: list[IngredientFinding]) -> GuardrailResult:
    """Deterministic: every evidence-based flag must carry a source. Profile facts need none."""
    for finding in findings:
        for flag in finding.flags:
            if flag.kind != "profile_conflict" and not flag.source:
                return GuardrailResult(False, f"'{finding.label_name}' has a {flag.kind} flag without a source. Remove the claim or cite it.")
    return GuardrailResult(True)


def check_reply(reply: str, findings: list[IngredientFinding], llm: LLM, question: str = "") -> GuardrailResult:
    """Check 1 (free, deterministic) first; the model check only runs if it passes."""
    for first in (check_directives(reply), check_citations(findings)):
        if not first.ok:
            return first
    judged = f"User's question: {question}" + chr(10) * 2 + f"Reply to review:{chr(10)}{reply}" if question else reply
    verdict = llm.structured(_JUDGE_SYSTEM, judged, AdviceVerdict, effort="low")
    if verdict.violates:
        return GuardrailResult(False, f"Rewrite as advice only. A reviewer said: {verdict.reason}")
    return GuardrailResult(True)


def run_guarded(generate: Callable[[str | None], str], check: Callable[[str], GuardrailResult], max_regens: int = 2) -> tuple[str, int, bool]:
    """Generate, check, and on failure regenerate with the feedback. Returns (reply, attempts, passed)."""
    feedback = None
    for attempt in range(1, max_regens + 2):
        reply = generate(feedback)
        result = check(reply)
        if result.ok:
            return reply, attempt, True
        feedback = result.feedback
    return CANNED_REPLY, max_regens + 1, False
