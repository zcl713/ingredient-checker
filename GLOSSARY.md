# Ingredient Checker

A personal agent that breaks down what is in a food or drink product and reports what the evidence says about each ingredient, tailored to the user's saved constraints. It also fact-checks health claims.

## Language

### What is checked

**Product**:
The food or drink item the user is checking, identified by barcode, name, or a pasted ingredient list.
_Avoid_: Item, SKU

**Ingredient**:
One component of a **Product** after its **Label name** has been matched to a single official EU record.
_Avoid_: Substance, component

**Label name**:
The raw string printed on a **Product** (for example "E171", "CI 77891", "casein") before matching.
_Avoid_: Alias, raw ingredient

### Who it is for

**Profile**:
The user's saved constraints (vegan, nut allergy, seed-oil-free, pregnancy) applied to every answer and remembered between turns.
_Avoid_: Preferences, settings

### What the evidence says

**Evidence tier**:
The strength rating (1 to 4, or none) attached to every **Finding**: 1 EU ban, limit or safety opinion; 2 systematic review or meta-analysis; 3 single trial; 4 observational or animal study.
_Avoid_: Confidence, grade, level

**Finding**:
The evidence for one **Ingredient**: its **Flags**, **Evidence tier**, and cited source.
_Avoid_: Result, report

**Flag**:
A labelled point about an **Ingredient**: either a concern (conflicts with the **Profile**, EU-banned, EU-restricted, EU safety concern, literature concern) or a **Benefit**.
_Avoid_: Warning, alert, issue

**Benefit**:
A **Flag** recording that the evidence supports a positive health effect of an **Ingredient**.
_Avoid_: Pro, positive

### Fact-check mode

**Claim**:
A health question the user wants checked against evidence without a **Product**, such as "are seed oils bad?".
_Avoid_: Question, myth

**Verdict**:
The judge's score of the case for and against a **Claim**, weighted by **Evidence tier**.
_Avoid_: Answer, ruling

### Recommendations

**Option**:
A **Product** in the same category as the one checked that passes every recommendation check: it fits the **Profile**, has fewer flagged **Ingredients** (as few, if the original is already healthy), and has no worse Nutri-Score or NOVA group.
_Avoid_: Alternative, swap, healthier product

**Brief**:
What the product agent hands to the recommendation agent: the category, the original's flagged **Ingredients** and scores, and what the **Profile** requires.
_Avoid_: Request, query

**Already healthy**:
A **Product** with no flagged **Ingredient**, and a Nutri-Score of A or B and a NOVA group of 1 or 2 where known; an **Option** for it only needs to be as good.

