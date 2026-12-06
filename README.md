# Ingredient Checker

An agent for everyday consumers who want healthier choices. Give it a barcode, a product name, a pasted ingredient list, a recipe, or a photo of a label. It breaks down what is in the product, flags each ingredient against your saved profile (vegan, allergies, seed-oil-free, pregnancy...), reports what the evidence says with an **evidence tier** and a source, and suggests healthier options. Ask "are seed oils bad?" and two agents argue both sides from systematic reviews while a judge scores them.

Evidence order: **EU sources first** (EFSA opinions, EU allergen law), then **systematic reviews and meta-analyses** from PubMed where the EU is silent. All output is advice, never an instruction.

**Deployed agent:** _add the Cloud Run URL here after deploying (also in `submission.json`)._

## Run it locally

```bash
pip install -r requirements.txt          # Python 3.11+
cp .env.example .env                     # .env is git-ignored (it holds your settings); set GOOGLE_CLOUD_PROJECT in it
gcloud auth application-default login    # Gemini runs on Vertex AI, as in the course examples
PYTHONPATH=src uvicorn ingredient_checker.app:app --port 8080
```

Tests and evals: `python -m pytest` and `python evals/run.py` (add `--llm` for the model-graded parts).

## Three tasks for the grader

First, in the left panel set your profile: tick **Vegan** and the **nuts** allergy. It is saved in your browser.

1. **Barcode against a profile.** Type `3017620422003` and press Check.
   You should see: the source line "Open Food Facts barcode 3017620422003 (Nutella)"; a note that the English ingredient list looked incomplete and the French list was used and translated; **hazelnuts** flagged as a profile conflict (EU allergen: nuts); **skimmed milk powder** and **whey** flagged as not vegan; and a "Healthier options" table of up to three same-category products with none of those conflicts. Open "Trace" to see the tool calls.
2. **Recipe.** Paste: `200 g flour, 2 eggs, 250 ml milk, 1 tbsp sugar, a pinch of salt, butter for frying`.
   You should see the source "recipe, split by the model"; eggs, milk and butter flagged as not vegan; and a "Possible swaps" table with substitutes that pass the same profile check.
3. **Claim debate.** Type `Are seed oils bad for you?`.
   You should see a "For" and an "Against" column, each citing PubMed systematic reviews (links) with tier 2, a judge verdict with a 0-4 strength for each side, "Reasoning inspected: yes", and a cherry-picking note.

Every reply passes the advice-only guardrail first. The Trace panel shows how many attempts it took.

## Concepts and where they live

| Concept (group) | File |
|---|---|
| Tool calls (Tools and Harnesses) | `src/ingredient_checker/agent.py` (`check_product`, `check_claim`, `save_profile`); live sources in `sources.py` |
| Guardrails | `src/ingredient_checker/guardrail.py` (Check 1 deterministic, citation rule, Check 2 model); used in `app.py` |
| Structured output | `src/ingredient_checker/llm.py` (pydantic schemas), `models.py` |
| RunContext / state | `agent.py` (`State`) |
| Hooks | `agent.py` (`RecordRun`) |
| Dynamic instructions | `agent.py` (`instructions`, rebuilt from the profile each turn) |
| Named entity matching | `src/ingredient_checker/matching.py`, `scripts/build_taxonomy.py`, `data/ingredients.sqlite` |
| Parallel fan-out | `debate.py` (two debaters at once), `pipeline.py` (evidence lookups) |
| Generator / critic | `debate.py` (debaters generate, judge critiques) |
| Inspecting reasoning tokens | `debate.py`, `llm.py` (`reasoned`) |
| Dynamic reasoning effort | `llm.py` (`effort`): low for intake and extraction, high for debate and judge |
| Memory across sessions | `static/index.html` (profile in `localStorage`), `agent.py` (`save_profile`); see `docs/adr/0002` |
| Context trimming | `sources.py` (`trim_opinion` cuts a 1 MB EFSA opinion to about 2,000 tokens) |
| Offline eval suite | `evals/run.py` and `evals/*.jsonl` |

## Data sources

All public, none needs a key except an optional PubMed one: Open Food Facts (products, additive taxonomy), the EU data platform (Union list of food additives, register of authorised health claims, the 14 allergens), Europe PMC (EFSA opinion full text), and PubMed (systematic reviews and meta-analyses). `python scripts/build_taxonomy.py` rebuilds `data/ingredients.sqlite` from them; `python scripts/check_sources.py` checks they are reachable.

## Design records

`GLOSSARY.md` defines the domain terms. `docs/adr/` records the architecture decisions. `notes/design-facts.md` logs measurements and what went wrong while building.
