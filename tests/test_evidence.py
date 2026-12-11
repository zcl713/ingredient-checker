"""Seam: evidence. EU opinion first, then systematic reviews. Never an invented citation."""
from ingredient_checker.evidence import Opinion, Paper, find_evidence
from ingredient_checker.llm import LiteratureItem, LiteratureReading, OpinionReading
from ingredient_checker.matching import load_matcher
from ingredient_checker.models import IngredientFinding

OPINION_TEXT = "The Panel concluded that titanium dioxide can no longer be considered safe as a food additive. A concern for genotoxicity could not be ruled out."
DOI = "http://dx.doi.org/10.2903/j.efsa.2016.4545"


class FakeLLM:
    def __init__(self, *answers):
        self.answers = {type(a): a for a in answers}

    def structured(self, system, user, schema, effort="low", image=None):
        return self.answers[schema]


class Opinions:
    def __init__(self, opinion=None):
        self.opinion = opinion

    def get(self, doi_url, name=None, e_number=None):
        return self.opinion


class Reviews:
    def __init__(self, papers=()):
        self.papers, self.terms = list(papers), []

    def search(self, term, n=5):
        self.terms.append(term)
        return self.papers


class NoReviews:
    def search(self, term, n=5):
        raise AssertionError("an EU opinion was enough; PubMed must not be queried")


def e171():
    ingredient = load_matcher().match("E171")
    return IngredientFinding("E171", ingredient.id, ingredient.name), ingredient


def test_eu_opinion_gives_a_tier_1_finding_and_skips_pubmed():
    finding, ingredient = e171()
    reading = OpinionReading(stance="concern", quote="A concern for genotoxicity could not be ruled out.", summary="EFSA could not rule out genotoxicity.")
    out = find_evidence(finding, ingredient, Opinions(Opinion(DOI, "Re-evaluation of titanium dioxide", OPINION_TEXT)), NoReviews(), FakeLLM(reading))
    assert out.tier == 1
    assert [(f.kind, f.tier) for f in out.flags] == [("eu_concern", 1)]
    assert DOI in out.sources
    assert "genotoxicity" in out.summary


def test_no_concern_opinion_is_tier_1_without_a_flag():
    finding, ingredient = e171()
    reading = OpinionReading(stance="no_concern", quote="could not be ruled out", summary="No concern.")
    out = find_evidence(finding, ingredient, Opinions(Opinion(DOI, "t", OPINION_TEXT)), NoReviews(), FakeLLM(reading))
    assert out.tier == 1 and out.flags == []


def test_a_quote_not_in_the_opinion_is_rejected_and_pubmed_takes_over():
    finding, ingredient = e171()
    invented = OpinionReading(stance="banned", quote="The Panel recommends an immediate ban.", summary="made up")
    lit = LiteratureReading(items=[LiteratureItem(pmid="111", direction="concern", summary="Review links it to inflammation.")])
    reviews = Reviews([Paper("111", "A review", "abstract")])
    out = find_evidence(finding, ingredient, Opinions(Opinion(DOI, "t", OPINION_TEXT)), reviews, FakeLLM(invented, lit))
    assert out.tier == 2 and out.flags[0].kind == "literature_concern"
    assert reviews.terms  # fell back


def test_pubmed_citations_must_come_from_the_search_results():
    finding = IngredientFinding("palm oil")
    lit = LiteratureReading(items=[
        LiteratureItem(pmid="111", direction="concern", summary="A real review finding about palm oil."),
        LiteratureItem(pmid="999", direction="benefit", summary="An invented finding with a made-up PMID."),
    ])
    out = find_evidence(finding, None, Opinions(), Reviews([Paper("111", "r", "a")]), FakeLLM(lit))
    assert [f.source for f in out.flags] == ["https://pubmed.ncbi.nlm.nih.gov/111/"]
    assert all("999" not in s for s in out.sources)


def test_a_benefit_from_a_review_is_flagged_as_a_benefit():
    lit = LiteratureReading(items=[LiteratureItem(pmid="5", direction="benefit", summary="May support heart health.")])
    out = find_evidence(IngredientFinding("olive oil"), None, Opinions(), Reviews([Paper("5", "r", "a")]), FakeLLM(lit))
    assert [f.kind for f in out.flags] == ["benefit"] and out.tier == 2


def test_nothing_found_says_so_plainly():
    out = find_evidence(IngredientFinding("obscure thing"), None, Opinions(), Reviews([]), FakeLLM())
    assert out.tier is None and out.flags == []
    assert "no strong evidence" in out.summary.lower()


def test_what_the_eu_tables_already_said_survives_the_evidence_step():
    listed = IngredientFinding("aspartame", summary="On the EU Union list of authorised additives.", tier=1, sources=["https://fip/aspartame"])
    out = find_evidence(listed, None, Opinions(), Reviews([]), FakeLLM())
    assert "Union list" in out.summary and "no strong evidence" in out.summary.lower()
    assert out.tier == 1 and out.sources == ["https://fip/aspartame"]


def test_an_opinion_adds_to_the_listing_instead_of_replacing_it():
    finding, ingredient = e171()
    finding.summary = "On the EU Union list."
    reading = OpinionReading(stance="no_concern", quote="could not be ruled out", summary="EFSA saw no concern.")
    out = find_evidence(finding, ingredient, Opinions(Opinion(DOI, "t", OPINION_TEXT)), NoReviews(), FakeLLM(reading))
    assert out.summary == "On the EU Union list. EFSA saw no concern."


def test_the_model_takeaway_is_kept_on_the_finding():
    lit = LiteratureReading(items=[LiteratureItem(pmid="5", direction="benefit", summary="May support dental health.")], takeaway=" May help prevent dental caries. ")
    out = find_evidence(IngredientFinding("xylitol"), None, Opinions(), Reviews([Paper("5", "t", "abstract")]), FakeLLM(lit))
    assert out.takeaway == "May help prevent dental caries."


def test_study_design_and_population_travel_with_each_flag():
    lit = LiteratureReading(items=[LiteratureItem(pmid="5", direction="benefit", summary="Fewer cavities.", design=" Meta-analysis ", population="Children and adolescents ")])
    out = find_evidence(IngredientFinding("xylitol"), None, Opinions(), Reviews([Paper("5", "t", "abstract")]), FakeLLM(lit))
    assert (out.flags[0].design, out.flags[0].population) == ("Meta-analysis", "Children and adolescents")
    plain = LiteratureReading(items=[LiteratureItem(pmid="5", direction="concern", summary="Linked to risk.")])
    assert find_evidence(IngredientFinding("x"), None, Opinions(), Reviews([Paper("5", "t", "a")]), FakeLLM(plain)).flags[0].population == ""


def test_a_review_where_the_ingredient_is_only_an_outcome_is_not_a_concern_about_eating_it():
    lit = LiteratureReading(items=[
        LiteratureItem(pmid="1", direction="concern", summary="Vegan diets are associated with low intake of niacin.", ingredient_is_exposure=False),
        LiteratureItem(pmid="2", direction="concern", summary="Terminal metabolites of excess niacin are associated with cardiovascular events."),
    ])
    reviews = Reviews([Paper("1", "t", "a"), Paper("2", "t", "a")])
    out = find_evidence(IngredientFinding("niacin"), None, Opinions(), reviews, FakeLLM(lit))
    assert [f.source.rsplit("/", 2)[-2] for f in out.flags] == ["2"]
    only_outcome = LiteratureReading(items=[LiteratureItem(pmid="1", direction="concern", summary="x", ingredient_is_exposure=False)])
    none = find_evidence(IngredientFinding("iron"), None, Opinions(), Reviews([Paper("1", "t", "a")]), FakeLLM(only_outcome))
    assert none.flags == [] and none.summary == "No strong evidence found."


def test_a_flag_never_arrives_without_a_description_of_the_paper():
    lit = LiteratureReading(items=[LiteratureItem(pmid="1", direction="concern", summary="   "), LiteratureItem(pmid="2", direction="concern", summary="Fine.")])
    out = find_evidence(IngredientFinding("egg whites"), None, Opinions(), Reviews([Paper("1", "t", "a"), Paper("2", "t", "a")]), FakeLLM(lit))
    assert out.flags == [] and out.summary == "No strong evidence found."  # a blank or one-word description is dropped, not shown


def test_a_review_about_another_substance_is_not_attached_to_the_ingredient():
    lit = LiteratureReading(items=[
        LiteratureItem(pmid="1", direction="concern", summary="Added sugar is associated with obesity in adults.", substance="added sugars"),
        LiteratureItem(pmid="2", direction="concern", summary="High fructose corn syrup is associated with fatty liver disease.", substance="fructose"),
        LiteratureItem(pmid="3", direction="benefit", summary="Vitamin D may support bone health in older adults.", substance=""),
    ])
    reviews = Reviews([Paper("1", "t", "a"), Paper("2", "t", "a"), Paper("3", "t", "a")])
    flavour = find_evidence(IngredientFinding("Natural flavor"), None, Opinions(), reviews, FakeLLM(lit))
    assert [f.source.rsplit("/", 2)[-2] for f in flavour.flags] == ["3"]  # only the unlabelled one survives; sugar is not flavour
    syrup = find_evidence(IngredientFinding("high fructose corn syrup"), None, Opinions(), reviews, FakeLLM(lit))
    assert "2" in [f.source.rsplit("/", 2)[-2] for f in syrup.flags]


def test_avoiding_an_ingredient_helping_is_not_a_benefit_of_the_ingredient():
    lit = LiteratureReading(items=[
        LiteratureItem(pmid="1", direction="benefit", summary="A lactose-reduced diet improved global irritable bowel syndrome symptoms.", substance="lactose"),
        LiteratureItem(pmid="2", direction="benefit", summary="A diet low in lactose was associated with lower incidence of inflammatory bowel disease.", substance="lactose"),
        LiteratureItem(pmid="3", direction="benefit", summary="Lactose supplementation improved calcium absorption in adults.", substance="lactose"),
    ])
    reviews = Reviews([Paper("1", "t", "a"), Paper("2", "t", "a"), Paper("3", "t", "a")])
    out = find_evidence(IngredientFinding("lactose"), None, Opinions(), reviews, FakeLLM(lit))
    assert [f.source.rsplit("/", 2)[-2] for f in out.flags] == ["3"]


def test_the_avoidance_guard_works_for_any_ingredient_not_just_lactose():
    from ingredient_checker.evidence import _is_avoidance

    assert _is_avoidance("A gluten-free diet improved symptoms.", "gluten")
    assert _is_avoidance("Low sugar intake was linked to better outcomes.", "sugar")
    assert _is_avoidance("Reducing sodium lowered blood pressure.", "sodium")
    assert not _is_avoidance("Sodium intake was associated with higher blood pressure.", "sodium")


def test_organic_is_left_out_of_the_evidence_search_but_kept_on_the_label():
    from ingredient_checker.evidence import evidence_term
    assert evidence_term("Organic cane sugar") == "cane sugar"
    assert evidence_term("certified organic cocoa butter") == "cocoa butter"
    assert evidence_term("Organic") == "Organic"  # nothing else to search by
    reviews = Reviews()
    out = find_evidence(IngredientFinding("Organic cane sugar"), None, Opinions(), reviews, FakeLLM())
    assert reviews.terms[0].startswith("cane sugar AND") and out.label_name == "Organic cane sugar"
