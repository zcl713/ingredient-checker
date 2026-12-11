# Ingredient Checker

An agent for everyday consumers who want healthier choices. Give it a barcode, a product name, or a pasted ingredient list. It breaks down what is in the product, flags each ingredient against your saved profile (vegan, allergies, seed-oil-free, pregnancy...), and reports what the evidence says with a source. It then compares it with products in the same category that have fewer flagged ingredients and fit your profile. Ask "are seed oils bad?" and two agents argue both sides from systematic reviews while the router agent judges them.

Evidence order: **EU sources first** (EFSA opinions, EU allergen law), then **systematic reviews and meta-analyses** from PubMed where the EU is silent. All output is advice, never an instruction.

**Deployed agent:** https://ingredient-checker-git-985565392273.northamerica-northeast1.run.app

## Three tasks for the grader

Before the first two tasks, set the profile in the left panel. It is saved in your browser.

1. **Barcode with better alternatives.** Tick **Vegan** and the **nuts** allergy, then type `009800895250` (Nutella) and press Check. About 30 seconds.
   You should see that it conflicts with your profile, then the ingredient breakdown: each ingredient underlined by what the evidence says (red: high risk, amber: risk, green: benefit, grey: no strong evidence), the Nutri-Score and NOVA tags, and the findings with their sources. Below it, a **Better alternatives** card lists products from the same category that fit your profile and have fewer flagged ingredients. Press **Check this one** on an alternative to get the same breakdown for it (an alternative with nothing flagged gets no alternatives of its own).
2. **A product with no suitable alternative.** Keep **Vegan** ticked (or tick the **milk** allergy instead), then type `689544083009` (Fage 5% Greek Yogurt). About 30 seconds.
   You should see the ingredient breakdown and that it conflicts with your profile, and the Better alternatives card saying none of the Greek-style yogurts found fits your profile: they are all dairy.
3. **Claim debate.** Type `Does excessive sugar intake give you acne?` and press Check. About 2 minutes.
   You should see an "Evidence for" and an "Evidence against" column, each built by its own agent from PubMed systematic reviews and meta-analyses, with links to the papers. Below them, the router agent's **Final answer** (supported, mixed or not supported), with a cherry-picking check.

Every reply passes the advice-only guardrail. The **Trace** panel under each answer shows which agents ran, in order, their tool calls, and the tokens used.

## Run it locally

```bash
pip install -r requirements.txt          # Python 3.11+
cp .env.example .env                     # .env is git-ignored; set GOOGLE_CLOUD_PROJECT in it
gcloud auth application-default login    # Gemini runs on Vertex AI
PYTHONPATH=src uvicorn ingredient_checker.app:app --port 8080
```

Tests: `python -m pytest`.

## Tests

`python -m pytest` runs the unit tests at each seam: intake, ingredient matching, evidence, guardrail, the recommendation gates, the agent tools and routing.

## Concepts and where they live

| Concept (group) | File |
|---|---|
| Router agent with handoffs (Multi-agent) | `src/ingredient_checker/team.py` (`build_agent`): Router -> Product agent -> Recommendation agent |
| Handoff with structured input (Multi-agent) | `team.py` (`RecommendationBrief`, `_on_brief`); the brief is checked in `recommend.py` (`build_brief`) |
| Agents as tools, parallel fan-out | `team.py` (`build_case`: the "for" and "against" case-builder agents run in the same turn, each searching PubMed itself) |
| Generator / critic, agent as judge | `team.py` (`review_cases`, `submit_verdict`): the router judges the two cases |
| Inspecting reasoning tokens | `team.py` (`_reasoning_text`): the judge reads each case builder's reasoning tokens, or says it only had their stated rationale |
| Tool calls (Tools and Harnesses) | `team.py` (`check_product`, `find_candidates_tool`, `verify_candidates`, `search_reviews`); `agent.py` (`save_profile`); live sources in `sources.py` |
| Guardrails | `guardrail.py` (Check 1 deterministic, citation rule, Check 2 model), used in `app.py`; `submit_verdict` applies the advice-only check to the final answer |
| Deterministic gates around agents | `recommend.py` (the four recommendation gates); `app.py` (`_backstop`: a claim always gets its debate and a checked product its recommendations) |
| Structured output | `llm.py` (pydantic schemas), `team.py` (`CaseOutput`), `models.py` |
| RunContext / state | `agent.py` (`State`) |
| Hooks | `agent.py` (`RecordRun`: tool calls, agents, handoffs, tokens) |
| Dynamic instructions | `team.py` (each agent's instructions are rebuilt from the profile each turn) |
| Named entity matching | `matching.py`, `scripts/build_taxonomy.py`, `data/ingredients.sqlite`; category tree in `data/category_parents.json` (`scripts/build_categories.py`) |
| Dynamic reasoning effort | `team.py` (`_model`): high for the router and case builders, default for the product and recommendation agents; `llm.py` (`effort`) |
| Memory across sessions | `static/index.html` (profile in `localStorage`), `agent.py` (`save_profile`); see `docs/adr/0002` |
| Context trimming | `sources.py` (`trim_opinion` cuts a 1 MB EFSA opinion to about 2,000 tokens) |

## Data sources

All public, none needs a key except an optional PubMed one: Open Food Facts (products, additive taxonomy), the EU data platform (Union list of food additives, register of authorised health claims, the 14 allergens), Europe PMC (EFSA opinion full text), and PubMed (systematic reviews and meta-analyses). `python scripts/build_taxonomy.py` rebuilds `data/ingredients.sqlite` from them; `python scripts/check_sources.py` checks they are reachable.

## Design records

`GLOSSARY.md` defines the domain terms. `docs/adr/` records the architecture decisions. `notes/design-facts.md` logs measurements and what went wrong while building.
