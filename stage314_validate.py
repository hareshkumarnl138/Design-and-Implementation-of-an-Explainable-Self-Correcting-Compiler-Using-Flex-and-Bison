"""Stage 3.14 semantic repair and regression-based behaviour validation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from diagnosis.semantic_repair import (
    generate_semantic_candidates, rank_semantic_candidate,
    verify_regression_contract,
)

ROOT = Path(__file__).resolve().parent
SOURCE = (
    "int main(int input) {\n"
    "    int result;\n"
    "    if (input > 0) {\n"
    "        result = input;\n"
    "    }\n"
    '    printf("%d\\n", result);\n'
    "    return 0;\n"
    "}\n"
)
CASES = [
    {"args": [-1], "expected_stdout": "0\n", "expected_exit_code": 0},
    {"args": [0], "expected_stdout": "0\n", "expected_exit_code": 0},
    {"args": [3], "expected_stdout": "3\n", "expected_exit_code": 0},
]


def run_campaign() -> dict:
    candidates = generate_semantic_candidates(SOURCE)
    results = []
    for candidate in candidates:
        regression = verify_regression_contract(candidate.source, CASES)
        ranked = rank_semantic_candidate(candidate, regression)
        results.append({
            "candidate_id": candidate.candidate_id,
            "rule": candidate.rule,
            "variable": candidate.variable,
            "declaration_line": candidate.declaration_line,
            "read_line": candidate.read_line,
            "compiler_validated": ranked["compiler_validated"],
            "regression_verified": ranked["regression_verified"],
            "eligible": ranked["eligible"],
            "regression": regression,
        })
    passed = bool(results) and all(
        item["compiler_validated"] and item["regression_verified"] and item["eligible"]
        for item in results
    )
    return {
        "stage": "3.14",
        "campaign": "control-flow-aware semantic repair and regression verification",
        "candidate_count": len(results),
        "passed": sum(
            item["compiler_validated"] and item["regression_verified"] and item["eligible"]
            for item in results
        ),
        "failed": sum(not item["eligible"] for item in results),
        "contract_cases_per_candidate": len(CASES),
        "semantic_equivalence_to_original_claimed": False,
        "passed_campaign": passed,
        "results": results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path,
        default=ROOT / "artifacts" / "stage314" / "stage314-report.json",
    )
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.14 semantic repair and regression campaign")
    for item in report["results"]:
        print(
            f"[{'PASS' if item['eligible'] else 'FAIL'}] {item['variable']}: "
            f"compiler={item['compiler_validated']}, "
            f"regression={item['regression']['passed']}/"
            f"{item['regression']['cases']}"
        )
    print(
        f"Summary: {report['passed']}/{report['candidate_count']} candidates verified, "
        f"{report['failed']} failed"
    )
    print(f"Report: {args.report}")
    return 0 if report["passed_campaign"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
