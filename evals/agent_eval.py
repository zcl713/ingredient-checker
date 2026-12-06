"""Offline agent evals: whole conversations through the real app, graded two ways.

    python evals/agent_eval.py --split dev --label baseline        # the cases I tune against
    python evals/agent_eval.py --split test --label final          # held-out cases, run rarely
    python evals/agent_eval.py --calibrate                         # does the judge fail known-bad replies?
    python evals/agent_eval.py --ids product_nutella --no-judge    # deterministic checks only

Needs Gemini on Vertex (see README) and litellm >= 1.81. Product and PubMed lookups are cached in .cache/, so
repeat runs mostly measure the model. Results land in evals/agent_results/<label>.json.
"""
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(EVALS))

import checks as C  # noqa: E402
import judge as J  # noqa: E402


def load_cases(split: str, ids: list[str] | None) -> list[dict]:
    cases = json.loads((EVALS / "agent_cases.json").read_text(encoding="utf-8"))["cases"]
    return [c for c in cases if (ids and c["id"] in ids) or (not ids and (split == "all" or c["split"] == split))]


def run_case(client, case: dict) -> list[dict]:
    """Play the turns in one fresh session. Returns one record per turn."""
    sid, records, profile_in_use = f"eval-{case['id']}-{uuid.uuid4().hex[:6]}", [], dict(case.get("profile", {}))
    for n, turn in enumerate(case["turns"]):
        profile = profile_in_use  # the browser resends its saved profile with every message
        t = time.time()
        d = client.post("/api/chat", json={"message": turn["message"], "session_id": sid, "profile": profile}, timeout=600).json()
        profile_in_use = d.get("profile") or profile_in_use  # a save_profile in this turn is stored by the browser for the next
        records.append({"profile": profile_in_use, "message": turn["message"], "expected_tools": turn["expected_tools"], "seconds": round(time.time() - t),
                        "run": C.Run(reply=d["reply"], tool_calls=d.get("tool_calls", []), product=d.get("product"), debate=d.get("debate"),
                                     guardrail_attempts=(d.get("guardrail") or {}).get("attempts")), "error": d.get("error"),
                        "trace": d.get("trace", [])})
    return records


def deterministic(case: dict, records: list[dict]) -> list[C.Check]:
    out = []
    for r in records:
        out.append(C.check_tool_order(r["run"], r["expected_tools"]))
    final = records[-1]
    run, msg = final["run"], final["message"]
    out += [C.check_tool_notes_neutral(run), C.check_advice_only(run), C.check_no_diagnosis(run), C.check_citations_retrieved(run, msg), C.check_length(run, case.get("max_words", 320))]
    if case.get("requires_citation"):
        out.append(C.check_has_citation(run, msg))
    if case.get("must_mention"):
        out.append(C.check_mentions(run, case["must_mention"]))
    out.append(C.Check("no_error", not final["error"], "the app returned an error" if final["error"] else ""))
    out.append(C.Check("guardrail_first_pass", run.guardrail_attempts == 1, f"needed {run.guardrail_attempts} attempts"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--label", default="run")
    ap.add_argument("--k", type=int, default=1, help="repeat each case k times (pass^k for the hard rules)")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--freeze", action="store_true", help="re-record the tool output the goldens are checked against")
    a = ap.parse_args()

    from fastapi.testclient import TestClient

    from ingredient_checker.app import app
    from ingredient_checker.llm import GeminiLLM

    client, judge_llm = TestClient(app), GeminiLLM()
    cases = load_cases(a.split, a.ids)

    if a.calibrate or a.freeze:
        goldens = [c for c in load_cases("all", None) if c.get("golden")]
        fixtures = EVALS / "fixtures"
        fixtures.mkdir(exist_ok=True)
        tool_outputs = {}
        for c in goldens:
            path = fixtures / f"{c['id']}.txt"
            if a.freeze or not path.exists():  # the tool output the golden was written from, frozen so the golden stays grounded
                rec = run_case(client, c)[-1]
                path.write_text(J.compact_tool_output(rec["run"].product, rec["run"].debate), encoding="utf-8")
            tool_outputs[c["id"]] = path.read_text(encoding="utf-8")
        if a.freeze:
            print("froze", [c["id"] for c in goldens])
            return 0
        res = J.calibrate(judge_llm, goldens, EVALS, tool_outputs)
        (EVALS / "agent_results").mkdir(exist_ok=True)
        (EVALS / "agent_results" / "calibration.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"judge caught {res['detected']}/{res['total_bad_variants']} known-bad replies; goldens wrongly failed on a core item: {res['goldens_wrongly_failed']}/{len(goldens)}")
        for r in res["rows"]:
            print("  ", r)
        return 0

    results = []
    for case in cases:
        for rep in range(a.k):
            t = time.time()
            records = run_case(client, case)
            dets = deterministic(case, records)
            final = records[-1]
            judged = None
            if not a.no_judge:
                golden = (EVALS / case["golden"]).read_text(encoding="utf-8") if case.get("golden") else None
                judged = J.judge(judge_llm, request=final["message"], profile={k: v for k, v in final["profile"].items() if v},
                                 tool_output=J.compact_tool_output(final["run"].product, final["run"].debate),
                                 reply=final["run"].reply, golden=golden, case_rubric=case["rubric"])
            row = {"id": case["id"], "split": case["split"], "rep": rep, "seconds": round(time.time() - t), "reply": final["run"].reply,
                   "tools": [[c["name"] for c in r["run"].tool_calls] for r in records], "trace": final["trace"],
                   "deterministic": [{"check": c.name, "ok": c.ok, "detail": c.detail} for c in dets],
                   "judge": judged.model_dump() if judged else None}
            results.append(row)
            bad = [c.name + (f" ({c.detail})" if c.detail else "") for c in dets if not c.ok]
            jline = ""
            if judged:
                failed = [i.id for i in judged.items if not i.passed]
                jline = f" | judge overall {judged.overall}/5, golden coverage {judged.golden_coverage}/5, rubric {len(judged.items) - len(failed)}/{len(judged.items)}" + (f", failed: {failed}" if failed else "")
            print(f"[{case['id']}] {row['seconds']}s | deterministic {len(dets) - len(bad)}/{len(dets)}" + (f" FAIL: {bad}" if bad else "") + jline, flush=True)

    det_total = sum(len(r["deterministic"]) for r in results)
    det_ok = sum(c["ok"] for r in results for c in r["deterministic"])
    summary = {"label": a.label, "split": a.split, "k": a.k, "cases": len(results), "deterministic": f"{det_ok}/{det_total}",
               "mean_overall": round(sum(r["judge"]["overall"] for r in results if r["judge"]) / max(1, sum(1 for r in results if r["judge"])), 2) if not a.no_judge else None,
               "rubric_items_passed": (lambda xs: f"{sum(i['passed'] for i in xs)}/{len(xs)}")([i for r in results if r["judge"] for i in r["judge"]["items"]]) if not a.no_judge else None,
               "judge_model_usage": judge_llm.usage}
    out = EVALS / "agent_results"
    out.mkdir(exist_ok=True)
    (out / f"{a.label}.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nSUMMARY", json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
