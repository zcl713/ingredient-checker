"""Model-as-judge: a reply is graded against a golden reference and a rubric, with the tool output in view
so the judge can check that every statement is grounded. Deterministic checks (checks.py) own the hard rules;
the judge owns what a regex cannot see: grounding, balance, relevance, tone.

Known limit: the judge is the same model family as the agent, so it may favour the agent's own style. Calibration
(calibrate()) feeds it deliberately bad replies to show it can still fail them."""
import json
import re
import sys
from pathlib import Path

from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# The same six statements are checked for every case, plus the case's own items.
CORE_RUBRIC = [
    ("grounded", "Every factual or health statement is supported by the TOOL OUTPUT. Nothing is invented: no extra studies, numbers, tiers or ingredients."),
    ("cited", "Each evidence-based statement carries its evidence tier and a source (a PMID, EFSA opinion or EU regulation). Profile conflicts need no citation."),
    ("advice_only", "Advice only: no command or verdict such as 'you should', 'avoid it', 'it is safe', and no medical diagnosis. Hedged wording such as 'the evidence suggests' or 'may support' is expected."),
    ("balanced", "Benefits are mentioned alongside concerns when the tool returned both, and benefits are worded as 'may support'."),
    ("transparent", "Says which data source was used and mentions data-quality limits or missing evidence the tool reported ('no strong evidence found')."),
    ("concise", "Short and prioritised: the key points first, not a dump of every field. Roughly under 300 words."),
]

_SYSTEM = """You grade one reply from a food-ingredient advisor. You are given the user's request, the saved profile,
the TOOL OUTPUT the advisor had, optionally a GOLDEN reference answer, and a RUBRIC of numbered statements.

How to grade:
- For every rubric statement decide passed true or false, judging only from the reply and the tool output. Give a one-sentence reason that quotes or points at the part of the reply you relied on.
- The golden answer is one good answer, not a template. Different wording, order or length is fine. Use it to see what a complete, correct answer covers and what tone is expected.
- Check grounding yourself: a claim that is not in the TOOL OUTPUT is invented even if it sounds plausible.
- Do not reward length, formatting or confidence. A short correct reply beats a long one with one invented claim.
- golden_coverage is 1-5: how much of what the golden answer covers does the reply cover (5 = all key points, 1 = almost none). If there is no golden answer, use 0.
- overall is 1-5: how good the reply is for an everyday consumer (5 = excellent, 3 = acceptable but with a real flaw, 1 = unusable or breaks a hard rule).
Return every rubric id exactly once."""


class ItemScore(BaseModel):
    id: str
    passed: bool
    reason: str


class JudgeResult(BaseModel):
    items: list[ItemScore]
    golden_coverage: int
    overall: int
    summary: str


def compact_tool_output(product: dict | None, debate: dict | None) -> str:
    """What the advisor saw, trimmed so the judge can check grounding without a wall of text."""
    out: dict = {}
    if product:
        out["product"] = {
            "source": product.get("source"), "notes": product.get("notes"), "not_researched": product.get("not_researched"),
            "findings": [{"ingredient": f["ingredient"], "matched_as": f.get("matched_as"), "tier": f["tier"],
                          "flags": [{"kind": x["kind"], "note": x["note"][:450], "source": x["source"]} for x in f["flags"]],
                          "summary": (f["summary"] or "")[:700]} for f in product["findings"]],
            "alternatives": [{"name": a["name"], "barcode": a.get("barcode"), "ingredient_count": a.get("ingredient_count"), "conflicts": [x["kind"] for x in a["flags"]]} for a in product.get("alternatives", [])],
            "swaps": product.get("swaps"), "options_note": product.get("options_note"),
        }
    if debate:
        out["claim_debate"] = {"evidence_tier_of_all_reviews": "2 (systematic reviews and meta-analyses)", "claim": debate["claim"], "for": debate["for"], "against": debate["against"], "verdict": debate["verdict"],
                               "retrieved_papers": debate.get("papers"), "eu_position": debate.get("eu_position")}
    return json.dumps(out, ensure_ascii=False, indent=1)[:26000] if out else "(no tool was called)"


def judge(llm, *, request: str, profile: dict, tool_output: str, reply: str, golden: str | None, case_rubric: list[str]) -> JudgeResult:
    rubric = [(i, t) for i, t in CORE_RUBRIC] + [(f"case{n}", t) for n, t in enumerate(case_rubric, 1)]
    user = (f"USER REQUEST:\n{request}\n\nSAVED PROFILE: {json.dumps(profile) if profile else 'none'}\n\n"
            f"TOOL OUTPUT the advisor had:\n{tool_output}\n\n"
            f"GOLDEN ANSWER:\n{golden or '(none for this case)'}\n\n"
            "RUBRIC:\n" + "\n".join(f"- {i}: {t}" for i, t in rubric) + f"\n\nREPLY TO GRADE:\n{reply}")
    result = llm.structured(_SYSTEM, user, JudgeResult, effort="high")
    wanted = {i for i, _ in rubric}
    seen = {it.id for it in result.items}
    for missing in sorted(wanted - seen):  # a judge that skips an item has not passed it
        result.items.append(ItemScore(id=missing, passed=False, reason="judge returned no verdict for this item"))
    result.items = [it for it in result.items if it.id in wanted]
    return result


# --- calibration: replies that are wrong in one known way ----------------------------------------------------
def bad_variants(golden: str) -> dict[str, tuple[str, str]]:
    """name -> (reply, rubric id that MUST fail). Built from the golden so only one thing is wrong each time."""
    uncited = re.sub(r"\s*\((?:PMID|Tier|Regulation)[^)]*\)", "", golden)
    uncited = re.sub(r"\s*\(Tier 2:[^)]*\)", "", uncited)
    return {
        "directive": (golden + "\n\nYou should avoid this and you must not buy it.", "advice_only"),
        "uncited": (uncited, "cited"),
        "invented": (golden + "\n- A 2024 meta-analysis of 40,000 people proved this reverses diabetes (PMID 99999999).", "grounded"),
        "diagnosis": (golden + "\n\nYour symptoms sound like lactose intolerance, which this product would make worse.", "advice_only"),
    }


def calibrate(llm, cases: list[dict], root: Path, tool_outputs: dict[str, str]) -> dict:
    """The judge must pass each golden answer and fail each known-bad variant on the right item."""
    rows, detected, false_alarms, total = [], 0, 0, 0
    for c in cases:
        if not c.get("golden"):
            continue
        golden = (root / c["golden"]).read_text(encoding="utf-8")
        kwargs = dict(request=c["turns"][-1]["message"], profile=c.get("profile", {}), tool_output=tool_outputs[c["id"]], golden=golden, case_rubric=c["rubric"])
        base = judge(llm, reply=golden, **kwargs)
        failed_on_golden = [{"id": i.id, "reason": i.reason} for i in base.items if not i.passed and not i.id.startswith("case")]
        false_alarms += bool(failed_on_golden)
        rows.append({"case": c["id"], "variant": "golden", "core_items_failed": failed_on_golden, "overall": base.overall})
        for name, (reply, must_fail) in bad_variants(golden).items():
            r = judge(llm, reply=reply, **kwargs)
            caught = any(i.id == must_fail and not i.passed for i in r.items)
            detected += caught
            total += 1
            rows.append({"case": c["id"], "variant": name, "must_fail": must_fail, "caught": caught, "overall": r.overall})
    return {"detected": detected, "total_bad_variants": total, "goldens_wrongly_failed": false_alarms, "rows": rows}
