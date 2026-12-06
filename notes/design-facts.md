# Design facts (scratch, for the student to use in DESIGN.md)

Facts and measurements only. DESIGN.md prose must be written by hand, not here.

## Risks log (what was uncertain, what happened)

- 2026-12-05, source check (`scripts/check_sources.py`): all required sources reachable from the dev machine. EU DG SANTE API key not yet obtained.
- Open Food Facts data is crowd-sourced and can be incomplete. Barcode 3017620422003 returns `ingredients_text_en` = "sugar, palm oil" (2 ingredients) while `ingredients_text_fr` has the full list (hazelnuts, skimmed milk powder, whey, lecithins, soya, vanillin). Intake cannot trust one field.
- Europe PMC EFSA opinion full text for E171 (PMC8101360) was 1.1 MB of XML and took 19 s to download. Trimming is required, and latency counts against the 5-minute grader limit.
- Europe PMC search for `"titanium dioxide" AND JOURNAL:"EFSA J"` ranked an unrelated pesticide opinion first. Opinion search needs a tighter query and a title check.

## Measurements

(token cost per task and eval numbers go here as they are measured)
