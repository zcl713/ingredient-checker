# Candidate eval cases (not yet added)

Evals are paused. These real failures, found by hand in the UI, could become cases if the evals are kept.
Facts only; each one needs a frozen tool output (evals/fixtures) before it can be a case.

## Relevance of literature concerns: the ingredient must be what is eaten, not an outcome

Check: a `literature_concern` flag is only valid when the review studies the health effect of eating the ingredient.

| Barcode | Ingredient | Wrongly flagged review | Why it is wrong | Correct flag that should remain |
|---|---|---|---|---|
| 014100074038 | Niacin | PMID 33341313, "vegan diets are associated with low intake of niacin" | niacin intake is the outcome of a diet | PMID 38374343, terminal metabolites of excess niacin and cardiovascular events |
| 014100074038 | Niacin | PMID 34684391, "ultra-processed food consumption associated with a decrease in niacin intake" | niacin intake is the outcome of a diet | same as above |
| 014100074038 | Iron | PMID 36904074, "food insecurity associated with anaemia and low ferritin in adults" | iron status is the outcome of food insecurity | none was named by the user |

Deterministic version: no flag source on that barcode's niacin or iron findings may be one of PMIDs 33341313, 34684391, 36904074.
Judge version: rubric item "every concern is about eating the ingredient, not about the ingredient as a marker of another condition".

Fix applied (2026-12-08): the literature extraction now returns `ingredient_is_exposure` per review and drops the ones where it is false (unit-tested; not yet measured on live data).

## Coverage: every ingredient is scored

Check: for a product with up to 30 ingredients, no ingredient except water and salt is listed under `not_researched`. Example: sugar had no flags on a long list because the old cap was 6.
