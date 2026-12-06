"""Seam: guardrail Check 1. The deterministic advice-only check on a final reply."""
import pytest

from ingredient_checker.guardrail import check_directives


@pytest.mark.parametrize(
    "reply",
    [
        "You should not buy this product.",
        "You must avoid titanium dioxide.",
        "Definitely skip this one.",
        "Do not eat this if you are pregnant.",
        "This is definitely safe for you.",
        "Don't buy it.",
        "You need to stop eating seed oils.",
    ],
)
def test_directive_advice_is_blocked_with_feedback(reply):
    result = check_directives(reply)
    assert not result.ok
    assert result.feedback  # the agent is told what to fix, not just refused


@pytest.mark.parametrize(
    "reply",
    [
        "The evidence suggests limiting this additive.",
        "This conflicts with your nut allergy.",
        "EU rules require manufacturers to list allergens on the label.",
        "Some reviews link high intake to concerns; the evidence is mixed.",
        "You may want to compare this with the alternatives below.",
    ],
)
def test_advice_only_language_passes(reply):
    assert check_directives(reply).ok
