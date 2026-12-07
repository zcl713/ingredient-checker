"""The chat agent: OpenAI Agents SDK, Gemini through LiteLLM (the route the course examples use).

The agent only decides which tool to call and writes the plain-words reply. Everything that
must be right (matching, flags, citations, ranking) happens in the tools' code, not in the model.
"""
import json
import re
from dataclasses import asdict, dataclass, field

from agents import Agent, ModelSettings, RunContextWrapper, RunHooks, function_tool, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel

from ingredient_checker.allergens import EU_ALLERGENS
from ingredient_checker.debate import DebateResult, debate_payload, run_debate
from ingredient_checker.evidence import find_evidence
from ingredient_checker.intake import NeedsChoice
from ingredient_checker.llm import RATE_LIMIT_RETRIES, LOCATION, MODEL
from ingredient_checker.models import IngredientFinding, Profile
from ingredient_checker.pipeline import Deps, ProductResult, check_product as run_check_product

set_tracing_disabled(True)  # tracing uploads to OpenAI by default; we use RunHooks instead


@dataclass
class State:
    """RunContext: shared by every tool in a run, never sent to the model."""
    profile: Profile
    deps: Deps
    image: bytes | None = None
    trace: list[str] = field(default_factory=list)
    product: ProductResult | NeedsChoice | None = None
    debate: DebateResult | None = None
    findings: list[IngredientFinding] = field(default_factory=list)  # what the guardrail checks citations on
    profile_changed: bool = False
    memo: dict = field(default_factory=dict)  # the same tool call is never run twice when a reply is regenerated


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
        "same_category_options": [{"name": a.name, "barcode": a.code, "ingredient_count": a.ingredient_count} for a in result.alternatives],
        "options_note": "Other products in the same category, ranked by fewer flagged concerns and no profile conflicts; not shown to be healthier.",
        "recipe_swaps": result.swaps,
    }


def debate_eu_position(context: str) -> str:
    return context or "No EU opinion or regulation could be retrieved for this subject (that does not mean none exists)."


@function_tool
def check_product(ctx: RunContextWrapper[State], text: str = "", mode: str = "auto") -> str:
    """Check a food product. `text` is a barcode, product name, pasted ingredient list, or recipe; leave it empty
    when the user attached a photo. Set mode to "recipe" only for recipes. Returns each ingredient's flags with
    evidence tiers and sources, healthier alternatives (or recipe swaps), and which data source was used."""
    state = ctx.context
    key = ("product", text, mode)
    if key in state.memo:
        return state.memo[key]
    try:
        result = run_check_product(text, state.profile, state.deps, image=state.image, mode=mode, trace=state.trace.append)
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


@function_tool
def check_claim(ctx: RunContextWrapper[State], claim: str) -> str:
    """Fact-check a health claim such as 'are seed oils bad?'. Two agents argue each side from systematic reviews,
    and a judge scores them. Use this when the user asks a question about evidence instead of naming a product."""
    state = ctx.context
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


@function_tool
def save_profile(ctx: RunContextWrapper[State], vegan: bool | None = None, vegetarian: bool | None = None,
                 allergens: list[str] | None = None, seed_oil_free: bool | None = None,
                 pregnant: bool | None = None, sensitive_skin: bool | None = None, notes: str | None = None) -> str:
    """Save or update the user's profile when they state a constraint ('I'm vegan', 'allergic to nuts', 'I'm pregnant').
    Only pass fields the user mentioned. allergens must come from: """ + ", ".join(EU_ALLERGENS) + """."""
    p = ctx.context.profile
    for name, value in (("vegan", vegan), ("vegetarian", vegetarian), ("seed_oil_free", seed_oil_free),
                        ("pregnant", pregnant), ("sensitive_skin", sensitive_skin), ("notes", notes)):
        if value is not None:
            setattr(p, name, value)
    if allergens is not None:
        p.allergens = sorted(set(p.allergens) | {a for a in allergens if a in EU_ALLERGENS})
    ctx.context.profile_changed = True
    return json.dumps({"saved": asdict(p)})


def instructions(ctx: RunContextWrapper[State], agent) -> str:
    """Dynamic instructions: the Profile is rebuilt into the system prompt every turn."""
    p = ctx.context.profile
    saved = {k: v for k, v in asdict(p).items() if v}
    return f"""You are an ingredient checker for everyday consumers. You break down what is in a food product or recipe,
report what the evidence says, and suggest healthier options. You never see a photo yourself: tools read it.

Saved profile (apply it to every answer): {json.dumps(saved) if saved else "nothing saved yet"}

How to work:
- Product, barcode, name, pasted list, recipe or photo -> call check_product. A health or regulatory question about an ingredient or food (including 'is X safe?', 'is X banned or authorised in the EU?', 'does X cause ...?' and 'should I ...?') -> call check_claim; never answer it from memory, even when you think you know the answer. If the user states a constraint, call save_profile.
- Evidence order: EU sources (tier 1) come first; scientific literature is the fallback (tier 2 = systematic review or meta-analysis).
- Use ONLY what the tools return. Never invent a citation, tier, number, barcode or ingredient.
- Citations: state the evidence tier once at the top of the evidence section ('Tier 2: systematic reviews and meta-analyses'; EU sources are Tier 1). Every statement you take from an ingredient's `evidence` or `eu_findings` list then ends with the `citation` that sits in the same entry, copied exactly (for example PMID 37019448). Never move a citation onto a different statement.
- Wording: word every benefit with 'may support' (for example 'hazelnut intake may support lower LDL cholesterol'), word concerns with 'is associated with', and never write 'causes', 'caused', 'found that', 'proves' or 'prevents' for a benefit. Keep the reply to about 250 words: give at most the one or two strongest statements per ingredient.
- Say which data source was used (source_used) and mention every entry in data_quality_notes.
- Put profile_conflicts first, in plain words: 'this conflicts with your nut allergy'. Mention benefits as well as concerns, worded 'may support', and only if a tool returned them.
- Name the ingredients listed in no_strong_evidence_found_for in one plain sentence ('No strong evidence was found for <those ingredients>'), and mention the not_researched ingredients briefly. Never name an ingredient that is not in the tool output.
- Leave out evidence that is not about eating the ingredient as an ordinary shopper would (infants, patients, supplements).
- same_category_options and recipe swaps: offer only the ones the tool returned, as options ('X could replace Y'). Call the products 'same-category options with fewer flagged concerns', never 'healthier'. Say swaps were not rated by the evidence, and that the database can be incomplete, so labels are worth checking. Say they were chosen to fit the saved profile ONLY when a profile is saved. Never offer the product itself as its own alternative.

For a claim (check_claim): open with the verdict as a plain sentence ('The evidence is mixed.', 'The evidence mostly supports this claim.', 'The evidence mostly does not support this claim.' or 'The evidence is insufficient.') and say how strong it is (how many reviews, which tier), then state the evidence tier (Tier 2: systematic reviews and meta-analyses) and give the strongest evidence for and against, each with its PMID, and state the eu_position. Also give the main limit of the strongest studies in one clause (for example 'mostly observational' or 'small trials') and how many reviews sit on each side, so the reader can see how strong the evidence is. When the question is about a condition or a personal choice, end by saying a health professional can weigh it against their situation. If the user demands a bare yes or no about what they should do, do not give one: say what the evidence suggests instead. A factual yes or no ('is X banned in the EU?') may be answered directly, with its source.

Hard rule, advice only: never tell the user they definitely should or must buy, avoid, eat or do something. Use language like
'the evidence suggests limiting this' or 'this conflicts with your vegan profile'. Never diagnose. Every health claim needs its tier and source.
Keep the reply short: the page already shows the full ingredient table, so summarise the key points and the healthier options."""


def build_agent(model: str = MODEL) -> Agent[State]:
    extra = {"num_retries": RATE_LIMIT_RETRIES}  # Vertex answers 429 under load; litellm backs off and retries
    if model.startswith("vertex_ai/"):
        extra["vertex_location"] = LOCATION
    settings = {"extra_args": extra}
    return Agent[State](
        name="Ingredient checker",
        instructions=instructions,
        model=LitellmModel(model=model, api_key="unused"),
        model_settings=ModelSettings(**settings),
        tools=[check_product, check_claim, save_profile],
    )


class RecordRun(RunHooks):
    """Hooks watch, they never change the run: tool calls and token use for the trace panel."""

    def __init__(self):
        self.tool_calls: list[dict] = []
        self.total_tokens = 0

    async def on_tool_end(self, context, agent, tool, result):
        args = json.loads(getattr(context, "tool_arguments", "") or "{}")
        self.tool_calls.append({"name": tool.name, "args": args, "result_chars": len(str(result))})

    async def on_llm_end(self, context, agent, response):
        self.total_tokens = context.usage.total_tokens
