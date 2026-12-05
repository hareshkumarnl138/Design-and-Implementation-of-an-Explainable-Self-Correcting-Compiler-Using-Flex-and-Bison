"""Deterministic Stage 3.16 interprocedural analysis campaign."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from diagnosis.interprocedural_analysis import analyze_interprocedural_project

ROOT = Path(__file__).resolve().parent


def run_campaign() -> dict:
    files = {
        "src/state.c": """
int balance = 0;
int read_balance(void) { return balance; }
void write_balance(void) { balance = 7; }
int relay(void) { write_balance(); return read_balance(); }
int main(void) { return relay(); }
""",
    }
    report = analyze_interprocedural_project(files)
    functions = report["functions"]
    checks = {
        "project_parsed": report["ok"],
        "global_symbol_indexed": report["global_count"] == 1,
        "direct_global_reader_found": any(
            "read_balance" in key for key in report["global_readers"]["balance"]
        ),
        "direct_global_writer_found": any(
            "write_balance" in key for key in report["global_writers"]["balance"]
        ),
        "transitive_caller_effects_propagated": (
            "balance" in functions["src/state.c:main"]["transitive_global_reads"]
            and "balance" in functions["src/state.c:main"]["transitive_global_writes"]
        ),
        "write_to_read_dependency_reported": any(
            edge["global"] == "balance"
            and "write_balance" in edge["from_function"]
            and "read_balance" in edge["to_function"]
            for edge in report["global_dependency_edges"]
        ),
        "fixed_point_converged": report["summary_fixed_point_reached"],
    }
    return {
        "stage": "3.16",
        "checks": checks,
        "passed": sum(checks.values()),
        "total": len(checks),
        "passed_campaign": all(checks.values()),
        "limitations": report["limitations"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path,
        default=ROOT / "artifacts" / "stage316" / "stage316-report.json",
    )
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.16 interprocedural data-flow campaign")
    for name, passed in report["checks"].items():
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    print(f"Summary: {report['passed']}/{report['total']} checks passed")
    print(f"Report: {args.report}")
    return 0 if report["passed_campaign"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
