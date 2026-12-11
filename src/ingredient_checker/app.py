"""The web app: one FastAPI service serving the page and the chat endpoint (Cloud Run friendly)."""
import asyncio
import os
import uuid
from dataclasses import asdict, fields
from pathlib import Path

from agents import ModelBehaviorError, Runner, SQLiteSession
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ingredient_checker.agent import RecordRun, State, debate_eu_position, route_message, run_claim
from ingredient_checker.pipeline import ProductResult
from ingredient_checker.recommend import brief_dict, option_dict
from ingredient_checker.team import build_agent, recommend_in_code
from ingredient_checker.guardrail import canonical_links, check_reply, run_guarded
from ingredient_checker.health_claims import HealthClaims
from ingredient_checker.intake import NeedsChoice
from ingredient_checker.llm import GeminiLLM
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import Profile, unique_flags
from ingredient_checker.presentation import resolved_label, row_takeaway
from ingredient_checker.pipeline import Deps
from ingredient_checker.sources import EuropePMC, OpenFoodFacts, PubMed

STATIC = Path(__file__).parent / "static"

llm = GeminiLLM()
deps = Deps(off=OpenFoodFacts(), opinions=EuropePMC(), reviews=PubMed(api_key=os.environ.get("NCBI_API_KEY")),
            matcher=load_matcher(), llm=llm, claims=HealthClaims.load())
agent = build_agent()
sessions: dict[str, SQLiteSession] = {}  # conversation history only; the Profile lives in the browser

app = FastAPI(title="Ingredient Checker")


class ChatRequest(BaseModel):
    message: str = ""
    session_id: str | None = None
    profile: dict = {}


def _profile(raw: dict) -> Profile:
    names = {f.name for f in fields(Profile)}
    return Profile(**{k: v for k, v in raw.items() if k in names})


def _flags(flags):
    return [{"kind": f.kind, "tier": f.tier, "source": f.source, "note": f.note, "design": f.design, "population": f.population} for f in unique_flags(flags)]


def _serialize(state: State) -> dict:
    out: dict = {}
    p = state.product
    if isinstance(p, NeedsChoice):
        out["needs_choice"] = p.options
    elif p is not None:
        out["product"] = {
            "name": p.ingredients.product_name, "source": p.ingredients.source, "notes": p.ingredients.notes,
            "brand": p.ingredients.brand, "nutriscore": p.ingredients.nutriscore, "nova": p.ingredients.nova,
            "resolved": resolved_label(p.ingredients),
            "findings": [{"ingredient": f.label_name, "matched_as": f.name, "flags": _flags(f.flags), "summary": f.summary, "takeaway": row_takeaway(f),
                          "tier": f.tier, "sources": f.sources} for f in p.findings],
            "not_researched": p.unresearched,
        }
    d = state.debate
    if d:
        cases = {k: {"argument": c.argument, "pmids": c.pmids} for k, c in (("for", d.for_case), ("against", d.against_case))}
        out["debate"] = {"claim": d.claim, **cases, "papers": d.papers, "verdict": d.verdict.model_dump(), "reasoning_inspected": d.reasoning_inspected, "moved": d.moved, "moved_texts": d.moved_texts, "side_checked": d.side_checked,
                         "eu_position": debate_eu_position(d.eu_position)}
    r = state.recommendations
    if r:
        b = r.brief
        out["recommendations"] = {
            "category": b.category_label, "category_tag": b.category_tag, "already_healthy": b.already_healthy,
            "original": {"name": b.original_name, "nutriscore": b.original.nutriscore, "nova": b.original.nova,
                         "flagged": list(b.original.flagged)},
            "must_fit": b.profile_summary, "searched": r.searched, "note": r.note, "rule": brief_dict(b)["rule"],
            "options": [option_dict(o) for o in r.options],
        }
    return out


def _conflicts(state: State) -> bool:
    return isinstance(state.product, ProductResult) and any(x.kind == "profile_conflict" for f in state.product.findings for x in f.flags)


def _backstop(state: State, message: str) -> None:
    """Whatever the agents decided, a claim gets its debate and a checked product gets its recommendations."""
    if state.route == "claim" and state.debate is None:
        state.trace.append("Backstop: the router did not finish the debate, so it ran in code")
        run_claim(state, message)
    if isinstance(state.product, ProductResult) and state.recommendations is None:
        recommend_in_code(state)


@app.get("/api/health")
def health():
    return {"ok": True, "model": llm.model}


@app.post("/api/chat")
async def chat(req: ChatRequest):
    session_id = req.session_id or str(uuid.uuid4())
    session = sessions.setdefault(session_id, SQLiteSession(session_id))
    state = State(profile=_profile(req.profile), deps=deps)
    hooks = RecordRun()
    before = dict(llm.usage)
    message = req.message.strip()
    # A barcode always gets its ingredient breakdown and a health question always gets the debate, whatever the model decides.
    await asyncio.to_thread(route_message, state, message)

    def generate(feedback: str | None) -> str:
        text = message if not feedback else f"{message}\n\n[Reviewer feedback on your previous draft: {feedback}]"
        try:
            return asyncio.run(Runner.run(agent, text, session=session, context=state, hooks=hooks)).final_output
        except ModelBehaviorError as e:
            # Seen live: with an earlier product check in the history, the router called the product agent's tool itself.
            # One retry without the history; the stored product and claim results are reused, so no work is repeated.
            state.trace.append(f"Agent error, retrying without the chat history: {e}")
            return asyncio.run(Runner.run(agent, text, context=state, hooks=hooks)).final_output

    def check(reply: str):
        result = check_reply(reply, state.findings, llm, question=message)
        state.trace.append(f"Guardrail: {'pass' if result.ok else 'blocked, regenerating: ' + result.feedback}")
        return result

    try:
        reply, attempts, passed = await asyncio.to_thread(run_guarded, generate, check)
    except Exception as e:  # noqa: BLE001 - the page should show the failure, not hang
        if state.route:  # the breakdown or the debate already ran in code: show it rather than an error
            state.trace.append(f"Agent run failed ({type(e).__name__}); showing the results computed in code")
            await asyncio.to_thread(_backstop, state, message)
            reply = ("Here is what the sources say about that claim." if state.route == "claim"
                     else "Here is the ingredient breakdown." + (" This product conflicts with your profile." if _conflicts(state) else ""))
            return {"session_id": session_id, "reply": reply, "guardrail": {"attempts": 0, "passed": True},
                    "profile": asdict(state.profile), "profile_changed": state.profile_changed, "trace": state.trace,
                    "tool_calls": hooks.tool_calls, "agents": state.agents, **_serialize(state)}
        return {"session_id": session_id, "reply": f"Something went wrong while checking that ({type(e).__name__}: {e}).",
                "profile": asdict(state.profile), "profile_changed": False, "trace": state.trace, "tool_calls": hooks.tool_calls, "error": True}
    await asyncio.to_thread(_backstop, state, message)
    usage = {k: llm.usage[k] - before[k] for k in llm.usage}
    return {"session_id": session_id, "reply": canonical_links(reply), "guardrail": {"attempts": attempts, "passed": passed},
            "profile": asdict(state.profile), "profile_changed": state.profile_changed,
            "trace": state.trace, "tool_calls": hooks.tool_calls, "agents": state.agents,
            "tokens": {"agent": hooks.total_tokens, "pipeline_prompt": usage["prompt_tokens"], "pipeline_completion": usage["completion_tokens"], "model_calls": usage["calls"]},
            **_serialize(state)}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})  # the page and the API change together
