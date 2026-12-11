"""The agent team (OpenAI Agents SDK, Gemini through LiteLLM).

    Router ──handoff──> Product agent ──handoff + RecommendationBrief──> Recommendation agent
       │
       ├─ build_case("for") ─┐  two case-builder agents, called as tools in the same turn (parallel),
       ├─ build_case("against")┘  each searching PubMed itself
       ├─ review_cases   the side check, then both cases and their reasoning go back to the router
       └─ submit_verdict the router judges; the final answer must pass the advice-only check

The agents choose: the route, the search terms, which reviews to cite, the category, which candidates are the same kind
of product, and the verdict. Code decides: the product check, the recommendation gates, citation and advice-only checks.
"""
import asyncio
import json
import re
import threading
from typing import Literal

from agents import Agent, ModelSettings, RunContextWrapper, Runner, function_tool, handoff
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import ReasoningItem
from openai.types.shared import Reasoning
from pydantic import BaseModel

from ingredient_checker.agent import State, _eu_context, debate_eu_position, run_product, save_profile
from ingredient_checker.debate import Case, DebateResult, _regroup
from ingredient_checker.guardrail import check_directives
from ingredient_checker.llm import LOCATION, MODEL, RATE_LIMIT_RETRIES, Verdict
from ingredient_checker.pipeline import ProductResult, check_product as run_check_product
from ingredient_checker.recommend import (
    MAX_VERIFIED, Recommendations, brief_dict, build_brief, find_candidates, option_dict, verify,
)

MAX_VERIFY_CALLS = 2       # the recommendation agent may research two rounds of candidates
MAX_VERDICT_ATTEMPTS = 3   # the router gets two rewrites of a final answer that fails the advice-only check
_LOCK = threading.Lock()


def _model(model: str, effort: str | None = None, parallel: bool | None = None) -> tuple[LitellmModel, ModelSettings]:
    extra = {"num_retries": RATE_LIMIT_RETRIES}  # Vertex answers 429 under load; litellm backs off and retries
    if model.startswith("vertex_ai/"):
        extra["vertex_location"] = LOCATION
    settings = ModelSettings(extra_args=extra, reasoning=Reasoning(effort=effort) if effort else None, parallel_tool_calls=parallel)
    return LitellmModel(model=model, api_key="unused"), settings


def _profile_line(ctx: RunContextWrapper[State]) -> str:
    from dataclasses import asdict
    saved = {k: v for k, v in asdict(ctx.context.profile).items() if v}
    return f"Saved profile (apply it to every answer): {json.dumps(saved) if saved else 'nothing saved yet'}"


ADVICE_ONLY = ("Hard rule, advice only: never tell the user they definitely should or must buy, avoid, eat or do something. "
               "Use language like 'the evidence suggests limiting this' or 'this conflicts with your vegan profile'. Never diagnose, "
               "and never call a product safe or healthy. Use ONLY what the tools return: never invent a citation, number, barcode, "
               "product or ingredient.")

PRODUCT_TAKEAWAY = ("The page already shows the ingredient label with every flag and source. Your takeaway about the checked "
                    "product is at most two short sentences: first any profile_conflicts in plain words ('this conflicts with your "
                    "<profile item>'), then the overall picture from the tool output only: 'No flagged concerns' when none was "
                    "returned, otherwise the strongest concern worded 'is associated with' or the strongest benefit worded 'may "
                    "support'. Add a clause if data_quality_notes say the data is incomplete. Do not list ingredients or citations. "
                    "Leave out evidence that is not about eating the ingredient as an ordinary shopper would.")


# ---------------------------------------------------------------- claim debate: case builders

class CaseBullet(BaseModel):
    finding: str  # one sentence, 'may' or 'is associated with'
    limit: str    # the main limit in a few words
    source: str   # 'PMID <number>' for a review you retrieved, or 'EU' for the EU position


class CaseOutput(BaseModel):
    bullets: list[CaseBullet]
    rationale: str  # which reviews you chose and which you left out, and why


@function_tool
def search_reviews(ctx: RunContextWrapper[State], query: str) -> str:
    """Search PubMed for systematic reviews and meta-analyses. `query` is plain keywords (no filters). Returns up to 4 reviews
    with PMID, title and abstract. You may search again with other words if the results are off-topic or thin."""
    papers = ctx.context.deps.reviews.search(f"{query} AND (systematic[sb] OR meta-analysis[pt])", 4)
    with _LOCK:
        for p in papers:
            ctx.context.claim_papers.setdefault(p.pmid, p)
    ctx.context.trace.append(f"PubMed search '{query}' -> {len(papers)} reviews")
    if not papers:
        return "No systematic reviews found for that search."
    return json.dumps([{"pmid": p.pmid, "title": p.title, "abstract": p.abstract[:1800]} for p in papers])


def _case_instructions(side: str):
    def instructions(ctx: RunContextWrapper[State], agent) -> str:
        return (f"You build the '{side}' case on a health claim, using ONLY systematic reviews and meta-analyses you retrieve with "
                "search_reviews (search 1 to 3 times; use different words if the first search is off-topic). If an EU position is "
                "given, it is a source as weighty as any review: when it bears on your side, give it its own bullet with source 'EU'. "
                "Return 2 to 4 bullets. Each finding is one sentence using 'may' or 'is associated with', never 'demonstrated'; give "
                "its main limit in a few words, and its source as 'PMID <number>'. Never cite a PMID you did not retrieve. Cite only "
                "reviews about the claim as an ordinary person meets it (eating the food); skip reviews about patients on drugs, "
                "supplements, tube feeding, other substances or other species. If nothing you found supports your side, return a "
                "single bullet saying no strong evidence was found for it, with source 'none'. In `rationale`, say which reviews "
                "you chose and which you left out, and why. " + ADVICE_ONLY)
    return instructions


def _case_agent(side: str, model: str) -> Agent[State]:
    m, settings = _model(model, effort="high")
    return Agent[State](name=f"{side.capitalize()} case builder", instructions=_case_instructions(side), model=m,
                        model_settings=settings, tools=[search_reviews], output_type=CaseOutput)


def _reasoning_text(result) -> str:
    """The model's own reasoning tokens, when the model returned them (Gemini thought summaries)."""
    parts = []
    for item in result.new_items:
        if isinstance(item, ReasoningItem):
            parts += [s.text for s in (getattr(item.raw_item, "summary", None) or []) if getattr(s, "text", "")]
    return "\n".join(parts)


def _argument(out: CaseOutput) -> str:
    return "\n".join(f"- {b.finding} | Limit: {b.limit} | {b.source}" for b in out.bullets)


def _claim_context(state: State, claim: str) -> str:
    with _LOCK:
        if state.claim_context is None:
            state.claim, state.claim_context = claim, _eu_context(claim, state)
        return state.claim_context


def _build_case_tool(agents: dict[str, Agent[State]]):
    @function_tool
    async def build_case(ctx: RunContextWrapper[State], side: Literal["for", "against"], claim: str) -> str:
        """Run the case-builder agent for one side of a health claim. Call it for 'for' and 'against' in the SAME turn so
        both run at once. Returns that side's bullets."""
        state = ctx.context
        key = ("case", side, claim)
        if key in state.memo:
            return state.memo[key]
        context = await asyncio.to_thread(_claim_context, state, claim)
        state.trace.append(f"Case builder ({side}) started")
        prompt = f"Claim: {claim}\nSide: {side}\nEU position: {context or 'none retrieved'}"
        result = await Runner.run(agents[side], prompt, context=state, max_turns=8)
        out: CaseOutput = result.final_output
        argument = _argument(out)
        cited = [p for p in dict.fromkeys(re.findall(r"PMID[:\s]*(\d+)", argument)) if p in state.claim_papers]
        native = _reasoning_text(result)
        state.cases[side] = Case(side, argument, cited, native)
        state.cases[side + "_rationale"] = out.rationale
        state.trace.append(f"Case builder ({side}): {len(out.bullets)} findings, reasoning tokens {'returned' if native else 'not returned'}")
        state.memo[key] = json.dumps({"side": side, "bullets": [b.model_dump() for b in out.bullets]})
        return state.memo[key]
    return build_case


@function_tool
def review_cases(ctx: RunContextWrapper[State]) -> str:
    """After both case builders have run: re-files any finding written on the wrong side, then returns both cases, each
    side's reasoning, the reviews actually retrieved and the EU position, for you to judge."""
    state = ctx.context
    if "for" not in state.cases or "against" not in state.cases:
        return "Both sides must be built first: call build_case for 'for' and 'against'."
    if "review" not in state.memo:
        for_case, against_case, moved, checked = _regroup(state.claim, state.cases["for"], state.cases["against"], state.deps.llm)
        state.cases.update({"for": for_case, "against": against_case})
        state.memo["review"] = (moved, checked)
        state.trace.append(f"Side check: {len(moved)} finding(s) moved" if checked else "Side check could not run")

    def reasoning(side):
        native = state.cases[side].reasoning
        return {"reasoning_tokens": native[:4000]} if native else {"stated_rationale_only": state.cases.get(side + "_rationale", "")}
    return json.dumps({"claim": state.claim, "eu_position": debate_eu_position(state.claim_context or ""),
                       "for": {"argument": state.cases["for"].argument, **reasoning("for")},
                       "against": {"argument": state.cases["against"].argument, **reasoning("against")},
                       "reviews_retrieved": {p: paper.title for p, paper in state.claim_papers.items()},
                       "findings_moved_to_the_other_side": state.memo["review"][0]})


@function_tool
def submit_verdict(ctx: RunContextWrapper[State], conclusion: Literal["supported", "not_supported", "mixed", "insufficient"],
                   for_strength: int, against_strength: int, cherry_picking: str, summary: str) -> str:
    """Record your judgement of the debate (call review_cases first). Strengths are 0-4: 4 = EU opinion, 3 = several
    consistent systematic reviews, 2 = one review, 1 = weak or indirect, 0 = nothing valid. `cherry_picking`: what you caught
    in either side's reasoning ('none found' if nothing). `summary`: the ONE final answer, at most 2 plain sentences, agreeing
    with `conclusion`: what the evidence adds up to, then how strong it is and its main limit. No PMIDs, never 'safe', never
    what the reader should do."""
    state = ctx.context
    if "review" not in state.memo:
        return "Call review_cases before judging."
    if state.debate is not None:
        return "The verdict is already recorded."
    attempts = state.memo.get("verdict_attempts", 0) + 1
    state.memo["verdict_attempts"] = attempts
    check = check_directives(summary, strict=True)
    if not check.ok and attempts < MAX_VERDICT_ATTEMPTS:
        return f"Rejected, rewrite the summary and call submit_verdict again: {check.feedback}"
    if not check.ok:
        summary = f"The evidence is {conclusion.replace('_', ' ')}; see the evidence for and against above."
    summary = re.sub(r"\s*\(?PMIDs?[:\s]*[\d,\s]+\)?", "", summary).strip()
    inspected = bool(state.cases["for"].reasoning and state.cases["against"].reasoning)
    if not inspected:
        cherry_picking = ("Reasoning tokens were not returned for at least one side, so this was judged from each side's "
                          "stated rationale only. " + cherry_picking)
    verdict = Verdict(summary=summary, for_strength=max(0, min(4, for_strength)), against_strength=max(0, min(4, against_strength)),
                      cherry_picking=cherry_picking, conclusion=conclusion)
    for side in ("for", "against"):  # only reviews that were really retrieved may be cited
        state.cases[side].pmids = [p for p in state.cases[side].pmids if p in state.claim_papers]
    moved, checked = state.memo["review"]
    state.debate = DebateResult(state.claim, state.cases["for"], state.cases["against"], verdict, inspected,
                                {p: paper.title for p, paper in state.claim_papers.items()}, state.claim_context or "",
                                moved=len(moved), moved_texts=moved, side_checked=checked)
    state.trace.append(f"Router verdict: {conclusion} (for {verdict.for_strength}/4, against {verdict.against_strength}/4)")
    return "Recorded."


# ---------------------------------------------------------------- products and recommendations

class RecommendationBrief(BaseModel):
    """What the product agent hands over."""
    category_tag: str   # one of the product's own Open Food Facts category tags, as specific as still makes sense (e.g. en:hazelnut-spreads)
    category_label: str  # the same in plain words: 'hazelnut spread', 'pasta sauce', 'cookies'
    improve_on: list[str]  # the flagged ingredients an option should not have


async def _on_brief(ctx: RunContextWrapper[State], data: RecommendationBrief) -> None:
    state = ctx.context
    product = state.product
    if isinstance(product, ProductResult):
        state.brief = build_brief(product.ingredients, product.findings, state.profile, data.category_tag, data.category_label)
    state.trace.append(f"Brief: {state.brief.category_label} ({state.brief.category_tag}), improve on {list(state.brief.improve_on)}"
                       if state.brief else "Brief: no category, so no recommendations")


@function_tool
def check_product(ctx: RunContextWrapper[State], text: str) -> str:
    """Check a food or drink product. `text` is a barcode (preferred), a product name, or a pasted ingredient list.
    Returns each ingredient's flags with evidence and sources, and the product's category and scores."""
    return run_product(ctx.context, text)


@function_tool
def find_candidates_tool(ctx: RunContextWrapper[State]) -> str:
    """Search the brief's category for products that pass a quick check against the original. Returns the brief and the
    candidates, best first."""
    state = ctx.context
    if state.brief is None:
        return json.dumps({"error": "No brief: either the product has no category, or it has no flagged ingredient and fits the profile, so no alternatives are proposed."})
    if "candidates" not in state.memo:
        state.candidates, searched = find_candidates(state.brief, state.profile, state.deps, trace=state.trace.append)
        state.memo["candidates"] = searched
        # The agent has taken over this step: if it judges no candidate to be the same kind of product, that stands.
        state.recommendations = Recommendations(state.brief, [], [], searched,
                                                f"None of the {state.brief.category_label} found is the same kind of product, fits your profile and has fewer flagged ingredients."
                                                if state.candidates else f"None of the {state.brief.category_label} found fits your profile and has fewer flagged ingredients.")
    return json.dumps({"brief": brief_dict(state.brief), "categories_searched": state.memo["candidates"],
                       "candidates": [{"code": c.code, "name": c.name, "brand": c.brand, "nutriscore": c.quick.nutriscore,
                                       "nova": c.quick.nova, "eu_flagged": c.quick.eu, "ingredients": c.ilist.label_names[:12]}
                                      for c in state.candidates]})


@function_tool
def verify_candidates(ctx: RunContextWrapper[State], codes: list[str]) -> str:
    """Research up to 3 candidates in full (the same check the original had) and apply every recommendation rule. Pass the
    codes of candidates that are the same kind of product as the original. You may call this twice at most."""
    state = ctx.context
    if state.brief is None or "candidates" not in state.memo:
        return "Call find_candidates_tool first."
    key = ("verify", tuple(codes))
    if key in state.memo:
        return state.memo[key]
    by_code = {c.code: c for c in state.candidates}
    chosen = [by_code[c] for c in codes if c in by_code][:MAX_VERIFIED]
    if not chosen:
        return "None of those codes is a candidate from find_candidates_tool."
    rounds = state.memo.get("verify_rounds", 0)
    if rounds >= MAX_VERIFY_CALLS:
        return "No more research rounds: reply with what you have."
    state.memo["verify_rounds"] = rounds + 1
    options = verify(state.brief, chosen, state.profile, lambda code: run_check_product(code, state.profile, state.deps, trace=state.trace.append),
                     trace=state.trace.append)
    _store(state, options)
    state.memo[key] = json.dumps({"brief": brief_dict(state.brief), "results": [option_dict(o) for o in options]})
    return state.memo[key]


def _store(state: State, options) -> None:
    prev = state.recommendations
    passed = (prev.options if prev else []) + [o for o in options if o.passed]
    rejected = (prev.rejected if prev else []) + [o for o in options if not o.passed]
    passed = sorted({o.code: o for o in passed}.values(), key=lambda o: o.score.flags)[:MAX_VERIFIED]
    note = "" if passed else f"None of the {state.brief.category_label} found fits your profile and has fewer flagged ingredients."
    state.recommendations = Recommendations(state.brief, passed, rejected, state.memo.get("candidates", []), note)


def recommend_in_code(state: State) -> None:
    """The backstop when the agents did not produce recommendations: the same steps, choosing the top candidates by rank."""
    product = state.product
    if not isinstance(product, ProductResult):
        return
    if state.brief is None:
        state.brief = build_brief(product.ingredients, product.findings, state.profile)
    if state.brief is None:
        return
    state.trace.append("Recommendations: run in code (the agents did not reach this step)")
    if "candidates" not in state.memo:
        state.candidates, state.memo["candidates"] = find_candidates(state.brief, state.profile, state.deps, trace=state.trace.append)
    options = verify(state.brief, state.candidates, state.profile, lambda code: run_check_product(code, state.profile, state.deps, trace=state.trace.append),
                     trace=state.trace.append) if state.candidates else []
    _store(state, options)


def _recommendation_instructions(ctx: RunContextWrapper[State], agent) -> str:
    return f"""You find products in the same category as the one just checked that do better on what was flagged, and fit the user's profile.
{_profile_line(ctx)}

Steps:
1. Call find_candidates_tool.
2. From the candidates, pick up to 3 that are clearly the same kind of product as the original (judge by name and ingredients: for a hazelnut spread, another spread, not biscuits or a chocolate bar). Call verify_candidates with their codes.
3. If none passed and there are other suitable candidates left, call verify_candidates once more with up to 3 of them.
4. Reply. {PRODUCT_TAKEAWAY} Then ONE sentence on the options: how many passed every check and in which category, worded as 'options with fewer flagged ingredients' (or 'as few', when the original was already healthy). If none passed, say so in one sentence. Do not list the options or their ingredients: the page shows them. Never say an option is healthier, better for the user, or that they should switch.

{ADVICE_ONLY}"""


def _product_instructions(ctx: RunContextWrapper[State], agent) -> str:
    return f"""You check a food or drink product and brief the recommendation agent.
{_profile_line(ctx)}

1. Call check_product with the barcode, product name or ingredient list the user gave.
2. If it returned needs_choice, ask the user which product they mean (list the names) and stop. If it returned an error, say so and stop. If product_facts.can_recommend is false (a pasted list has no category, or nothing is flagged and the product fits the profile, so no alternatives are proposed), reply with the takeaway below and stop.
3. Otherwise hand off to the recommendation agent with a brief: category_tag = the most specific of product_facts.categories that still names this kind of product (for Nutella 'en:hazelnut-spreads', not 'en:breakfasts'); category_label = that category in plain words; improve_on = the ingredients with eu_findings or concern evidence.

If you reply yourself: {PRODUCT_TAKEAWAY}

{ADVICE_ONLY}"""


def _router_instructions(ctx: RunContextWrapper[State], agent) -> str:
    return f"""You are the router of an ingredient checker for everyday consumers, and the judge of its claim debates.
{_profile_line(ctx)}

Route every message:
- A barcode, a product name or a pasted ingredient list: hand off to the product agent.
- A health or regulatory question about a food or ingredient ('is X safe?', 'does X cause Y?', 'is X banned in the EU?', 'should I ...?'): run the claim debate below. Never answer it from memory.
- The user states a constraint ('I'm vegan', 'allergic to nuts'): call save_profile.
- A follow-up about results already shown, or small talk: answer briefly from the conversation.

Claim debate:
1. In ONE turn, call build_case with side 'for' and build_case with side 'against', with the claim as the user worded it. They run at the same time.
2. Call review_cases. It moves misfiled findings and returns both cases with each side's reasoning.
3. Judge: read each side's reasoning (or stated rationale) and catch cherry-picking (ignoring retrieved reviews that point the other way, overstating, reasoning toward a conclusion first). Score each side 0-4 by what it cited, then call submit_verdict. If it is rejected, rewrite the summary and submit again.
4. Reply in at most three sentences: open with the verdict ('The evidence is mixed.', 'The evidence mostly supports this claim.', 'The evidence mostly does not support this claim.' or 'The evidence is insufficient.'), then how strong it is and its main limit. Do not list the evidence (the page shows it). If the user demands a yes or no about what they should do, say what the evidence suggests instead. A factual yes or no ('is X banned in the EU?') may be answered directly.

{ADVICE_ONLY}"""


def build_agent(model: str = MODEL) -> Agent[State]:
    """The router, with the rest of the team attached."""
    m, low = _model(model)
    recommender = Agent[State](name="Recommendation agent", instructions=_recommendation_instructions, model=m, model_settings=low,
                               tools=[find_candidates_tool, verify_candidates])
    product = Agent[State](name="Product agent", instructions=_product_instructions, model=m, model_settings=low, tools=[check_product],
                           handoffs=[handoff(recommender, input_type=RecommendationBrief, on_handoff=_on_brief,
                                             tool_description_override="Hand the checked product to the recommendation agent with a brief.")])
    cases = {side: _case_agent(side, model) for side in ("for", "against")}
    rm, router_settings = _model(model, effort="high", parallel=True)
    return Agent[State](name="Router", instructions=_router_instructions, model=rm, model_settings=router_settings,
                        tools=[_build_case_tool(cases), review_cases, submit_verdict, save_profile],
                        handoffs=[handoff(product, tool_description_override="Hand a barcode, product name or ingredient list to the product agent.")])
