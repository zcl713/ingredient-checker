"""Live adapters for the data sources: Open Food Facts, Europe PMC, PubMed.

Each satisfies the small protocol its caller needs (intake, evidence), so tests use fakes.
Responses are cached on disk (small, for speed and for rate limits). Cache is optional.
"""
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from ingredient_checker.evidence import Opinion, Paper

UA = {"User-Agent": "IngredientChecker/0.1 (student project)"}
CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache"
OPINION_CHARS = 8000  # roughly 2,000 tokens


class Http:
    def __init__(self, cache: bool = True, min_interval: float = 0.35):
        self.client = httpx.Client(headers=UA, timeout=45, follow_redirects=True)
        self.cache, self.min_interval, self._last = cache, min_interval, 0.0
        if cache:
            CACHE_DIR.mkdir(exist_ok=True)

    def get(self, url: str, params: dict | None = None, cache: bool = True) -> httpx.Response | None:
        use_cache = self.cache and cache
        key = hashlib.sha256(f"{url}{sorted((params or {}).items())}".encode()).hexdigest()[:24]
        path = CACHE_DIR / key
        if use_cache and path.exists():
            return httpx.Response(200, content=path.read_bytes())
        wait = self.min_interval - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.client.get(url, params=params)
        except httpx.HTTPError:
            return None
        finally:
            self._last = time.time()
        if r.status_code != 200:
            return None
        if use_cache:
            path.write_bytes(r.content)
        return r


class OpenFoodFacts:
    FIELDS = ("code,product_name,lang,ingredients_text,ingredients_text_en,ingredients_text_fr,ingredients_text_de,"
              "ingredients_text_es,ingredients_text_it,allergens_tags,traces_tags,categories_tags,image_url,nova_group,nutriscore_grade,"
              "brands,countries_tags,ingredients_analysis_tags,additives_n")

    def __init__(self, http: Http | None = None, host: str = "world.openfoodfacts.org"):
        self.http, self.host = http or Http(), host

    def product(self, barcode: str) -> dict | None:
        r = self.http.get(f"https://{self.host}/api/v2/product/{barcode}", {"fields": self.FIELDS})
        data = r.json() if r else {}
        return data.get("product") if data.get("status") == 1 else None

    def search(self, query: str, n: int = 5) -> list[dict]:
        r = self.http.get("https://search.openfoodfacts.org/search", {"q": query, "page_size": n, "fields": "code,product_name"})
        return r.json().get("hits", []) if r else []

    def category(self, tag: str, country: str | None = None, n: int = 50) -> list[dict]:
        """Products in one category tag (e.g. en:hazelnut-spreads), most scanned first, with the fields a check needs."""
        params = {"categories_tags": tag, "page_size": n, "fields": self.FIELDS, "sort_by": "unique_scans_n"}
        if country:
            params["countries_tags"] = country
        r = self.http.get(f"https://{self.host}/api/v2/search", params)
        try:
            return r.json().get("products", []) if r else []
        except ValueError:  # the search API answers with an HTML page when it is rate-limited
            return []



_KEEP = re.compile(r"abstract|summary|conclusion|acceptable daily|adi|recommendation|safety", re.IGNORECASE)


def trim_opinion(xml_text: str, limit: int = OPINION_CHARS) -> str:
    """Keep the abstract and the sections that state conclusions or intake limits."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""

    def text(el) -> str:
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip()

    parts = [text(a) for a in root.iter("abstract")]
    for sec in root.iter("sec"):
        title = sec.find("title")
        if title is not None and _KEEP.search(text(title)):
            parts.append(text(sec))
    out = "\n\n".join(p for p in parts if p) or text(root)
    return out[:limit]


class EuropePMC:
    BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"

    def __init__(self, http: Http | None = None):
        self.http = http or Http()

    def _pmc_hit(self, query: str, title_pattern: str | None = None) -> dict | None:
        r = self.http.get(f"{self.BASE}/search", {"query": query, "format": "json", "resultType": "lite", "pageSize": 10, "sort": "P_PDATE_D desc"}, cache=False)
        for x in (r.json().get("resultList", {}).get("result", []) if r else []):
            if x.get("pmcid") and (title_pattern is None or re.search(title_pattern, x.get("title", ""), re.IGNORECASE)):
                return x
        return None

    def get(self, doi_url: str, name: str | None = None, e_number: str | None = None) -> Opinion | None:
        """The EFSA opinion for an additive. Pre-2018 opinions are often not in Europe PMC, so
        when the DOI has no full text we look for the newest open-access EFSA Journal opinion whose
        title carries the additive's E-number (a name alone also matches feed and pesticide opinions)."""
        doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi_url)
        hit = self._pmc_hit(f'DOI:"{doi}"')
        if not hit and e_number and (m := re.fullmatch(r"E\s?(\d+\w*)", e_number, re.IGNORECASE)):
            digits = m.group(1)
            hit = self._pmc_hit(f'(TITLE:"E{digits}" OR TITLE:"E {digits}") AND JOURNAL:"EFSA J" AND OPEN_ACCESS:y', title_pattern=rf"E\s?{digits}")
        if not hit:
            return None
        full = self.http.get(f"{self.BASE}/{hit['pmcid']}/fullTextXML")
        text = trim_opinion(full.text) if full else ""
        return Opinion(doi_url, hit.get("title", ""), text) if text else None


class PubMed:
    BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def __init__(self, http: Http | None = None, api_key: str | None = None):
        self.http, self.api_key = http or Http(min_interval=0.4), api_key

    def search(self, term: str, n: int = 5) -> list[Paper]:
        extra = {"api_key": self.api_key} if self.api_key else {}
        r = self.http.get(f"{self.BASE}/esearch.fcgi", {"db": "pubmed", "retmode": "json", "retmax": n, "sort": "relevance", "term": term, **extra})
        ids = r.json().get("esearchresult", {}).get("idlist", []) if r else []
        if not ids:
            return []
        f = self.http.get(f"{self.BASE}/efetch.fcgi", {"db": "pubmed", "retmode": "xml", "id": ",".join(ids), **extra})
        if not f:
            return []
        papers = []
        for art in ET.fromstring(f.text).iter("PubmedArticle"):
            pmid = art.findtext(".//PMID") or ""
            title = "".join(art.find(".//ArticleTitle").itertext()) if art.find(".//ArticleTitle") is not None else ""
            abstract = " ".join("".join(a.itertext()) for a in art.iter("AbstractText"))
            if pmid and abstract:
                papers.append(Paper(pmid, title, abstract[:2500]))
        return papers
