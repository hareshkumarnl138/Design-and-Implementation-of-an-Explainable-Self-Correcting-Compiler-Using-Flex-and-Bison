"""Deterministic Stage 3.13 context-aware repair and explanation checks."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from diagnosis.repair_context import context_candidate_names, explain_repair

ROOT = Path(__file__).resolve().parent


def run_campaign() -> dict:
    visible_source = (
        "int main(void) {\n"
        "  int total = 7;\n"
        "  return totla;\n"
        "}\n"
    )
    hidden_source = (
        "int main(void) {\n"
        "  { int total = 7; }\n"
        "  return totla;\n"
        "}\n"
    )
    shadow_source = (
        "int main(void) {\n"
        "  int value = 1;\n"
        "  { int value = 2; return valye; }\n"
        "}\n"
    )
    cases = [
        {
            "name": "visible_local_identifier",
            "passed": context_candidate_names(visible_source, 3, 10, "totla") == ["total"],
            "expected": ["total"],
            "actual": context_candidate_names(visible_source, 3, 10, "totla"),
        },
        {
            "name": "out_of_scope_identifier_rejected",
            "passed": context_candidate_names(hidden_source, 3, 10, "totla") == [],
            "expected": [],
            "actual": context_candidate_names(hidden_source, 3, 10, "totla"),
        },
        {
            "name": "shadowed_declaration_resolved",
            "passed": context_candidate_names(shadow_source, 3, 29, "valye") == ["value"],
            "expected": ["value"],
            "actual": context_candidate_names(shadow_source, 3, 29, "valye"),
        },
    ]
    explanation = explain_repair(
        "int main(void) { return totla; }",
        "int main(void) { return total; }",
        rule="FIX003", explanation="Correct to the visible declaration.",
        compiler_validated=True, tac_generated=True, confidence_score=0.91,
    )
    explanation_ok = (
        explanation["semantic_preservation"]["status"] == "not_proven"
        and bool(explanation["unified_diff"])
        and explanation["compiler_validated"]
        and explanation["tac_generated"]
    )
    cases.append({
        "name": "repair_explanation_and_semantic_claim_guard",
        "passed": explanation_ok,
        "expected": "diff plus explicit not_proven semantic status",
        "actual": {
            "diff_present": bool(explanation["unified_diff"]),
            "semantic_status": explanation["semantic_preservation"]["status"],
        },
    })
    passed = sum(item["passed"] for item in cases)
    return {
        "stage": "3.13",
        "campaign": "context-aware repair, semantic-preservation guard and explanation",
        "cases": len(cases),
        "passed": passed,
        "failed": len(cases) - passed,
        "semantic_equivalence_claimed": False,
        "results": cases,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path,
        default=ROOT / "artifacts" / "stage313" / "stage313-report.json",
    )
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.13 context-aware repair campaign")
    for item in report["results"]:
        print(f"[{'PASS' if item['passed'] else 'FAIL'}] {item['name']}")
    print(f"Summary: {report['passed']}/{report['cases']} passed, "
          f"{report['failed']} failed")
    print(f"Report: {args.report}")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
