"""Run compiler stress, mutation, parser recovery and corpus regression campaigns."""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from compiler.robustness import generate_mutations, generate_stress_inputs, recovery_input

ROOT = Path(__file__).resolve().parent


def resolve_parser_path(parser: Path) -> Path:
    """Resolve the MinGW/MSYS2 .exe suffix when running on Windows."""
    if parser.is_file():
        return parser
    if parser.suffix.lower() != ".exe":
        windows_executable = parser.with_name(parser.name + ".exe")
        if windows_executable.is_file():
            return windows_executable
    return parser


def run_parser(parser: Path, case, timeout: float) -> dict:
    env = os.environ.copy()
    env.setdefault("ASAN_OPTIONS", "detect_leaks=1:halt_on_error=1")
    env.setdefault("UBSAN_OPTIONS", "halt_on_error=1:print_stacktrace=1")
    try:
        result = subprocess.run(
            [str(parser.resolve()), "-"], input=case.source, text=True,
            capture_output=True, timeout=timeout, cwd=ROOT, env=env,
        )
        stderr = result.stderr
        sanitizer_hit = any(marker in stderr for marker in (
            "AddressSanitizer", "LeakSanitizer", "UndefinedBehaviorSanitizer",
            "runtime error:", "SUMMARY: AddressSanitizer",
        ))
        expected = case.expected_success
        passed = (result.returncode == (0 if expected else 1))
        if case.expected_diagnostics:
            passed = passed and stderr.count("SYN100") >= case.expected_diagnostics
        if sanitizer_hit:
            passed = False
        reason = "expected parser outcome observed" if passed else (
            f"expected {'success' if expected else 'rejection'}, "
            f"got exit={result.returncode}; stderr={stderr[:1200]!r}"
        )
        return {
            "name": case.name, "category": case.category, "passed": passed,
            "expected_success": expected, "exit_code": result.returncode,
            "diagnostic_count": stderr.count("SYN100"),
            "sanitizer_detected": sanitizer_hit, "reason": reason,
            "source": case.source,
        }
    except subprocess.TimeoutExpired:
        return {
            "name": case.name, "category": case.category, "passed": False,
            "expected_success": case.expected_success, "exit_code": None,
            "diagnostic_count": 0, "sanitizer_detected": False,
            "reason": f"parser exceeded {timeout:g}s timeout", "source": case.source,
        }

def load_corpus(corpus_dir: Path):
    manifest_path = corpus_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = []
    from compiler.robustness import RobustnessInput
    for item in manifest["cases"]:
        source_path = corpus_dir / item["file"]
        cases.append(RobustnessInput(
            item["name"], source_path.read_text(encoding="utf-8"),
            item["expected_success"], "regression_corpus",
            item.get("expected_diagnostics", 0),
        ))
    return cases

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parser", type=Path, default=ROOT / "compiler" / "build" / "parser")
    ap.add_argument("--seed", type=int, default=39039)
    ap.add_argument("--stress-cases", type=int, default=24)
    ap.add_argument("--mutation-cases", type=int, default=24)
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--corpus-dir", type=Path, default=ROOT / "tests" / "regression_corpus")
    ap.add_argument("--failure-dir", type=Path, default=ROOT / "artifacts" / "stage39-failures")
    ap.add_argument("--report", type=Path, default=ROOT / "artifacts" / "stage39-report.json")
    args = ap.parse_args(argv)
    if args.timeout <= 0:
        ap.error("--timeout must be positive")
    args.parser = resolve_parser_path(args.parser)
    if not args.parser.is_file():
        windows_hint = args.parser.with_name(args.parser.name + ".exe")
        ap.error(
            f"parser executable not found: {args.parser}. "
            "Run 'make clean && make' from the repository root. "
            f"On Windows, also check for: {windows_hint}"
        )
    try:
        cases = load_corpus(args.corpus_dir)
        cases += generate_stress_inputs(args.seed, args.stress_cases)
        cases += generate_mutations(args.seed ^ 0x39, args.mutation_cases)
        cases.append(recovery_input())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        ap.error(str(exc))
    results = [run_parser(args.parser, case, args.timeout) for case in cases]
    args.failure_dir.mkdir(parents=True, exist_ok=True)
    failures = [item for item in results if not item["passed"]]
    for item in failures:
        stem = item["name"]
        (args.failure_dir / f"{stem}.c").write_text(item["source"], encoding="utf-8")
        metadata = {key: value for key, value in item.items() if key != "source"}
        metadata.update({"seed": args.seed, "replay_command": (
            f"python robustness_validate.py --seed {args.seed} --stress-cases "
            f"{args.stress_cases} --mutation-cases {args.mutation_cases}"
        )})
        (args.failure_dir / f"{stem}.json").write_text(
            json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    mutation_results = [r for r in results if r["category"].startswith("mutation:")]
    killed = sum(not r["expected_success"] and r["passed"] for r in mutation_results)
    surviving = sum(r["expected_success"] and r["passed"] for r in mutation_results)
    report = {
        "seed": args.seed, "total": len(results),
        "passed": len(results) - len(failures), "failed": len(failures),
        "mutation_cases": len(mutation_results),
        "mutation_rejected_as_expected": killed,
        "valid_mutations_accepted_as_expected": surviving,
        "cases": [{k: v for k, v in r.items() if k != "source"} for r in results],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Stage 3.9 robustness campaign — seed={args.seed}")
    print(f"Regression corpus: {len(load_corpus(args.corpus_dir))} cases")
    print(f"Stress cases: {args.stress_cases}; mutation cases: {len(mutation_results)}")
    print(f"Mutation outcomes: {killed} invalid mutants rejected; {surviving} valid mutants accepted")
    for item in failures:
        print(f"[FAIL] {item['name']}: {item['reason']}")
    print(f"Summary: {report['passed']}/{report['total']} passed, {report['failed']} failed")
    print(f"Report: {args.report}")
    if failures:
        print(f"Failure inputs saved to: {args.failure_dir}")
    return 1 if failures else 0

if __name__ == "__main__":
    raise SystemExit(main())
