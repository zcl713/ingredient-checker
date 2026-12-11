"""Shared pieces of the agent team: the RunContext (State), the tool payloads, the product and claim runs, the
profile tool and the run hooks. The agents themselves (router, product, recommendation, case builders) are in team.py.

Everything that must be right (matching, flags, citations, the recommendation gates) happens in code, not in a model.
"""
import json
import re
from dataclasses import asdict, dataclass, field

from agents import RunContextWrapper, RunHooks, function_tool, set_tracing_disabled

from ingredient_checker.allergens import EU_ALLERGENS
from ingredient_checker.debate import DebateResult, debate_payload, run_debate
from ingredient_checker.evidence import find_evidence
from ingredient_checker.intake import NeedsChoice
from ingredient_checker.llm import RouteCheck
from ingredient_checker.models import IngredientFinding, Profile
from ingredient_checker.pipeline import Deps, ProductResult, check_product as run_check_product
from ingredient_checker.recommend import Brief, Candidate, Recommendations, needs_alternatives, score

set_tracing_disabled(True)  # tracing uploads to OpenAI by default; we use RunHooks instead


@dataclass
class State:
    """RunContext: shared by every tool in a run, never sent to the model."""
    profile: Profile
    deps: Deps
    trace: list[str] = field(default_factory=list)
    product: ProductResult | NeedsChoice | None = None
    debate: DebateResult | None = None
    findings: list[IngredientFinding] = field(default_factory=list)  # what the guardrail checks citations on
    profile_changed: bool = False
    memo: dict = field(default_factory=dict)  # the same tool call is never run twice when a reply is regenerated
    route: str = ""  # "product" or "claim" when the server knows what the message needs; the backstop checks it was done
    brief: Brief | None = None                      # what the product agent handed to the recommendation agent
    candidates: list[Candidate] = field(default_factory=list)
    recommendations: Recommendations | None = None
    claim: str = ""
    claim_context: str | None = None                # the EU position for the claim, looked up once
    cases: dict = field(default_factory=dict)       # side -> debate.Case, written by the case-builder agents
    claim_papers: dict = field(default_factory=dict)  # pmid -> Paper, everything the case builders retrieved
    agents: list[str] = field(default_factory=list)   # which agents ran, in order, for the trace


def _flag_dict(f):
    return {"kind": f.kind, "tier": f.tier, "source": f.source, "note": f.note}


_EU_KINDS = ("eu_banned", "eu_restricted", "eu_concern")


def _citation(source: str) -> str:
    """'PMID 123' for a PubMed link, otherwise the source as it is (an EU regulation, an EU page)."""
    m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", source)
    return f"PMID {m.group(1)}" if m else source


_UNION_SENTENCE = re.compile(r"^On the EU Union list.*?(?:categories|uses)\.")


def _eu_listing(summary: str) -> str:
    """The Union-list sentence, whole: it contains 'Reg. 1333/2008', so it cannot be split at the first '. '."""
    m = _UNION_SENTENCE.match(summary)
    return m.group(0) if m else ""


def _finding_dict(f: IngredientFinding) -> dict:
    """One ingredient. Each evidence statement carries its own citation, so the reply cannot pair a claim with another paper's PMID."""
    item = {"ingredient": f.label_name, "matched_as": f.name, "evidence_tier": f.tier,
            "profile_conflicts": [x.note for x in f.flags if x.kind == "profile_conflict"],
            "eu_findings": [{"kind": x.kind, "statement": x.note, "citation": _citation(x.source)} for x in f.flags if x.kind in _EU_KINDS],
            "evidence": [{"kind": "benefit" if x.kind == "benefit" else "concern", "tier": x.tier, "statement": x.note, "citation": _citation(x.source)}
                         for x in f.flags if x.kind in ("benefit", "literature_concern")]}
    if _eu_listing(f.summary):
        item["eu_listing"] = _eu_listing(f.summary)
    return item


def product_payload(result: ProductResult) -> dict:
    missing = [f.label_name for f in result.findings
               if f.tier is None and not any(x.kind != "profile_conflict" for x in f.flags) and f.label_name not in result.unresearched]
    return {
        "source_used": result.ingredients.source, "product": result.ingredients.product_name,
        "data_quality_notes": result.ingredients.notes,
        "ingredients": [_finding_dict(f) for f in result.findings],
        "no_strong_evidence_found_for": missing,
        "not_researched": result.unresearched,
        "product_facts": {"categories": result.ingredients.categories, "nutriscore": result.ingredients.nutriscore,
                          "nova_group": result.ingredients.nova, "brand": result.ingredients.brand,
                          "can_recommend": bool(result.ingredients.categories) and needs_alternatives(score(result.findings, result.ingredients))},
    }


def debate_eu_position(context: str) -> str:
    return context or "No EU opinion or regulation could be retrieved for this subject (that does not mean none exists)."


def run_product(state: State, text: str) -> str:
    """The body of check_product. Also called by the web app for a barcode, so the breakdown is shown even if the model skips the tool."""
    key = ("product", text)
    if key in state.memo:
        return state.memo[key]
    try:
        result = run_check_product(text, state.profile, state.deps, trace=state.trace.append)
    except LookupError as e:
        return json.dumps({"error": str(e)})
    state.product = result
    if isinstance(result, NeedsChoice):
        out = {"needs_choice": result.options, "instruction": "Ask the user which product they mean."}
    else:
        state.findings = result.findings
        out = product_payload(result)
    state.memo[key] = json.dumps(out)
    return state.memo[key]


def _eu_context(claim: str, state: State) -> str:
    """If the claim names an additive, the EU position goes to the judge first."""
    words = claim.replace("?", " ").split()
    seen, parts = set(), []
    for n in (2, 1):
        for i in range(len(words) - n + 1):
            ingredient = state.deps.matcher.match(" ".join(words[i:i + n]))
            if ingredient and ingredient.id not in seen:
                seen.add(ingredient.id)
                f = find_evidence(IngredientFinding(ingredient.name, ingredient.id, ingredient.name), ingredient, state.deps.opinions, state.deps.reviews, state.deps.llm)
                if f.tier == 1:
                    parts.append(f"{ingredient.name}: {f.summary} ({', '.join(f.sources)})")
    return " ".join(parts)


def run_claim(state: State, claim: str) -> str:
    """The body of check_claim. Also called by the web app when it routes a health question, so the debate always runs."""
    key = ("claim", claim)
    if key in state.memo:
        return state.memo[key]
    state.trace.append(f"Claim debate: {claim}")
    eu = _eu_context(claim, state)
    result = run_debate(claim, state.deps.reviews, state.deps.llm, eu)
    state.debate = result
    state.trace.append(f"Judge: {result.verdict.conclusion}; reasoning inspected: {result.reasoning_inspected}")
    state.memo[key] = json.dumps(debate_payload(result, debate_eu_position(eu)))
    return state.memo[key]


_ROUTE_SYSTEM = ("Decide whether the user's message is a food, drink, ingredient or nutrition CLAIM or QUESTION about health evidence "
                 "that should be fact-checked against the research (for example 'does X cause Y?', 'is X safe?', 'is X banned in the EU?'). "
                 "Answer false for greetings, thanks, statements about themselves (diet, allergies), requests to explain or discuss "
                 "results already shown, and anything about a specific product they are looking at.")


def route_message(state: State, message: str) -> None:
    """Note what the message needs, so the server can check afterwards that it was done whatever the agents decided.
    A barcode is checked straight away (the product agent's own call then reuses the stored result)."""
    if re.fullmatch(r"\d{8,14}", message):
        state.route = "product"
        run_product(state, message)
        return
    if "?" not in message and not re.match(r"(?i)\s*(does|do|is|are|can|will|should|has|have|why|how)\b", message):
        return
    try:
        check = state.deps.llm.structured(_ROUTE_SYSTEM, message, RouteCheck, effort="low")
    except Exception:  # noqa: BLE001 - routing is a safety net; if it fails the router agent decides alone
        return
    if check.is_claim:
        state.route = "claim"


@function_tool
def save_profile(ctx: RunContextWrapper[State], vegan: bool | None = None, vegetarian: bool | None = None,
                 allergens: list[str] | None = None, seed_oil_free: bool | None = None,
                 pregnant: bool | None = None, notes: str | None = None) -> str:
    """Save or update the user's profile when they state a constraint ('I'm vegan', 'allergic to nuts', 'I'm pregnant').
    Only pass fields the user mentioned. allergens must come from: """ + ", ".join(EU_ALLERGENS) + """."""
    p = ctx.context.profile
    for name, value in (("vegan", vegan), ("vegetarian", vegetarian), ("seed_oil_free", seed_oil_free),
                        ("pregnant", pregnant), ("notes", notes)):
        if value is not None:
            setattr(p, name, value)
    if allergens is not None:
        p.allergens = sorted(set(p.allergens) | {a for a in allergens if a in EU_ALLERGENS})
    ctx.context.profile_changed = True
    return json.dumps({"saved": asdict(p)})


class RecordRun(RunHooks):
    """Hooks watch, they never change the run: tool calls and token use for the trace panel."""

    def __init__(self):
        self.tool_calls: list[dict] = []
        self.total_tokens = 0

    async def on_tool_end(self, context, agent, tool, result):
        args = json.loads(getattr(context, "tool_arguments", "") or "{}")
        self.tool_calls.append({"name": tool.name, "args": args, "result_chars": len(str(result))})

    async def on_agent_start(self, context, agent):
        context.context.agents.append(agent.name)

    async def on_handoff(self, context, from_agent, to_agent):
        context.context.trace.append(f"Handoff: {from_agent.name} -> {to_agent.name}")

    async def on_llm_end(self, context, agent, response):
        self.total_tokens = context.usage.total_tokens
