"""Deterministic Stage 3.12 multi-candidate repair ranking campaign."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from diagnosis.repair_ranking import validate_and_rank_candidates

ROOT = Path(__file__).resolve().parent


CASES = [
    {
        "name": "missing_semicolon",
        "source": "int main(void) {\n int total = 1\n return total;\n}\n",
        "expect_safe": True,
        "minimum_candidates": 1,
    },
    {
        "name": "unique_identifier_typo",
        "source": "int main(void) { int total = 1; return totla; }",
        "expect_safe": True,
        "minimum_candidates": 1,
    },
    {
        "name": "ambiguous_identifier_typo",
        "source": (
            "int main(void) {\n"
            " int cat = 1;\n"
            " int car = 2;\n"
            " return cap;\n"
            "}\n"
        ),
        "expect_safe": False,
        "minimum_candidates": 2,
    },
]


def run_campaign() -> dict:
    results = []
    for case in CASES:
        ranked = validate_and_rank_candidates(case["source"])
        passed = (
            ranked["safe_to_apply"] == case["expect_safe"]
            and ranked["candidate_count"] >= case["minimum_candidates"]
            and all(
                item["eligible"] == (
                    item["compiler_validated"] and item["tac_generated"]
                )
                for item in ranked["candidates"]
            )
            and (
                ranked["safe_to_apply"]
                or ranked["recommended_source"] == case["source"]
            )
        )
        results.append({
            "name": case["name"],
            "passed": passed,
            "expected_safe_to_apply": case["expect_safe"],
            "safe_to_apply": ranked["safe_to_apply"],
            "candidate_count": ranked["candidate_count"],
            "eligible_count": ranked["eligible_count"],
            "selected_candidate_id": ranked["selected_candidate_id"],
            "ranking_margin": ranked["ranking_margin"],
            "confidence_threshold": ranked["confidence_threshold"],
            "minimum_ranking_margin": ranked["minimum_ranking_margin"],
            "candidates": [
                {key: value for key, value in item.items() if key != "source"}
                for item in ranked["candidates"]
            ],
            "original_preserved_when_not_safe": (
                ranked["recommended_source"] == case["source"]
                if not ranked["safe_to_apply"] else None
            ),
        })
    passed_count = sum(item["passed"] for item in results)
    return {
        "stage": "3.12",
        "campaign": "multi-candidate repair ranking and confidence-based selection",
        "cases": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "confidence_is_calibrated_probability": False,
        "results": results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path,
        default=ROOT / "artifacts" / "stage312" / "stage312-report.json",
    )
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.12 multi-candidate repair ranking campaign")
    print(f"Scenarios: {report['cases']}")
    for result in report["results"]:
        print(
            f"[{'PASS' if result['passed'] else 'FAIL'}] {result['name']}: "
            f"candidates={result['candidate_count']}, "
            f"eligible={result['eligible_count']}, "
            f"safe_to_apply={result['safe_to_apply']}"
        )
    print(f"Summary: {report['passed']}/{report['cases']} passed, "
          f"{report['failed']} failed")
    print(f"Report: {args.report}")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
