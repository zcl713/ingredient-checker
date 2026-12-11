"""Seam: the tools the agent team calls. No model runs here; each tool is invoked the way the SDK invokes it.

The router judges the debate through submit_verdict, which applies the advice-only check and only keeps citations
that were really retrieved. The product agent's brief is checked against the product's own categories."""
import asyncio
import json
from types import SimpleNamespace

from agents.tool_context import ToolContext

from ingredient_checker.agent import State
from ingredient_checker.debate import Case
from ingredient_checker.evidence import Paper
from ingredient_checker.models import Flag, IngredientFinding, IngredientList, Profile
from ingredient_checker.pipeline import ProductResult
from ingredient_checker import team


def call(tool, state, **args):
    ctx = ToolContext(context=state, tool_name=tool.name, tool_call_id="t1", tool_arguments=json.dumps(args))
    return asyncio.run(tool.on_invoke_tool(ctx, json.dumps(args)))


def debated_state(reasoning="thinking about both sides"):
    state = State(profile=Profile(), deps=None, claim="does sugar cause acne?", claim_context="")
    state.cases = {"for": Case("for", "- Sugar may be linked to acne | Limit: small | PMID 1\n- Made up | Limit: x | PMID 99", ["1", "99"], reasoning),
                   "against": Case("against", "- No consistent link | Limit: few trials | PMID 2", ["2"], reasoning)}
    state.claim_papers = {"1": Paper("1", "Sugar and acne", ""), "2": Paper("2", "Diet and acne", "")}
    state.memo["review"] = ([], True)
    return state


VERDICT = dict(conclusion="mixed", for_strength=2, against_strength=2, cherry_picking="none found",
               summary="The evidence is mixed. It rests on few trials.")


def test_the_verdict_needs_the_cases_reviewed_first():
    state = debated_state()
    del state.memo["review"]
    assert "review_cases" in call(team.submit_verdict, state, **VERDICT) and state.debate is None


def test_a_directive_final_answer_is_sent_back_to_the_router_to_rewrite():
    state = debated_state()
    out = call(team.submit_verdict, state, **{**VERDICT, "summary": "You should avoid sugar."})
    assert out.startswith("Rejected") and state.debate is None
    assert call(team.submit_verdict, state, **VERDICT) == "Recorded." and state.debate.verdict.conclusion == "mixed"


def test_after_two_rejections_a_neutral_answer_is_recorded():
    state = debated_state()
    for _ in range(3):
        call(team.submit_verdict, state, **{**VERDICT, "summary": "You should avoid sugar."})
    assert state.debate.verdict.summary.startswith("The evidence is mixed")


def test_only_retrieved_reviews_stay_cited_and_strengths_stay_in_range():
    state = debated_state()
    call(team.submit_verdict, state, **{**VERDICT, "for_strength": 9})
    assert state.debate.for_case.pmids == ["1"] and state.debate.verdict.for_strength == 4


def test_without_reasoning_tokens_the_verdict_says_it_judged_the_stated_rationale():
    state = debated_state(reasoning="")
    call(team.submit_verdict, state, **VERDICT)
    assert not state.debate.reasoning_inspected and "stated rationale" in state.debate.verdict.cherry_picking


def test_the_brief_from_the_product_agent_is_checked_against_the_products_own_categories():
    ilist = IngredientList("barcode", ["sugar", "palm oil"], "Nutella", code="1", categories=["en:sweet-spreads", "en:hazelnut-spreads"], nutriscore="e")
    palm = IngredientFinding("palm oil", flags=[Flag("literature_concern", 2, "https://pubmed.ncbi.nlm.nih.gov/1/", "LDL")])
    state = State(profile=Profile(), deps=None, product=ProductResult(ilist, [IngredientFinding("sugar"), palm]))
    asyncio.run(team._on_brief(SimpleNamespace(context=state), team.RecommendationBrief(
        category_tag="en:cookies", category_label="cookies", improve_on=["sugar"])))
    assert state.brief.category_tag == "en:hazelnut-spreads" and state.brief.improve_on == ["palm oil"]


def test_verify_takes_only_codes_that_were_candidates_and_at_most_two_rounds_and_a_bad_code_costs_no_round(monkeypatch):
    from ingredient_checker.recommend import build_brief
    ilist = IngredientList("barcode", ["sugar"], "Nutella", code="1", categories=["en:hazelnut-spreads"])
    flagged = [IngredientFinding("sugar", flags=[Flag("literature_concern", 2, "https://pubmed.ncbi.nlm.nih.gov/1/", "c")])]
    state = State(profile=Profile(), deps=None, brief=build_brief(ilist, flagged, Profile()))
    state.memo["candidates"] = ["en:hazelnut-spreads"]
    assert "None of those codes" in call(team.verify_candidates, state, codes=["404"])
    monkeypatch.setattr(team, "verify", lambda *a, **k: [])
    state.candidates = [SimpleNamespace(code="7"), SimpleNamespace(code="8")]
    call(team.verify_candidates, state, codes=["7"])
    call(team.verify_candidates, state, codes=["8"])
    assert "No more research rounds" in call(team.verify_candidates, state, codes=["7", "8"])
