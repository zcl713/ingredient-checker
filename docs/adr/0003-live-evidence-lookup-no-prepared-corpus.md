# Look up evidence live, with no prepared corpus

For every **Ingredient** the agent matches the **Label name** in local lookup tables, searches Europe PMC live for the EFSA opinion text, then falls back to PubMed. There is no curated list of covered ingredients and no indexed opinion store. EFSA's own site blocks scripted access, and Cloud Run has no browser, so Europe PMC is the live route to opinion text. Only a small response cache is kept, for speed.

## Considered Options

- **Curated opinion set, pre-fetched into the repo**: dropped because it caps what the agent can answer and the user wanted any ingredient to work.
- **Live browser search of EFSA and SCCS**: dropped because those sites reject scripts and the deployed service cannot run a browser.
