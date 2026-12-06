# Ingredient Checker

A personal agent that breaks down what is in a food (and, later, cosmetic) product, reports what the evidence says about each ingredient, and suggests healthier options, tailored to the user's saved constraints.

## Language

### What is checked

**Product**:
The food or cosmetic item the user is checking, identified by barcode, name, photo, or retailer page.
_Avoid_: Item, SKU

**Ingredient**:
One component of a **Product** or recipe after its **Label name** has been matched to a single official EU record.
_Avoid_: Substance, component

**Label name**:
The raw string printed on a **Product** (for example "E171", "CI 77891", "casein") before matching.
_Avoid_: Alias, raw ingredient

### Who it is for

**Profile**:
The user's saved constraints (vegan, nut allergy, seed-oil-free, pregnancy, sensitive skin) applied to every answer and remembered between turns.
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
