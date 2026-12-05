"""Deterministic Stage 3.15 multi-file dependency and repair campaign."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from diagnosis.project_analysis import analyze_and_repair_project

ROOT = Path(__file__).resolve().parent

PROJECT = {
    "src/main.c": (
        '#include "math.h"\n'
        "int main(void) { return ad(4, 5); }\n"
    ),
    "src/math.c": (
        '#include "math.h"\n'
        "int add(int left, int right) { return left + right; }\n"
    ),
    "src/math.h": (
        '#include "math.h"\n'
        "int add(int left, int right);\n"
    ),
}


def run_campaign() -> dict:
    result = analyze_and_repair_project(PROJECT)
    analysis = result["analysis"]
    proposals = result["repair_candidates"]
    eligible = [item for item in proposals if item["eligible"]]
    checks = {
        "all_translation_units_parsed": analysis["translation_units_analyzed"] == 2,
        "cross_file_function_indexed": analysis["function_count"] == 2,
        "quoted_header_dependencies_indexed": len(analysis["include_edges"]) == 2,
        "unique_function_typo_proposed": len(proposals) == 1,
        "whole_project_repair_verified": len(eligible) == 1,
        "original_project_preserved": result["automatic_changes_applied"] is False,
    }
    return {
        "stage": "3.15",
        "campaign": "multi-file analysis, cross-function dependencies and project-wide repair",
        "files": len(PROJECT),
        "translation_units": analysis["translation_units_analyzed"],
        "function_definitions": analysis["function_count"],
        "include_edges": len(analysis["include_edges"]),
        "dependency_edges_before_repair": len(analysis["dependency_edges"]),
        "repair_candidates": len(proposals),
        "eligible_repairs": len(eligible),
        "checks": checks,
        "passed": sum(checks.values()),
        "total": len(checks),
        "passed_campaign": all(checks.values()),
        "limitations": analysis["limitations"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path,
        default=ROOT / "artifacts" / "stage315" / "stage315-report.json",
    )
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.15 multi-file project analysis campaign")
    for name, passed in report["checks"].items():
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    print(f"Summary: {report['passed']}/{report['total']} checks passed")
    print(f"Report: {args.report}")
    return 0 if report["passed_campaign"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
