"""Seam: what the agent's tools hand back to the model. The model can only cite what is attached to each claim,
so every evidence statement carries its own citation, and gaps are listed explicitly."""
import json

from ingredient_checker.agent import debate_eu_position, product_payload
from ingredient_checker.models import Flag, IngredientFinding, IngredientList
from ingredient_checker.pipeline import ProductResult

URL = "https://pubmed.ncbi.nlm.nih.gov/35943419/"
URL2 = "https://pubmed.ncbi.nlm.nih.gov/31486352/"


def result():
    flour = IngredientFinding("flour", flags=[Flag("benefit", 2, URL, "Sourdough may lower postprandial glucose."),
                                              Flag("benefit", 2, URL2, "Iron-fortified flour may improve iron status.")],
                              summary="Sourdough may lower postprandial glucose. Iron-fortified flour may improve iron status.", tier=2, sources=[URL, URL2])
    salt = IngredientFinding("salt", summary="No strong evidence found.")
    eggs = IngredientFinding("eggs", flags=[Flag("profile_conflict", 0, "Open Food Facts taxonomy", "not vegan")], tier=None)
    return ProductResult(IngredientList("pasted list", ["flour", "salt", "eggs"], notes=["a note"]), [flour, salt, eggs],
                         unresearched=["soy"])


def test_every_evidence_flag_carries_its_own_citation_next_to_its_statement():
    payload = product_payload(result())
    flour = next(i for i in payload["ingredients"] if i["ingredient"] == "flour")
    assert [(f["statement"], f["citation"]) for f in flour["evidence"]] == [
        ("Sourdough may lower postprandial glucose.", "PMID 35943419"), ("Iron-fortified flour may improve iron status.", "PMID 31486352")]
    assert "summary" not in flour  # a summary without citations is what let the model pair a claim with the wrong PMID


def test_profile_conflicts_are_listed_apart_from_evidence():
    eggs = next(i for i in product_payload(result())["ingredients"] if i["ingredient"] == "eggs")
    assert eggs["profile_conflicts"] == ["not vegan"] and eggs["evidence"] == []


def test_ingredients_with_nothing_found_are_listed_explicitly():
    payload = product_payload(result())
    assert "salt" in payload["no_strong_evidence_found_for"]
    assert "flour" not in payload["no_strong_evidence_found_for"]
    assert payload["not_researched"] == ["soy"]


def test_the_payload_survives_json():
    payload = json.loads(json.dumps(product_payload(result())))
    assert payload["source_used"] == "pasted list" and payload["data_quality_notes"] == ["a note"]
    assert "same_category_options" not in payload and "recipe_swaps" not in payload


def test_a_claim_without_an_eu_opinion_says_so_explicitly():
    assert debate_eu_position("") == "No EU opinion or regulation could be retrieved for this subject (that does not mean none exists)."
    assert debate_eu_position("Titanium dioxide: banned (https://x)") == "Titanium dioxide: banned (https://x)"


def test_the_union_list_sentence_is_not_cut_at_the_dot_in_reg():
    summary = ("On the EU Union list of authorised additives (Reg. 1333/2008), approved in 34 food categories, with maximum levels in 252 uses. "
               "Reviews associate X with Y.")
    from ingredient_checker.agent import _eu_listing

    assert _eu_listing(summary) == "On the EU Union list of authorised additives (Reg. 1333/2008), approved in 34 food categories, with maximum levels in 252 uses."
    assert _eu_listing("On the EU Union list of authorised additives (Reg. 1333/2008), approved in 6 food categories. Other text.") == \
        "On the EU Union list of authorised additives (Reg. 1333/2008), approved in 6 food categories."
    assert _eu_listing("No strong evidence found.") == ""


def test_the_browser_payload_gives_each_option_its_reasons_and_survives_json():
    import json

    from ingredient_checker.agent import State
    from ingredient_checker.app import _serialize
    from ingredient_checker.models import Profile

    state = State(profile=Profile(), deps=None)
    findings = [IngredientFinding("E171", flags=[Flag("eu_banned", 1, "src")]), IngredientFinding("sugar", flags=[Flag("literature_concern", 2, "u", "Sugar is associated with diabetes.")])]
    state.product = ProductResult(IngredientList("pasted list", ["E171", "sugar"]), findings)
    out = json.loads(json.dumps(_serialize(state)))
    assert "alternatives" not in out["product"]
    flag = out["product"]["findings"][1]["flags"][0]
    assert flag["design"] == "" and flag["population"] == ""


def test_the_page_is_never_served_from_a_stale_browser_cache():
    from fastapi.testclient import TestClient

    from ingredient_checker.app import app

    r = TestClient(app).get("/")
    assert r.status_code == 200 and "no-cache" in r.headers["cache-control"]


def test_run_product_sets_the_breakdown_and_runs_once_per_barcode(monkeypatch):
    # The web app calls run_product for a bare barcode so the page always gets the ingredient breakdown.
    import ingredient_checker.agent as agent_mod
    from ingredient_checker.agent import State
    from ingredient_checker.models import Profile
    calls = []

    def fake(text, profile, deps, trace=None):
        calls.append(text)
        return agent_mod.NeedsChoice(options=[{"code": text, "product_name": "Demo"}])
    monkeypatch.setattr(agent_mod, "run_check_product", fake)
    state = State(profile=Profile(), deps=None)
    first = agent_mod.run_product(state, "009800895250")
    again = agent_mod.run_product(state, "009800895250")
    assert state.product is not None and first == again and calls == ["009800895250"]


class _Router:
    """Stands in for the model: says whether a message is a health claim."""
    def __init__(self, is_claim):
        self.is_claim, self.asked = is_claim, 0

    def structured(self, system, user, schema, effort="low"):
        self.asked += 1
        return schema(is_claim=self.is_claim)


def _routed(monkeypatch, message, is_claim):
    import ingredient_checker.agent as agent_mod
    from ingredient_checker.agent import State
    from ingredient_checker.models import Profile
    ran = []
    monkeypatch.setattr(agent_mod, "run_product", lambda state, text: ran.append(("product", text)))
    router = _Router(is_claim)

    class Deps:
        llm = router
    state = State(profile=Profile(), deps=Deps())
    agent_mod.route_message(state, message)
    return state, ran, router


def test_a_health_question_is_marked_as_a_claim_so_the_server_can_check_the_debate_ran(monkeypatch):
    state, ran, _ = _routed(monkeypatch, "Does chewing sugar-free gum reduce cavities?", True)
    assert state.route == "claim" and ran == []  # the router agent runs the debate; the backstop only steps in if it did not


def test_a_barcode_is_checked_straight_away_without_asking_the_router(monkeypatch):
    state, ran, router = _routed(monkeypatch, "009800895250", True)
    assert state.route == "product" and ran == [("product", "009800895250")] and router.asked == 0


def test_chat_that_is_not_a_claim_is_left_to_the_router(monkeypatch):
    assert _routed(monkeypatch, "Why is that one flagged?", False)[0].route == ""
    state, ran, router = _routed(monkeypatch, "thanks", True)
    assert state.route == "" and router.asked == 0  # not a question: no routing call at all


def test_the_backstop_runs_the_debate_and_the_recommendations_the_agents_skipped(monkeypatch):
    import ingredient_checker.app as app_mod
    from ingredient_checker.agent import State
    from ingredient_checker.models import IngredientList, Profile
    from ingredient_checker.pipeline import ProductResult
    done = []
    monkeypatch.setattr(app_mod, "run_claim", lambda state, text: done.append("debate"))
    monkeypatch.setattr(app_mod, "recommend_in_code", lambda state: done.append("recommendations"))
    state = State(profile=Profile(), deps=None, route="claim")
    app_mod._backstop(state, "does sugar cause acne?")
    state = State(profile=Profile(), deps=None, route="product", product=ProductResult(IngredientList("barcode", ["sugar"]), []))
    app_mod._backstop(state, "009800895250")
    assert done == ["debate", "recommendations"]


def test_a_question_without_a_question_mark_is_still_routed(monkeypatch):
    state, _, router = _routed(monkeypatch, "does sugar cause acne", True)
    assert state.route == "claim" and router.asked == 1


def test_an_agent_error_on_a_barcode_still_shows_the_breakdown(monkeypatch):
    # Seen live: a second barcode in the same chat made the router call the product agent's tool itself.
    from agents import ModelBehaviorError
    from fastapi.testclient import TestClient
    import ingredient_checker.app as app_mod
    from ingredient_checker.models import IngredientList
    from ingredient_checker.pipeline import ProductResult
    runs = []

    async def broken(*a, **k):
        runs.append(k.get("session"))
        raise ModelBehaviorError("Tool check_product not found in agent Router")

    def pre_run(state, message):
        state.route = "product"
        state.product = ProductResult(IngredientList("barcode", ["sugar"], product_name="Spread"), [])
    monkeypatch.setattr(app_mod.Runner, "run", broken)
    monkeypatch.setattr(app_mod, "route_message", pre_run)
    monkeypatch.setattr(app_mod, "recommend_in_code", lambda state: None)
    d = TestClient(app_mod.app).post("/api/chat", json={"message": "0084380957741", "session_id": "t-err"}).json()
    assert not d.get("error") and d["product"] and d["reply"].startswith("Here is the ingredient breakdown")
    assert len(runs) == 2 and runs[1] is None  # retried once without the chat history
