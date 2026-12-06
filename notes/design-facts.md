# Design facts (scratch, for the student to use in DESIGN.md)

Facts and measurements only. DESIGN.md prose must be written by hand, not here.

## Risks log (what was uncertain, what happened)

- 2026-12-05, source check (`scripts/check_sources.py`): all required sources reachable from the dev machine. EU DG SANTE API key not yet obtained.
- Open Food Facts data is crowd-sourced and can be incomplete. Barcode 3017620422003 returns `ingredients_text_en` = "sugar, palm oil" (2 ingredients) while `ingredients_text_fr` has the full list (hazelnuts, skimmed milk powder, whey, lecithins, soya, vanillin). Intake cannot trust one field.
- Europe PMC EFSA opinion full text for E171 (PMC8101360) was 1.1 MB of XML and took 19 s to download. Trimming is required, and latency counts against the 5-minute grader limit.
- Europe PMC search for `"titanium dioxide" AND JOURNAL:"EFSA J"` ranked an unrelated pesticide opinion first. Opinion search needs a tighter query and a title check.

## Measurements

(token cost per task and eval numbers go here as they are measured)

## Findings from building (2026-12-05)

- OFF additives taxonomy carries EFSA opinion DOI, ADI and vegan status per E-number, so the local lookup table (data/ingredients.sqlite, 764 additives, 4,848 aliases) gives Tier 1 pointers for every additive without a curated list.
- Europe PMC has full text for only some EFSA opinions. Live test: E171, E250, E407 found; E951 (aspartame) and E102 (tartrazine) not found, so they fall back to PubMed. Pre-2018 opinions are mostly absent.
- Europe PMC full-text download is slow: 22-38 s uncached per opinion (1.1 MB XML), trimmed to 8,000 chars (~2,000 tokens). Evidence lookups run in parallel and are cached on disk.
- A first Europe PMC title search for "titanium dioxide" returned a feed-additive opinion; matching on the E-number in the title fixed it.
- Bug caught by live testing: a regex written with an unescaped \b became a backspace character and silently matched nothing. Every failure path returned "no opinion found", so it looked like a data problem.
- litellm 1.112 has a native DLL that Windows Application Control blocks on this machine; litellm 1.69.3 imports fine and works with openai-agents 0.26.2.
