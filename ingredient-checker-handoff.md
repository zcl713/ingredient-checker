# Ingredient Checker: hand-off for Claude Code

Read this first. It covers the concept, the functionality, the class concepts to hit, the data sources, and the hard constraints. **Architecture, stack and file layout are deliberately left to you.** Where this file says "decided", do not reopen it. Where it says "open", make a sensible call and record it.

> **Scope change (2026-12):** the project is now food and drink only. Removed: recipes and ingredient swaps, photo input, cosmetics, retailer pages, and the same-category "healthier options" feature. Inputs are barcode, product name or a pasted ingredient list. Outputs are the ingredient breakdown and the claim debate. Sections below that mention the removed items are kept as the original brief.

## 1. Concept

A personal ingredient checker for everyday consumers who want to make healthier choices. The user is buying food or cosmetics, cooking a recipe, or wondering whether a health claim is true. The agent breaks down what is in the thing, reports what the evidence says, and proposes healthier options.

Healthier is defined by evidence, in this order (decided):
1. **EU regulation and EU safety opinions come first.** The user trusts that the EU did its due diligence (EFSA for food, SCCS and CosIng for cosmetics).
2. **Only where the EU does not cover an ingredient or a question, fall back to scientific literature** (PubMed systematic reviews and meta-analyses).

## 2. Inputs (all five, decided)

Pasted ingredient list, recipe, product name, photo, barcode.

Normalize every input into one clean ingredient list before analysis, so five inputs are one front step and not five features.

- Barcode or product name: look up Open Food Facts (food) or Open Beauty Facts (cosmetics).
- Product pages: scrape retailer sites for the ingredient list (Sephora, supermarkets). The user has approved this and it is not a published assignment. It is the least reliable source because of bot protection, so the order is: database lookup, then retailer scrape, then a pasted list or photo as the user's fallback. Fail soft and say which source was used.
- Photo: a vision model reads the label text or barcode.
- Recipe: split it into ingredients.

## 3. Outputs

1. **Breakdown:** each ingredient in plain words, including hidden names (E-numbers, INCI names, "casein" meaning dairy), flagged against the user's profile.
2. **Findings:** for each flagged ingredient, what EU sources say and what the literature says, each labeled with an evidence tier.
3. **Healthier options (core, not a bonus):** better products in the same category, or ingredient swaps for a recipe.
4. **Fact-check mode:** a question such as "are seed oils bad?" skips the product steps and goes to the evidence, showing both sides with tiers.

### Ranking rule for "healthier" (decided)
1. Drop anything that conflicts with the user's profile.
2. Fewer ingredients that the EU bans, restricts or raises a safety concern about ranks higher.
3. For ingredients the EU does not cover, fewer concerns backed by tier 2 evidence ranks higher.

### Evidence tiers (proposed, user liked tiers, exact definitions are yours to confirm)
- Tier 1: EU ban, limit or safety opinion
- Tier 2: systematic review or meta-analysis
- Tier 3: single trial
- Tier 4: observational or animal studies
- If nothing strong exists, say so plainly. Never invent a citation.

## 4. Personalization and memory

A saved user profile (vegan, allergies such as nuts, seed-oil-free, pregnancy, sensitive skin, and so on) is captured once and applied to every answer, **across sessions**. Memory across sessions is a class concept (see section 6).

## 5. Guardrails (decided, hard rule)

All output is advice. The agent must **never** tell a consumer they definitely should buy something or definitely should not, or that they must or must not do something. Use language like "the evidence suggests limiting this" or "this conflicts with your nut allergy." Every health claim needs a citation. No medical diagnosis. Implement this as an automatic check on every answer, plus a test in the eval suite.

## 6. Class concepts to hit

Course rule: at least 3 concepts from at least 2 groups. The user is solo. Aim for the core list; each concept must map to a specific file in the README.

**Core (must work for the demo)**
| Concept | Group | Where it shows up |
|---|---|---|
| Tool calls | Tools and harnesses | Barcode lookup, scrape, EU fetch, PubMed search |
| Guardrails | Tools and harnesses | Advice-only language check (section 5) |
| Structured output | Tools and harnesses | Per-ingredient result: name, flag, evidence tier, source |
| RunContext / state | Tools and harnesses | User profile and current product shared by tools and agents |
| Entity matching | Text2SQL group | Map messy label names ("CI 77891", "titanium dioxide", "E171") to one official EU record via a local lookup table |
| Claim debate (parallel fan-out + generator/critic) | Multi-agent | A "for" agent and an "against" agent build cases from PubMed at the same time; a judge scores them by evidence tier |
| Reasoning inspection | Reasoning | The judge reads each debater's reasoning, not just its argument, to catch cherry-picking. **Requires a model that returns its reasoning** |
| Memory across sessions | Memory and context | The saved profile |
| Context trimming / summarization | Memory and context | Long EFSA opinions are trimmed before going into context |
| Offline eval suite | Evaluation | About 20 products with known correct flags, plus claim cases, scored by a script with deterministic checks |

**Stretch (only if working and mapped to a file)**
- Dynamic reasoning effort (low for a barcode lookup, high for the debate)
- Deferred tool loading (cosmetic tools load only for cosmetics)
- Model-as-judge evals with a rubric

**Dropped (decided)**
- RAG, indexing, reranking, hybrid search. Instead, fetch EU opinions on demand by tool call and load the findings into context. A disk cache for speed and reliability is fine but is not claimed as a concept.
- Hooks, dynamic instructions, watchlist / background agent.

## 7. Data sources

Decided sources. **Access is unverified.** The planning sandbox's proxy blocked every data host, so none of these was tested. First task: write a small script that checks each source and prints pass or fail, run it from the user's machine or the deployed service, and adapt if something fails.

- **Open Food Facts and Open Beauty Facts:** barcodes, product names, ingredient lists, similar products (for alternatives).
- **EU lookup tables (load into a small local SQL database for entity matching):** CosIng (cosmetic ingredients, other names, bans and limits), EU food additives database (E-numbers), EFSA OpenFoodTox (intake limits), the EU list of 14 allergens. Download availability for CosIng was not confirmed.
- **EU opinions (fetched on demand, not indexed):** EFSA opinions for food additives, SCCS opinions for cosmetics. Cover a curated set of the most-asked ingredients first: sweeteners, colorants, preservatives, UV filters, parabens.
- **PubMed:** live, restricted to systematic reviews and meta-analyses, used when the EU does not cover an ingredient and in the claim debate.
- **Retailer sites:** see section 2.

## 8. Hard constraints from the assignment

- **Due:** repo URL on CourseWorks by **Wed 2026-12-09, 11:59 pm**. Presentation **Thu 2026-12-10** in class: 4 min plus 1 min Q&A, live demo, shark-tank pitch.
- Deploy on **GCP Cloud Run with continuous deployment from GitHub**, kept running until grades are out. **Graders wait up to 5 minutes per task**, so keep each demo path well inside that, and cache the demo products.
- Repo root must contain `README.md` (description, deploy link, 3 grader tasks with exact steps and expected results, each concept mapped to a file), `DESIGN.md`, and `submission.json` with `{"deploy_url", "authors": [UNIs/emails]}`.
- Private repo is fine. Add collaborators: `codeboi07`, `bhuvighosh3`, `nniishhh`, `x`.
- **DESIGN.md must be hand-written by the student with no AI** (checked with Pangram), 1,000 words max. Sections: User story, Design, Evaluation, Token cost, Metrics, Risks. **Do not write or draft DESIGN.md.** You may keep a separate scratch file of facts the student can use, such as measured token costs and eval numbers, but the prose must be hers.
- Grading: Basics 2, Design doc 8, Functionality 8, Concepts 8, Creativity and risk 8, Presentation 6.

## 9. Suggested build order (yours to change)

1. Source access check script.
2. Input normalization into an ingredient list (barcode and pasted list first).
3. Entity matching plus local lookup tables.
4. Breakdown with profile flags, structured output and the guardrail.
5. EU opinion fetch with trimming, then the PubMed fallback and evidence tiers.
6. Healthier options and recipe mode.
7. Claim debate with the judge and reasoning inspection.
8. Memory across sessions.
9. Eval suite, then Cloud Run deployment with continuous deployment. **Deploy early, not on the last day.**
10. README with 3 grader tasks. Pick 3 that run reliably, for example: a barcode check against a profile, a recipe check, and a seed-oil claim debate.

## 10. Risks to manage

- Data hosts unreachable or rate-limited on demo day: cache the demo products and the opinions they need.
- Retailer bot blocking: fail soft, fall back to the database or a pasted list.
- Long EFSA opinions blowing up context or cost: trim first, track token cost (DESIGN.md needs a Token cost section).
- Reasoning tokens may not be exposed by every model: confirm this when choosing the model.
- Four days total. Cut stretch items before cutting core ones.

## 11. Open items for you to settle and record

- Stack, model, framework, file layout, hosting details.
- Exact evidence tier definitions and the ingredient flag format.
- Which curated EU opinions to cover.
- Photo and barcode image reading approach.
