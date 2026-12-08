"""The web app: one FastAPI service serving the page and the chat endpoint (Cloud Run friendly)."""
import asyncio
import base64
import os
import uuid
from dataclasses import asdict, fields
from pathlib import Path

from agents import Runner, SQLiteSession
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ingredient_checker.alternatives import why_better
from ingredient_checker.agent import RecordRun, State, build_agent, debate_eu_position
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
    image_b64: str | None = None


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
            "resolved": resolved_label(p.ingredients),
            "findings": [{"ingredient": f.label_name, "matched_as": f.name, "flags": _flags(f.flags), "summary": f.summary, "takeaway": row_takeaway(f),
                          "tier": f.tier, "sources": f.sources} for f in p.findings],
            "alternatives": [{"name": a.name, "barcode": a.code, "flags": _flags(a.flags), "ingredient_count": a.ingredient_count, "unresearched": a.unresearched,
                              "why": why_better(unique_flags([fl for f in p.findings for fl in f.flags]), len(p.ingredients.label_names), a)} for a in p.alternatives],
            "swaps": p.swaps, "not_researched": p.unresearched,
        }
    d = state.debate
    if d:
        cases = {k: {"argument": c.argument, "pmids": c.pmids} for k, c in (("for", d.for_case), ("against", d.against_case))}
        out["debate"] = {"claim": d.claim, **cases, "papers": d.papers, "verdict": d.verdict.model_dump(), "reasoning_inspected": d.reasoning_inspected,
                         "eu_position": debate_eu_position(d.eu_position)}
    return out


@app.get("/api/health")
def health():
    return {"ok": True, "model": llm.model}


@app.post("/api/chat")
async def chat(req: ChatRequest):
    session_id = req.session_id or str(uuid.uuid4())
    session = sessions.setdefault(session_id, SQLiteSession(session_id))
    state = State(profile=_profile(req.profile), deps=deps, image=base64.b64decode(req.image_b64) if req.image_b64 else None)
    hooks = RecordRun()
    before = dict(llm.usage)
    message = req.message.strip() or "(I attached a photo)"

    def generate(feedback: str | None) -> str:
        text = message if not feedback else f"{message}\n\n[Reviewer feedback on your previous draft: {feedback}]"
        return asyncio.run(Runner.run(agent, text, session=session, context=state, hooks=hooks)).final_output

    def check(reply: str):
        result = check_reply(reply, state.findings, llm, question=message)
        state.trace.append(f"Guardrail: {'pass' if result.ok else 'blocked, regenerating: ' + result.feedback}")
        return result

    try:
        reply, attempts, passed = await asyncio.to_thread(run_guarded, generate, check)
    except Exception as e:  # noqa: BLE001 - the page should show the failure, not hang
        return {"session_id": session_id, "reply": f"Something went wrong while checking that ({type(e).__name__}: {e}).",
                "profile": asdict(state.profile), "profile_changed": False, "trace": state.trace, "tool_calls": hooks.tool_calls, "error": True}
    usage = {k: llm.usage[k] - before[k] for k in llm.usage}
    return {"session_id": session_id, "reply": canonical_links(reply), "guardrail": {"attempts": attempts, "passed": passed},
            "profile": asdict(state.profile), "profile_changed": state.profile_changed,
            "trace": state.trace, "tool_calls": hooks.tool_calls,
            "tokens": {"agent": hooks.total_tokens, "pipeline_prompt": usage["prompt_tokens"], "pipeline_completion": usage["completion_tokens"], "model_calls": usage["calls"]},
            **_serialize(state)}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
