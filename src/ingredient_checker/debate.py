"""Claim debate: a 'for' and an 'against' agent build cases from PubMed in parallel,
then a judge scores them and inspects each side's reasoning for cherry-picking."""
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ingredient_checker.evidence import Paper, ReviewSource
from ingredient_checker.guardrail import check_directives
from ingredient_checker.llm import LLM, Queries, Verdict

_QUERY_SYSTEM = (
    "You write PubMed search terms. Given a health claim and a side to argue ({side}), return 2 short search queries "
    "that would find systematic reviews or meta-analyses most useful to that side. Plain keywords, no filters."
)
_CASE_SYSTEM = (
    "You argue the {side} side of a health claim using ONLY the systematic reviews and meta-analyses provided. "
    "If an 'EU position' is listed, it is a source as weighty as any review: when it bears on your side, give it its own bullet starting 'EU:'. Cite each review as 'PMID <number>'. Write 2 to 4 bullet points, each in exactly this form: '- <finding as one sentence> | Limit: <the main limit in a few words> | PMID <number>' (for the EU position: '- EU: <finding> | Limit: <limit> | EU'). Use 'may' or 'is associated with', never 'demonstrated'. No introduction or conclusion. Never cite a PMID that is not "
    "listed. Cite only reviews that bear on the claim as an ordinary person would meet it (eating or using the "
    "substance in food); skip reviews about patients on drugs or supplements, tube or intravenous feeding, other "
    "substances, or other species. Use advice-only language: never tell the reader what to do."
)
_JUDGE_SYSTEM = (
    "You judge a debate about a health claim. You get the 'for' and 'against' arguments AND each side's private "
    "reasoning. Score each side 0-4 by the strength of what it cited (4 = EU opinion, 3 = several consistent "
    "systematic reviews, 2 = one review, 1 = weak or indirect, 0 = nothing valid). Read the reasoning to catch "
    "cherry-picking: ignoring retrieved reviews that point the other way, overstating a finding, or reasoning toward "
    "a conclusion first. `summary` is the ONE final answer, at most 2 plain sentences: what the evidence adds up to (it must agree with `conclusion`), then how strong it is and its main limit. No PMIDs or citations (the reader has seen them), do not restate either side's arguments, and never say anything is safe or that the reader should or may do something. Describe what you caught in `cherry_picking` ('none found' if nothing). `conclusion` is one "
    "of supported, not_supported, mixed, insufficient. Use advice-only language."
)


@dataclass
class Case:
    stance: str
    argument: str
    pmids: list[str]
    reasoning: str


@dataclass
class DebateResult:
    claim: str
    for_case: Case
    against_case: Case
    verdict: Verdict
    reasoning_inspected: bool
    papers: dict[str, str] = field(default_factory=dict)  # pmid -> title, for display
    eu_position: str = ""  # what the EU says about the subject, if anything; the judge read it first


def debate_payload(result: "DebateResult", eu_position: str = "") -> dict:
    """The debate as plain JSON-able data for the agent tool."""
    def cites(pmids):
        return [{"pmid": p, "title": result.papers.get(p, ""), "url": f"https://pubmed.ncbi.nlm.nih.gov/{p}/"} for p in pmids]
    return {"claim": result.claim, "evidence_tier_of_all_reviews": 2, "eu_position": eu_position,
            "for": {"argument": result.for_case.argument, "citations": cites(result.for_case.pmids)},
            "against": {"argument": result.against_case.argument, "citations": cites(result.against_case.pmids)},
            "verdict": result.verdict.model_dump(), "judge_read_the_reasoning": result.reasoning_inspected}


def _build_case(side: str, claim: str, reviews: ReviewSource, llm: LLM, context: str = "") -> tuple[Case, list[Paper]]:
    queries = llm.structured(_QUERY_SYSTEM.format(side=side), claim, Queries, effort="low").queries[:2]
    papers: dict[str, Paper] = {}
    for q in queries:
        for paper in reviews.search(f"{q} AND (systematic[sb] OR meta-analysis[pt])", 4):
            papers.setdefault(paper.pmid, paper)
    listing = "\n\n".join(f"PMID {p.pmid}: {p.title}\n{p.abstract}" for p in papers.values()) or "(no reviews found)"
    if context:
        listing = "EU position: " + context + chr(10) * 2 + listing
    argument, reasoning = llm.reasoned(_CASE_SYSTEM.format(side=side), f"Claim: {claim}\n\n{listing}", effort="high")
    cited = [m for m in dict.fromkeys(re.findall(r"PMID[:\s]*(\d+)", argument)) if m in papers]
    return Case(side, argument, cited, reasoning), list(papers.values())


def run_debate(claim: str, reviews: ReviewSource, llm: LLM, context: str = "") -> DebateResult:
    with ThreadPoolExecutor(max_workers=2) as pool:  # parallel fan-out
        f_for = pool.submit(_build_case, "for", claim, reviews, llm, context)
        f_against = pool.submit(_build_case, "against", claim, reviews, llm, context)
        (for_case, p1), (against_case, p2) = f_for.result(), f_against.result()
    titles = {p.pmid: p.title for p in p1 + p2}
    inspected = bool(for_case.reasoning and against_case.reasoning)
    if not inspected:
        # Fail closed: a judge that cannot read the reasoning cannot catch cherry-picking.
        verdict = Verdict(summary="The cases could not be judged reliably.", for_strength=0, against_strength=0,
                          cherry_picking="The model returned no reasoning for at least one side, so cherry-picking could not be checked.",
                          conclusion="insufficient")
        return DebateResult(claim, for_case, against_case, verdict, False, titles, context)
    user = (f"Claim: {claim}\n{('EU position: ' + context) if context else ''}\n\n"
            f"FOR argument:\n{for_case.argument}\n\nFOR reasoning:\n{for_case.reasoning}\n\n"
            f"AGAINST argument:\n{against_case.argument}\n\nAGAINST reasoning:\n{against_case.reasoning}\n\n"
            f"Reviews actually retrieved: {', '.join(titles) or 'none'}")
    verdict = llm.structured(_JUDGE_SYSTEM, user, Verdict, effort="high")
    for _ in range(2):  # the final answer goes through the same advice-only check as every chat reply
        check = check_directives(verdict.summary, strict=True)
        if check.ok:
            break
        verdict = llm.structured(_JUDGE_SYSTEM, user + chr(10) * 2 + "Your previous summary was rejected: " + check.feedback, Verdict, effort="high")
    if not check_directives(verdict.summary, strict=True).ok:
        verdict = verdict.model_copy(update={"summary": f"The evidence is {verdict.conclusion.replace('_', ' ')}; see the evidence for and against above."})
    return DebateResult(claim, for_case, against_case, verdict, True, titles, context)
