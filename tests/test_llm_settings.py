"""Settings every model call must carry: retries for Vertex rate limits (HTTP 429)."""
import sys
import types

from ingredient_checker import llm as llm_module
from ingredient_checker.agent import build_agent
from ingredient_checker.llm import GeminiLLM, RecipeIngredients


def test_helper_calls_retry_rate_limits(monkeypatch):
    seen = {}

    def fake_completion(**kwargs):
        seen.update(kwargs)
        msg = types.SimpleNamespace(content='{"ingredients": ["sugar"]}')
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=None)

    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(completion=fake_completion))
    out = GeminiLLM().structured("s", "u", RecipeIngredients)
    assert out.ingredients == ["sugar"]
    assert seen["num_retries"] >= 3


def test_the_agent_retries_rate_limits_too():
    agent = build_agent()
    assert agent.model_settings.extra_args["num_retries"] >= 3
