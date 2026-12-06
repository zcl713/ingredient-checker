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
