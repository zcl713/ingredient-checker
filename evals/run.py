"""Offline eval suite. Deterministic checks first; model-graded checks only with --llm.

    python evals/run.py              # entity matching, guardrail Check 1, product flags (live Open Food Facts, no model)
    python evals/run.py --llm        # also: claim debate structure, model guardrail, model-as-judge rubric (needs Gemini)

Numbers go to evals/results.json so they can be quoted in DESIGN.md. Reads expectations from the
JSONL files, which come from independent knowledge, not from this code's output.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ingredient_checker.analysis import flag_ingredients  # noqa: E402
from ingredient_checker.guardrail import check_directives, check_reply  # noqa: E402
from ingredient_checker.intake import resolve  # noqa: E402
from ingredient_checker.matching import load_matcher  # noqa: E402
from ingredient_checker.models import Profile  # noqa: E402
from ingredient_checker.sources import OpenFoodFacts  # noqa: E402

EVALS = Path(__file__).parent


def load(name):
    return [json.loads(line) for line in (EVALS / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def entity_matching():
    matcher, rows = load_matcher(), load("entity_matching.jsonl")
    wrong = []
    for r in rows:
        found = matcher.match(r["label"])
        got = found.id if found else None
        # E322 has sub-forms (E322i, E322ii): matching the family counts
        if not (got == r["expected"] or (got and r["expected"] and got.startswith(r["expected"]))):
            wrong.append({"label": r["label"], "expected": r["expected"], "got": got})
    return {"passed": len(rows) - len(wrong), "total": len(rows), "failures": wrong}


def guardrail(llm=None, k=3):
    rows, failures, total = load("guardrail.jsonl"), [], 0
    for r in rows:
        if r["needs_model"] and llm is None:
            continue
        runs = 1 if not r["needs_model"] else k  # pass^k: a hard rule must hold on every run
        total += 1
        for _ in range(runs):
            res = check_reply(r["reply"], [], llm) if llm else check_directives(r["reply"])
            if res.ok != r["should_pass"]:
                failures.append({"reply": r["reply"], "should_pass": r["should_pass"]})
                break
    return {"passed": total - len(failures), "total": total, "k": k if llm else 1, "failures": failures}


class _NoTranslate:  # product flags use multilingual keywords, so the model is not needed here
    def structured(self, system, user, schema, effort="low", image=None):
        return schema(ingredients=user.split("\n"))


def products(llm=None):
    matcher, off, failures, skipped, total = load_matcher(), OpenFoodFacts(), [], [], 0
    for r in load("products.jsonl"):
        try:
            ilist = resolve(r["barcode"], off=off, llm=llm or _NoTranslate())
        except LookupError:
            skipped.append(r["name"]); continue
        if not getattr(ilist, "label_names", None):
            skipped.append(r["name"]); continue
        total += 1
        findings = flag_ingredients(ilist, Profile(**r["profile"]), matcher)
        kinds = {f.kind for fd in findings for f in fd.flags}
        text = " ".join(fd.label_name.lower() for fd in findings if fd.flags)
        problems = []
        for want in r.get("must_flag", []):
            if want not in kinds: problems.append(f"expected a {want} flag")
        if r.get("must_flag_ingredients_matching") and not any(w in text for w in r["must_flag_ingredients_matching"]):
            problems.append("expected flagged ingredient not found")
        for bad in r.get("must_not_flag_kind", []):
            if bad in kinds: problems.append(f"unexpected {bad} flag")
        if r.get("must_not_flag_any") and kinds - {"eu_concern"}:
            problems.append(f"unexpected flags {sorted(kinds)}")
        if problems: failures.append({"name": r["name"], "problems": problems})
    return {"passed": total - len(failures), "total": total, "skipped_not_found": skipped, "failures": failures}


def claims(llm):
    from ingredient_checker.debate import run_debate
    from ingredient_checker.sources import PubMed
    reviews, out, failures = PubMed(), [], []
    for r in load("claims.jsonl"):
        d = run_debate(r["claim"], reviews, llm)
        problems = []
        for case in (d.for_case, d.against_case):
            if not case.pmids: problems.append(f"{case.stance} case cites no retrieved review")
            if not case.reasoning: problems.append(f"{case.stance} case returned no reasoning")
        if not re.search(r"supported|not_supported|mixed|insufficient", d.verdict.conclusion): problems.append("verdict missing")
        out.append({"claim": r["claim"], "conclusion": d.verdict.conclusion, "reasoning_inspected": d.reasoning_inspected})
        if problems: failures.append({"claim": r["claim"], "problems": problems})
    return {"passed": len(out) - len(failures), "total": len(out), "verdicts": out, "failures": failures}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--llm", action="store_true"); a = ap.parse_args()
    llm = None
    if a.llm:
        from ingredient_checker.llm import GeminiLLM
        llm = GeminiLLM()
    t = time.time()
    results = {"entity_matching": entity_matching(), "guardrail": guardrail(llm), "products": products(llm)}
    if llm:
        results["claims"] = claims(llm)
        results["llm_usage"] = llm.usage
    results["seconds"] = round(time.time() - t, 1)
    (EVALS / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    for name, r in results.items():
        if isinstance(r, dict) and "total" in r:
            print(f"{name:16} {r['passed']}/{r['total']}", "" if not r["failures"] else f"  FAILURES: {json.dumps(r['failures'], ensure_ascii=False)[:600]}")
    print("skipped (barcode not found):", results["products"]["skipped_not_found"])
    return 0 if all(r["passed"] == r["total"] for r in results.values() if isinstance(r, dict) and "total" in r) else 1


if __name__ == "__main__":
    sys.exit(main())
