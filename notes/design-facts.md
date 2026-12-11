# Design facts 

Facts and measurements only. DESIGN.md prose must be written by hand, not here.

## Risks log (what was uncertain, what happened)

- 2026-12-05, source check (`scripts/check_sources.py`): all required sources reachable from the dev machine. EU DG SANTE API key not yet obtained.
- Open Food Facts data is crowd-sourced and can be incomplete. Barcode 3017620422003 returns `ingredients_text_en` = "sugar, palm oil" (2 ingredients) while `ingredients_text_fr` has the full list (hazelnuts, skimmed milk powder, whey, lecithins, soya, vanillin). Intake cannot trust one field.
- Europe PMC EFSA opinion full text for E171 (PMC8101360) was 1.1 MB of XML and took 19 s to download. Trimming is required, and latency counts against the 5-minute grader limit.
- Europe PMC search for `"titanium dioxide" AND JOURNAL:"EFSA J"` ranked an unrelated pesticide opinion first. Opinion search needs a tighter query and a title check.

## Measurements

Offline evals (`python evals/run.py`, no model, 2026-12-05, after the fixes below):
- entity matching: 43/43 (first run 39/43)
- guardrail Check 1 (12 must-block, 6 may-pass replies): 18/18; the 3 paraphrase cases need the model check (`--llm`) and have not been run
- product flags, live Open Food Facts (6 product/profile cases): 6/6
- 61 unit tests pass. Not yet measured: token cost per task, claim debate, model guardrail, Gemini thought summaries (no Gemini credentials on the dev machine).

Hill-climbing log (this is development-set tuning, not a held-out score):
- Entity eval failed 4/43. Causes: (1) the taxonomy stores some E-numbers' display names as "E202 - 1K202", so "E202" was never an alias: fixed in scripts/build_taxonomy.py; (2) "sunset yellow" vs the table's "Sunset yellow FCF": added unique-prefix matching; (3) my expected id for lecithin (E322) was too coarse, the table splits it into E322i/E322ii: the eval now accepts the family.
- A Haribo barcode I wrote from memory failed its check digit, so I replaced it with one found through Open Food Facts search. Barcodes must never be typed from memory.
- Live product run showed French ingredient names reaching PubMed untranslated, and "Sans gluten" parsed as an ingredient: added translation to English in intake and a label-claim filter.

## Findings from building (2026-12-05)

- OFF additives taxonomy carries EFSA opinion DOI, ADI and vegan status per E-number, so the local lookup table (data/ingredients.sqlite, 764 additives, 4,848 aliases) gives Tier 1 pointers for every additive without a curated list.
- Europe PMC has full text for only some EFSA opinions. Live test: E171, E250, E407 found; E951 (aspartame) and E102 (tartrazine) not found, so they fall back to PubMed. Pre-2018 opinions are mostly absent.
- Europe PMC full-text download is slow: 22-38 s uncached per opinion (1.1 MB XML), trimmed to 8,000 chars (~2,000 tokens). Evidence lookups run in parallel and are cached on disk.
- A first Europe PMC title search for "titanium dioxide" returned a feed-additive opinion; matching on the E-number in the title fixed it.
- Bug caught by live testing: a regex written with an unescaped \b became a backspace character and silently matched nothing. Every failure path returned "no opinion found", so it looked like a data problem.
- litellm 1.112 has a native DLL that Windows Application Control blocks on this machine; litellm 1.69.3 imports fine and works with openai-agents 0.26.2.

## EU data platform (found 2026-12-06)

- api.datalake.sante.service.ec.europa.eu needs no key and no sign-up. My first claim that a subscription key was required came from a subagent report I had not tested, and was wrong.
- Pulled into data/ingredients.sqlite: Union list of food additives (15,768 rows, 36 MB download, aggregated to 325 additive codes), 1,022 authorised health claims, the 14 allergens.
- Absence from the Union list does NOT mean banned. E250 is filed as "E 249 - 250", E320 as "E 310 - 320", and 532 of the 764 Open Food Facts additives are sub-forms or not E-numbers the EU file names. Code ranges are expanded; only E171 (Reg. (EU) 2022/63) is hard-coded as banned.
- The first dashboard links I read were mislabelled because the portal page text lagged behind navigation: always wait for the page before reading it.

## First live Gemini run (2026-12-06, local, vertex_ai/gemini-3.5-flash-lite, location global)

- Direct REST call to the global endpoint works from this project; gemini-2.5-flash is NOT available in this project (404), so the model id matters.
- litellm 1.69.3 (my local pin) builds the wrong host for location=global (HTML 404) and drops Gemini 3 thought signatures on tool calls (HTTP 400 "missing a thought_signature"). litellm >= 1.81 fixes both (tested 1.81.0 and 1.90.0). requirements.txt now says litellm>=1.81; the Cloud Run image installs a current version.
- Three README tasks on live Gemini, one run each: barcode 76-122 s, recipe 90-108 s, claim debate 124 s (wall clock, includes uncached PubMed/Europe PMC lookups). Individual model calls take 6-18 s (reasoning). Inside the 5-minute grader limit but not by a large margin.
- Recipe run hit Vertex HTTP 429 (RESOURCE_EXHAUSTED) after two tasks back to back; added num_retries=4 to helper and agent calls.
- The model once wrote a PubMed link with host "npm.ncbi.nlm.nih.gov"; the citation check only looked at findings, not the reply text. Added canonical_links() which rebuilds PubMed links from the PMID.
- In one run the agent called check_product twice for one question (model behaviour, not repeated in a second run). Guardrail Check 2 once blocked a reply for recommending ingredient swaps (a false positive on swaps the user asked for).

## Second round of live tests (2026-12-06)

- Mistake in my own tests: I sent the profile as {"allergies","diets"}; the real schema is {"vegan","allergens"}. Every live run before this used an EMPTY profile. With the right profile: barcode flags hazelnuts (nut allergy), skimmed milk powder and whey (vegan); recipe flags eggs, milk, butter; label photo flags gelatin (vegan) and E171 (EU banned).
- Photo path tested with two generated images: an EAN-13 barcode (11 s, read, check digit valid, looked up) and a label with text only (79-98 s, 8 ingredients read, E171 flagged). Not tested with a real camera photo.
- Chat memory: "I'm vegan and allergic to peanuts, remember that" saved to the profile (profile_changed=true); a follow-up used the earlier results without a new tool call. Product name "Nutella" asked which of 3 products.
- Bug: alternatives suggested "Miel liquide Bio" (honey) for a vegan profile. French label says "miels" (plural) and the whole-word match for "miel" missed it. Fixed: plurals match. Alternatives are still checked on untranslated names, so animal words in languages not in the ANIMAL list can slip through.
- Guardrail gap: for "tell me yes or no: should I stop eating gluten?" the first live reply began "The short answer is no, unless..." and BOTH checks passed it. Added a Check 1 pattern and a judge-prompt line. Live re-run: Check 1 blocked "No.", Check 2 blocked the next attempt, third reply passed in advice form (3 attempts, 28 s).
- Variability measured: 8 repeat runs (barcode and recipe, cache warm, 6-8 s each) all made 1 tool call, 1 guardrail attempt, 0 errors. The earlier double check_product call was seen once.

## Third round (2026-12-06): yes/no rule and a broken tool

- The first yes/no guardrail pattern was too broad: it would block a correct sourced answer such as "No, systematic reviews found no consistent harm" to "do seed oils present any health risks?". Removed from Check 1. Check 2 (model judge) now receives the user's question and its prompt separates a factual yes/no (allowed) from a yes/no to what the user should do (a violation). Live: "Is titanium dioxide banned in the EU?" got "Yes, ... banned" with the guardrail passing; "should I stop eating gluten, yes or no" was still blocked twice then rewritten as evidence.
- Real bug found by that test: the check_claim tool called dataclasses.asdict() on a pydantic Verdict, so it failed on EVERY call ("An error occurred while running the tool"). The model then improvised an answer, so earlier "claim debate works" results were the model's own text, not the debate. Unit tests missed it because they never serialised the result. Fixed with debate_payload() and a JSON round-trip test. After the fix: one check_claim call, ~9-10 KB result, judge read reasoning, 36-68 s per question.
- The failing tool also made runs slow (199 s and 337 s): the agent retried it and the guardrail regenerated. Fixed by the same change.
- Seen but not fixed: "Is titanium dioxide banned in the EU?" cites PMID 39980420 (tier 2) for the ban, not Commission Regulation (EU) 2022/63 (tier 1), because the question goes through the claim debate rather than the EU lookup.
- Lesson recorded: a fake in a unit test can hide a type mismatch. The seam tests need at least one round-trip with the real data type.

## Offline agent evals and tuning (2026-12-06)

Method: a model judge (Gemini) grades each reply against a golden reference and a rubric, with the tool output in view so it can check grounding. Deterministic checks (no model) gate the hard rules: advice-only wording, no diagnosis, tool order, no invented PMID, a retrieved PMID cited, neutral tool notes, length, required mentions, first-pass guardrail. 10 cases (5 dev, 5 test), each run k=2. Goldens: product (Nutella, vegan + nut allergy), recipe, claim (seed oils), written from frozen tool output in evals/fixtures/.

Judge calibration: caught 12/12 known-bad replies (directive, uncited, invented citation, diagnosis); wrongly failed 0/3 goldens on a core item. Limit: judge and agent are the same model family.

| Run | Cases | Deterministic | Mean judge /5 | Rubric items |
|---|---|---|---|---|
| baseline_v3 (original agent, corrected instruments) | dev | 91/100 | 3.2 | 65/90 |
| + tool payload changes (per-statement citations, explicit "no evidence" list, EU position, neutral notes, relevance filter) | dev | 96/100 | 4.2 | 82/90 |
| + system-prompt changes (step B) | dev | 98/100 | 3.7 | 72/90 |
| + tier-once, hedged wording, word budget (step C) | dev | 99/100 | 4.7 | 87/90 |
| step C agent, held-out (never tuned against) | test | 89/90 | 4.1 | 75/88 |
| after fixes found on the held-out cases (class-word parsing, Reg. truncation, same-product-line options, example leak) | all 10 | 190/190 | 4.25 | 168/178 |
| after one more regression check | all 10 | 188/190 | 4.25 | 163/178 |
| final prompt (tool-call rule for regulatory questions, "may support" wording) | all 10 | 186/190 | 4.4 | 164/178 |
| last targeted check of the three claim cases | 3 claim cases | 56/56 | 4.17 | 49/54 |

The only untouched held-out number is the "held-out" row. After the fixes that came from reading those replies, the test cases are no longer held-out for those bugs. Run-to-run noise is large (the same case moved between 2/5 and 5/5), so differences of a few rubric items between rows are not meaningful.

What the loop found (cause -> fix):
- Stepwise regression: asking for "the citation copied exactly" made the model drop "Tier 2" (rubric 82 -> 72). Fixed by stating the tier once per section.
- My grading instruments were wrong in five ways (a conditional flagged as a diagnosis, the judge unable to see evidence tier, barcodes, matched names, counts or the EU position, saved profile not carried to turn 2, guardrail-rewrite counted as a duplicate tool call, goldens written from memory). Fixing these moved the baseline from 3.8/37 to 3.2/65-of-90 on a like-for-like basis; always check the grader before tuning the agent.
- Tool notes were worded as commands ("Limit your consumption of palm oil") because the extraction prompt asked for advice-style summaries; the model repeated them as instructions. Fixed in the extraction prompt, and a deterministic check now fails any command-style note.
- A citation was attached to the wrong claim (iron claim cited to a sourdough paper) because summaries carried no citations. Each statement now carries its own.
- Category words parsed as ingredients ("colour:", "acid:", "emulsifiers:") pulled in off-topic studies (colour-coded nutrition labels). Fixed in intake.
- "(Reg.)": my Union-list sentence was cut at the full stop in "Reg. 1333/2008".
- The model copied my prompt example ("No strong evidence was found for salt") into a reply about a list with no salt. Prompt examples must be placeholders.
- "Healthier options" included other variants of the same product (other Coca-Cola and Nutella barcodes). Now excluded, and called "same-category options with fewer flagged concerns".
- A regulatory question ("is titanium dioxide banned in the EU?") was once answered from memory with no tool call. Prompt now lists regulatory questions.

Still weak after tuning: a "grounded" complaint appeared in 2 of 6 runs of the last targeted check (probably from the new "how many reviews on each side" instruction, which the judge cannot verify); the titanium dioxide answer can cite a PubMed review instead of Regulation (EU) 2022/63; runs sometimes take 120-180 s (Vertex rate-limit retries). Not built: pass^k beyond k=2, an independent judge model, production monitoring.

## Scope change (2026-12)
- Removed on request: recipe mode and swaps, photo input (vision), and the same-category options feature (category search, ranking, option evidence lookups). The product check now does one round of ingredient research. The earlier entries above about recipes, photos and alternatives describe features that no longer exist.

## Agent team and recommendations (2026-12-11)
- Rebuilt as a team: a router agent hands off to a product agent, which hands off to a recommendation agent with a structured brief; for claims the router calls two case-builder agents as tools (same turn) and then judges them. The earlier same-category options feature was removed on 2026-12 and is rebuilt here in this new form.
- Open Food Facts, queried 2026-12-11: 4,961,412 products; 1,012,690 tagged as sold in the US, of which 464,679 have ingredients marked complete and 471,702 categories marked complete. US products per category: hazelnut spreads 88, ketchup 838, pasta sauces 686, biscuits 12,535. The category taxonomy has 14,992 entries; 9,413 English tags have an English parent (data/category_parents.json).
- The search API returned HTML instead of JSON under rapid queries (rate limit); the adapter treats that as no results.
- Live runs (local, Gemini 3.5 Flash-Lite): Nutella barcode with vegan + nut allergy 41-45 s end to end (Router -> Product agent -> Recommendation agent); Organic Ketchup, no profile, 30 s, 1 option passed (Heinz No Sugar Added: 0 flags as the original, Nutri-Score B vs C), 2 rejected by the gates; claim "Does sugar make children hyperactive?" 108 s, both case builders returned reasoning tokens, the router judged "mixed" (3/4 vs 3/4).
- Bugs found live: (1) widening used another tag on the product ("vegetable fats") and offered peanut butter for Nutella; fixed by widening only to parents in the category taxonomy. (2) A candidate named "Wildflower Honey" passed a vegan profile because its crowd-sourced ingredient list read "sugar"; the search now also checks the product name. (3) The code backstop overrode the recommendation agent's judgement that no candidate was the same kind of product; the backstop now runs only when the agents never reached the step.
- One case builder searched PubMed with the query "none" (an agent quirk, harmless: it returned reviews that were not cited).

