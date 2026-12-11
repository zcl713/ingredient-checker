"""The model seam. Everything that needs Gemini goes through LLM, so tests use a fake.

Model and region are read from the environment so they can change without code edits:
    INGREDIENT_MODEL     default vertex_ai/gemini-3.5-flash-lite
    INGREDIENT_LOCATION  default global   (Vertex AI region, as in the course examples)
"""
import base64
import os
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines from a .env file into the environment. Real environment variables win."""
    path = path or Path(__file__).resolve().parents[2] / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if sep and value and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value)


load_env()

MODEL = os.environ.get("INGREDIENT_MODEL", "vertex_ai/gemini-3.5-flash-lite")
LOCATION = os.environ.get("INGREDIENT_LOCATION", "global")
RATE_LIMIT_RETRIES = 4  # Vertex answers HTTP 429 when calls arrive in bursts


# --- Structured outputs the model must produce -----------------------------------------

class IngredientNames(BaseModel):
    ingredients: list[str]


class OpinionReading(BaseModel):
    stance: str  # no_concern | concern | restricted | banned | unclear
    quote: str   # a sentence copied word-for-word from the opinion text that supports the stance
    summary: str


class LiteratureItem(BaseModel):
    pmid: str
    direction: str  # concern | benefit | neutral
    summary: str
    design: str = ""      # meta-analysis, systematic review, umbrella review
    population: str = ""  # who was studied, only when the review is limited to a group
    substance: str = ""  # the food or substance the review is actually about, in the review's own words
    ingredient_is_exposure: bool = True  # False when the ingredient is only an outcome (low intake, deficiency) of some other diet or condition


class LiteratureReading(BaseModel):
    items: list[LiteratureItem]
    takeaway: str = ""  # one short sentence summing up the items for the ingredient


class Queries(BaseModel):
    queries: list[str]


class AdviceVerdict(BaseModel):
    violates: bool
    reason: str


class Case(BaseModel):
    """One side of a Claim debate."""
    stance: str
    argument: str
    pmids: list[str]


class NoteConflict(BaseModel):
    note: str        # the user's note, as written
    ingredient: str  # the label name that conflicts with it, exactly as listed


class NoteConflicts(BaseModel):
    items: list[NoteConflict]


class Stance(BaseModel):
    id: str        # "for-0": the first finding written for the 'for' side
    position: str  # supports | opposes | unclear: where the finding stands on the claim as worded


class RouteCheck(BaseModel):
    is_claim: bool


class StanceCheck(BaseModel):
    items: list[Stance]


class Verdict(BaseModel):
    """The judge's scored result for a Claim."""
    summary: str
    for_strength: int      # 0-4: best Evidence tier cited for (4 = tier 1 ... 1 = tier 4, 0 = nothing)
    against_strength: int
    cherry_picking: str    # what, if anything, the judge caught in either side's reasoning
    conclusion: str        # supported | not_supported | mixed | insufficient


class LLM(Protocol):
    def structured(self, system: str, user: str, schema: type[T], effort: str = "low") -> T: ...

    def reasoned(self, system: str, user: str, effort: str = "high") -> tuple[str, str]:
        """Return (answer, reasoning). Reasoning is '' if the model did not return any."""
        ...


class GeminiLLM:
    """Gemini through LiteLLM, the route the course examples use."""

    def __init__(self, model: str = MODEL):
        self.model = model
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def _call(self, messages: list[dict], effort: str, **kwargs):
        import litellm

        extra = {"vertex_location": LOCATION} if self.model.startswith("vertex_ai/") else {}
        response = litellm.completion(model=self.model, messages=messages, reasoning_effort=effort,
                                      num_retries=RATE_LIMIT_RETRIES, **extra, **kwargs)
        u = getattr(response, "usage", None)
        self.usage["calls"] += 1
        self.usage["prompt_tokens"] += getattr(u, "prompt_tokens", 0) or 0
        self.usage["completion_tokens"] += getattr(u, "completion_tokens", 0) or 0
        return response

    def structured(self, system, user, schema, effort="low"):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        reply = self._call(messages, effort, response_format=schema).choices[0].message
        return schema.model_validate_json(reply.content)

    def reasoned(self, system, user, effort="high"):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        # The course notes Gemini sometimes skips its thoughts, so retry up to three times.
        for _ in range(3):
            message = self._call(messages, effort).choices[0].message
            reasoning = getattr(message, "reasoning_content", None) or ""
            if reasoning:
                return message.content or "", reasoning
        return message.content or "", ""
