"""Evidence for one Ingredient: the EU first, then systematic reviews, never an invented citation."""
import re
from dataclasses import dataclass, replace
from typing import Protocol

from ingredient_checker.llm import LLM, LiteratureReading, OpinionReading
from ingredient_checker.matching import Ingredient
from ingredient_checker.models import Flag, IngredientFinding


@dataclass
class Opinion:
    doi_url: str
    title: str
    text: str  # already trimmed to the sections that matter


@dataclass
class Paper:
    pmid: str
    title: str
    abstract: str


class OpinionSource(Protocol):
    def get(self, doi_url: str, name: str | None = None, e_number: str | None = None) -> Opinion | None: ...


class ReviewSource(Protocol):
    def search(self, term: str, n: int = 5) -> list[Paper]: ...


_OPINION_SYSTEM = (
    "You read an EFSA scientific opinion excerpt about a food additive. Say what the EU's safety conclusion is: "
    "no_concern, concern, restricted (an intake limit applies), banned, or unclear. Copy ONE sentence word-for-word "
    "from the excerpt as `quote` that supports the stance. Do not paraphrase the quote. Summarise in one plain sentence "
    "using advice-only language (never tell the reader what to do)."
)
_LIT_SYSTEM = (
    "You read abstracts of systematic reviews and meta-analyses about an ingredient that an everyday consumer eats. "
    "For each abstract give direction: concern, benefit, or neutral. Mark it neutral (it will be dropped) when it is not "
    "about eating this ingredient as part of an ordinary diet: infants or breastfeeding, supplements or drugs for "
    "patients, tube or intravenous feeding, living or working conditions, or a different substance. "
    "Write the summary as ONE neutral sentence that reports what the review found, for example 'Reviews associate high "
    "intake of free sugars with cardiometabolic disease.' or 'A meta-analysis found canola oil lowered LDL cholesterol.' "
    "Never write a command, never address the reader ('you', 'your'), never start with a verb such as Limit, Avoid, "
    "Consume, Choose, Consider or Be aware. Use only the PMIDs given. Never add a PMID that is not in the list. "
    "Also give takeaway: ONE short neutral sentence (at most 18 words) that sums up the kept items for the ingredient, "
    "worded 'may help' / 'may support' for benefits and 'is associated with' for concerns, with no PMID and no study type. For each item also give design (the study type in two or three words, such as 'Meta-analysis', 'Systematic review' or 'Umbrella review') and population (who was studied, only when the review is limited to a group, such as 'Children and adolescents'; otherwise empty). Each item summary must add detail the takeaway lacks: the specific outcomes measured and the direction, and the number of studies if stated. Do not repeat the takeaway. Set substance to the food or substance the review is actually about, in its own words (for example 'added sugars', 'sodium chloride'), and make sure the summary describes that. A finding that cutting back on, reducing or avoiding the ingredient helps (for example 'a low-lactose diet improved IBS symptoms') is NOT a benefit of the ingredient: mark it ingredient_is_exposure false. Set ingredient_is_exposure to true ONLY when the review studies what happens to health when people eat or take in this ingredient; set it false when the ingredient is merely an outcome or marker of something else (for example 'vegan diets are associated with low niacin intake', 'ultra-processed food lowers niacin intake', 'food insecurity is associated with anaemia and low ferritin'): those say nothing about the risk or benefit of eating the ingredient."
)
_STANCE_FLAG = {"concern": "eu_concern", "restricted": "eu_restricted", "banned": "eu_banned"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _from_opinion(finding: IngredientFinding, ingredient: Ingredient, opinions: OpinionSource, llm: LLM) -> IngredientFinding | None:
    doi = ingredient.props.get("efsa_doi_url")
    opinion = opinions.get(doi, ingredient.name, ingredient.props.get("e_number")) if doi else None
    if not opinion:
        return None
    reading = llm.structured(_OPINION_SYSTEM, f"Additive: {ingredient.name}\n\n{opinion.title}\n\n{opinion.text}", OpinionReading)
    # The quote must really be in the opinion, otherwise the model made it up.
    if reading.stance == "unclear" or not reading.quote or _norm(reading.quote) not in _norm(opinion.text):
        return None
    flags = list(finding.flags)
    kind = _STANCE_FLAG.get(reading.stance)
    if kind and not any(f.kind == kind for f in flags):
        flags.append(Flag(kind, 1, opinion.doi_url, reading.quote))
    return replace(finding, flags=flags, summary=_join(finding.summary, reading.summary), tier=1, sources=finding.sources + [opinion.doi_url])


_FILLER = {"natural", "organic", "added", "artificial", "and", "the", "with"}


def _stems(text: str) -> set[str]:
    return {re.sub(r"(es|s)$", "", w) for w in re.findall(r"[a-z]{3,}", text.casefold())} - _FILLER


def _same_subject(substance: str, *names: str) -> bool:
    """A review is about the ingredient only if the substance it studies shares a word with the ingredient's name."""
    s = _stems(substance)
    n = set().union(*(_stems(x) for x in names if x))
    return not s or not n or bool(s & n)  # nothing to compare means nothing to reject


def _is_avoidance(summary: str, *names: str) -> bool:
    """'A lactose-reduced diet helped' is a finding about cutting the ingredient, not about eating it."""
    text = summary.casefold()
    for n in {x.casefold() for x in names if x}:
        n = re.escape(n)
        if re.search(rf"(low|lower|reduc\w*|restrict\w*|free|without|avoid\w*|eliminat\w*|exclusion|less)[ -](?:in |of |on )?{n}|{n}[ -](?:reduced?|free|restricted|poor|avoidance|elimination)", text):
            return True
    return False


_ORGANIC = re.compile(r"\b(?:certified\s+|100\s*%\s*|usda\s+)?organic\b|\bbio\b|\bbiologique\b", re.IGNORECASE)


def evidence_term(label: str) -> str:
    """The name to look evidence up by. 'Organic' says how a food was farmed, not what it is, so 'organic cane sugar' is
    researched as 'cane sugar'. The label the user sees keeps the word."""
    stripped = re.sub(r"\s+", " ", _ORGANIC.sub(" ", label)).strip(" ,-")
    return stripped or label


def _from_literature(finding: IngredientFinding, term: str, reviews: ReviewSource, llm: LLM) -> IngredientFinding:
    papers = reviews.search(f"{term} AND (systematic[sb] OR meta-analysis[pt])", 5)
    if not papers:
        return replace(finding, summary=_join(finding.summary, "No strong evidence found."))
    listing = "\n\n".join(f"PMID {p.pmid}: {p.title}\n{p.abstract}" for p in papers)
    reading = llm.structured(_LIT_SYSTEM, f"Ingredient: {term}\n\n{listing}", LiteratureReading)
    known = {p.pmid for p in papers}
    items = [i for i in reading.items if i.pmid in known and i.direction in ("concern", "benefit") and i.ingredient_is_exposure
             and len(i.summary.strip()) >= 15 and not _is_avoidance(i.summary, term, evidence_term(finding.label_name)) and _same_subject(i.substance, term, evidence_term(finding.label_name))]
    if not items:
        return replace(finding, summary=_join(finding.summary, "No strong evidence found."))
    flags = list(finding.flags)
    sources = list(finding.sources)
    for item in items:
        url = f"https://pubmed.ncbi.nlm.nih.gov/{item.pmid}/"
        flags.append(Flag("literature_concern" if item.direction == "concern" else "benefit", 2, url, item.summary, item.design.strip(), item.population.strip()))
        sources.append(url)
    return replace(finding, flags=flags, sources=sources, tier=finding.tier or 2, takeaway=reading.takeaway.strip(), summary=_join(finding.summary, " ".join(i.summary for i in items)))


def find_evidence(finding: IngredientFinding, ingredient: Ingredient | None, opinions: OpinionSource, reviews: ReviewSource, llm: LLM) -> IngredientFinding:
    if ingredient is not None:
        result = _from_opinion(finding, ingredient, opinions, llm)
        if result:
            return result
    term = ingredient.name if ingredient else evidence_term(finding.label_name)
    return _from_literature(finding, term, reviews, llm)
