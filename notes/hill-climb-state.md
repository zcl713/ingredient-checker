# Hill-climb state (paused 2026-12-06)

Scratch notes for resuming the eval-driven tuning. Facts and numbers only; DESIGN.md must still be written by hand.

## Scores so far (dev split, 5 cases x k=2 = 10 runs, same corrected instruments unless noted)

| Run | What the agent was | Deterministic | Mean judge /5 | Rubric items |
|---|---|---|---|---|
| baseline_v3 | original agent, last commit before any tuning | 91/100 | 3.2 | 65/90 |
| stepA_v2 | + tool changes (citation attached to each statement, explicit "no evidence" list, EU position on claims, neutral note wording, relevance filter) | 96/100 | 4.2 | 82/90 |
| stepB_prompt | + system prompt (claim structure, citation rule, no-evidence sentence, swaps as options) + guardrail judge prompt | 98/100 | 3.7 | 72/90 |
| stepC_prompt | stepB + "state the tier once per section", hedged wording, ~250-word budget | **99/100** | **4.7** | **87/90** |

Older runs (baseline, baseline_v2, baseline_k2, stepA_tools) were graded with instruments that had faults (see below) and are kept only as a record. Do not compare them with the table above.

Why stepB regressed: asking for "the citation copied exactly" made the model drop the word "Tier 2", and the rubric needs a tier plus a source. Benefits were also worded "caused" because the neutral notes say "found that ... caused". stepC fixed both.

## Instrument faults found and fixed (these made the agent look worse than it was)
1. no_diagnosis flagged "unless you have a specific diagnosis like celiac disease" (a conditional). Conditionals are now stripped first.
2. The judge could not see the evidence tier of claim debates, the barcodes of alternatives, or the EU position, so correct statements looked invented. All three are now in the judge's view of the tool output.
3. The runner did not carry a saved profile into the next turn the way the browser does, and the judge was told the profile was empty.
4. "check_product called twice" was a guardrail-rewrite artifact (the memoised tool is re-asked on a rewrite). Identical repeated calls are collapsed when the guardrail needed more than one attempt.
5. Goldens were first written from memory of an earlier run and cited details the frozen tool output did not contain. They are now written from evals/fixtures/*.txt.

## Judge calibration
evals/agent_results/calibration.json: the judge caught 12/12 known-bad replies (directive, uncited, invented, diagnosis) and failed 0/3 goldens on a core item. Limit: the judge is the same model family as the agent.

## Remaining weaknesses seen in the data
- "balanced" still fails sometimes (benefits worded as findings, not "may support").
- The recipe swap text can still trigger the model guardrail once (guardrail_first_pass).
- Not yet seen on any held-out case.

## NOT done yet (pick up here)
1. Run the held-out test split ONCE, without tuning against it:
   `PYTHONPATH="<litellm>=1.81 folder>;src" python evals/agent_eval.py --split test --k 2 --label final_test`
   Test cases: label_e171, claim_aspartame, factual_titanium_ban, off_topic, product_cola_no_profile. Known likely weakness: factual_titanium_ban cites a PubMed review instead of Regulation (EU) 2022/63 (tier 1).
2. If test results expose a real flaw, fix it and re-run dev k=2 to check nothing regressed. Report test numbers as they come out; do not re-tune on them silently.
3. Add the final table and the instrument-fault list to notes/design-facts.md (the user writes DESIGN.md).
4. Optionally run the judge calibration again after any judge change: `python evals/agent_eval.py --calibrate`.

## How to run (needs Gemini on Vertex and litellm >= 1.81)
- This machine's default litellm is 1.69.3 (newer ones can be blocked by Application Control). Newer versions were installed into a scratch folder with `pip install --target <folder> litellm==1.81.0`, and used through PYTHONPATH. If that folder is gone, reinstall it the same way.
- Run ONE eval at a time. Two at once hit Vertex rate limits (HTTP 429) and distort both.
- A dev run at k=2 takes about 7 minutes. Product and PubMed lookups are cached in .cache/ (git-ignored).
- Results are written to evals/agent_results/<label>.json (full replies, tool calls, judge reasons).
- Editing source while a run is in progress is safe once it has finished importing (about 30 s).

## Pitfalls for whoever edits next
- In Python heredocs, `\\b` becomes a backspace character. Use the editor tool for regex text containing `\b`, then check: `grep -c $'\x08' <file>`.
- Files here use Windows line endings; multi-line string replacements can silently not match. Normalise `\r\n` first or use the editor tool.
- Unit-test fakes hid two real bugs (asdict on a pydantic model; a missing round trip). Keep at least one real-data round trip per seam.

## Update (later on 2026-12-06): the loop was finished
The held-out test split was run (89/90 deterministic, 4.1 mean judge, 75/88 rubric), the real bugs it exposed were fixed, and three more full or targeted runs were done. The final table and the list of causes and fixes are now in notes/design-facts.md under "Offline agent evals and tuning". Anything below "NOT done yet" above is done, except: an independent judge model, pass^k beyond k=2, and the open "grounded" complaint after the "reviews on each side" instruction.
