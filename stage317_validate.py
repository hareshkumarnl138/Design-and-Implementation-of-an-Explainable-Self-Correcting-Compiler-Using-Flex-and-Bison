"""Stage 3.17 deterministic whole-program semantic campaign."""
import argparse
import json
from pathlib import Path

from diagnosis.whole_program_semantics import analyze_whole_program_semantics

ROOT = Path(__file__).resolve().parent


def run_campaign():
    files = {
        "src/state.c": """
int state = 0;
int read_state(void) { return state; }
void update_state(void) { state = state + 1; }
int relay(void) { update_state(); return read_state(); }
int pure_add(int a, int b) { return a + b; }
int main(void) { if (state > 0) { update_state(); } return relay(); }
"""
    }
    report = analyze_whole_program_semantics(files)
    main = report["functions"]["src/state.c:main"]
    checks = {
        "whole_project_analysis_succeeded": report["ok"],
        "global_reads_propagated": "state" in main["may_read_globals"],
        "global_writes_propagated": "state" in main["may_write_globals"],
        "write_side_effect_classified": report["functions"]["src/state.c:update_state"]["side_effect_class"] == "writes_global_state",
        "read_side_effect_classified": report["functions"]["src/state.c:read_state"]["side_effect_class"] == "reads_global_state",
        "control_flow_branch_detected": main["control_flow"]["branch_count"] >= 1,
        "pure_function_opportunity_reported": any(x["function"] == "src/state.c:pure_add" for x in report["optimization_recommendations"]),
        "optimization_not_applied_automatically": report["optimization_applied"] is False,
    }
    return {"stage": "3.17", "checks": checks, "passed": sum(checks.values()),
            "total": len(checks), "passed_campaign": all(checks.values()),
            "limitations": report["limitations"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "artifacts/stage317/stage317-report.json")
    args = parser.parse_args(argv)
    report = run_campaign()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, passed in report["checks"].items():
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    print(f"Summary: {report['passed']}/{report['total']} checks passed")
    print(f"Report: {args.report}")
    return 0 if report["passed_campaign"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
