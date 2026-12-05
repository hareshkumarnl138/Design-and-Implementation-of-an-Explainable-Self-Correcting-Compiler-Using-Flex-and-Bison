"""Stage 3.11 fault-injection, compiler-backed repair and equivalence campaign."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from compiler.fault_injection import (
    classify_diagnostics, fault_detected, generate_fault_cases,
    valid_seed_program,
)
from diagnosis.repair import PARSER, repair_source, resolve_parser_path, validate_source

ROOT = Path(__file__).resolve().parent


def tac_output(source: str, timeout: float = 5.0) -> dict:
    parser = resolve_parser_path()
    if not parser.is_file():
        return {"available": False, "ok": False, "detail": "parser executable not found"}
    try:
        result = subprocess.run(
            [str(parser.resolve()), "--tac", "-"], input=source, text=True,
            capture_output=True, cwd=ROOT, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        return {"available": True, "ok": False, "detail": "TAC generation timed out"}
    return {
        "available": True, "ok": result.returncode == 0,
        "stdout": result.stdout, "stderr": result.stderr,
        "detail": result.stderr.strip(),
    }


def run_campaign(regression_dir: Path, failure_dir: Path) -> dict:
    regression_dir.mkdir(parents=True, exist_ok=True)
    failure_dir.mkdir(parents=True, exist_ok=True)

    baseline = valid_seed_program()
    baseline_validation = validate_source(baseline)
    baseline_tac = tac_output(baseline)
    if not baseline_validation["available"] or not baseline_validation["valid"]:
        raise RuntimeError(
            "valid seed program did not pass compiler validation: "
            + baseline_validation["stderr"]
        )
    if not baseline_tac["available"] or not baseline_tac["ok"]:
        raise RuntimeError("valid seed program did not produce TAC: "
                           + baseline_tac.get("detail", ""))

    records = []
    all_detected = True
    repair_checks_passed = True
    for fault in generate_fault_cases():
        invalid = validate_source(fault.source)
        codes = classify_diagnostics(invalid.get("stderr", ""))
        detected = (
            invalid["available"] and not invalid["valid"]
            and fault_detected(fault, invalid.get("stderr", ""))
        )
        all_detected = all_detected and detected

        candidate, repairs = repair_source(fault.source)
        repair_attempted = bool(repairs) and candidate != fault.source
        candidate_validation = validate_source(candidate) if repair_attempted else {
            "available": invalid["available"], "valid": False,
            "stderr": "No automatic repair proposed; manual review required.",
        }
        repair_validated = (
            repair_attempted and candidate_validation["available"]
            and candidate_validation["valid"]
        )
        equivalent = False
        if repair_validated:
            repaired_tac = tac_output(candidate)
            equivalent = (
                repaired_tac["available"] and repaired_tac["ok"]
                and repaired_tac["stdout"] == baseline_tac["stdout"]
            )
            repair_checks_passed = repair_checks_passed and equivalent
        elif fault.automatically_repairable:
            repair_checks_passed = False

        record = {
            "name": fault.name,
            "category": fault.category,
            "description": fault.description,
            "expected_diagnostic": fault.expected_code,
            "diagnostics": codes,
            "detected": detected,
            "repair_expected": fault.automatically_repairable,
            "repair_attempted": repair_attempted,
            "repair_rules": [item.rule for item in repairs],
            "repair_validated_by_compiler": repair_validated,
            "tac_equivalent_to_valid_seed": equivalent if repair_validated else None,
            "status": (
                "repaired_and_equivalent" if repair_validated and equivalent
                else "manual_review_required" if detected and not repair_attempted
                else "failed"
            ),
        }
        records.append(record)

        stem = fault.name
        (regression_dir / f"{stem}.fault.c").write_text(
            fault.source, encoding="utf-8"
        )
        if repair_validated:
            (regression_dir / f"{stem}.repaired.c").write_text(
                candidate, encoding="utf-8"
            )
        metadata = {
            **record,
            "seed_source": baseline,
            "fault_source": fault.source,
            "candidate_source": candidate if repair_attempted else None,
            "candidate_validation": candidate_validation,
        }
        (regression_dir / f"{stem}.json").write_text(
            json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
        )
        if not detected or (
            fault.automatically_repairable and not (repair_validated and equivalent)
        ):
            (failure_dir / f"{stem}.json").write_text(
                json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
            )

    detected_count = sum(item["detected"] for item in records)
    repaired_count = sum(item["repair_validated_by_compiler"] for item in records)
    equivalent_count = sum(
        item["tac_equivalent_to_valid_seed"] is True for item in records
    )
    manual_count = sum(item["status"] == "manual_review_required" for item in records)
    passed = (
        all_detected and repair_checks_passed
        and repaired_count == 2 and equivalent_count == 2
        and manual_count == 2
    )
    return {
        "stage": "3.11",
        "campaign": "semantic-aware fault injection and automated repair validation",
        "seed_cases": len(records),
        "faults_detected": detected_count,
        "repairs_validated": repaired_count,
        "tac_equivalence_matches": equivalent_count,
        "manual_review_cases": manual_count,
        "failed_cases": sum(item["status"] == "failed" for item in records),
        "passed": passed,
        "cases": records,
        "scope": (
            "Deterministic supported-C-subset fault fixtures; repair candidates are "
            "accepted only after compiler validation and TAC-output equivalence. "
            "Semantic cases without an unambiguous safe edit remain suggestion-only."
        ),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--regression-dir", type=Path,
                    default=ROOT / "artifacts" / "stage311-regressions")
    ap.add_argument("--failure-dir", type=Path,
                    default=ROOT / "artifacts" / "stage311-failures")
    args = ap.parse_args(argv)
    report = run_campaign(args.regression_dir, args.failure_dir)
    report_path = args.regression_dir / "stage311-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Stage 3.11 semantic-aware fault injection and repair validation")
    print(f"Injected faults: {report['seed_cases']}")
    print(f"Faults detected: {report['faults_detected']}/{report['seed_cases']}")
    print(f"Compiler-validated repairs: {report['repairs_validated']}")
    print(f"TAC equivalence matches: {report['tac_equivalence_matches']}")
    print(f"Manual-review cases retained: {report['manual_review_cases']}")
    print(f"Failed cases: {report['failed_cases']}")
    print(f"Report: {report_path}")
    for case in report["cases"]:
        print(f"[{case['status'].upper()}] {case['name']}: "
              f"diagnostics={','.join(case['diagnostics']) or 'none'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
