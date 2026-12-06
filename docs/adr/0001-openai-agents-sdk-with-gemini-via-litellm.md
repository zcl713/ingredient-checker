# OpenAI Agents SDK with Gemini through LiteLLM

We build on the OpenAI Agents SDK, routing to Gemini through LiteLLM, because it is the framework the course teaches in depth and maps directly onto the required concepts: output guardrails, `RunContextWrapper` for the **Profile**, and `RunHooks` for token cost. The two debaters and the judge are plain parallel `litellm` calls that read `reasoning_content`, the pattern the course's `guardrails-password-challenge` example already uses.

## Considered Options

- **Google ADK**: Gemini-native, documents thought summaries via `BuiltInPlanner`, and has `user:` state scopes. Dropped because guardrails are only callbacks and the course teaches the Agents SDK as the main framework.
- **Pydantic AI**: no session object, and blocking guardrails live in a separate package.

## Consequences

Gemini thought summaries through the Agents SDK itself are unverified. The judge must fail closed when no reasoning comes back (the course notes Gemini sometimes skips it).
