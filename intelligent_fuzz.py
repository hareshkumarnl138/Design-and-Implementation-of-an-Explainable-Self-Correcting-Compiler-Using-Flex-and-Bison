"""Run deterministic grammar-based parser/TAC fuzzing with AST feedback."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from compiler.intelligent_fuzzing import (
    ast_kind_coverage, generate_grammar_programs, minimize_failing_source,
    select_novel_inputs,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_PARSER = ROOT / "compiler" / "build" / "parser"


def resolve_parser(path: Path) -> Path:
    if path.is_file():
        return path
    if path.suffix.lower() != ".exe":
        candidate = path.with_name(path.name + ".exe")
        if candidate.is_file():
            return candidate
    return path


def execute(parser: Path, source: str, mode: str, timeout: float) -> dict:
    try:
        result = subprocess.run(
            [str(parser.resolve()), mode, "-"], input=source, text=True,
            capture_output=True, cwd=ROOT, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "signature": "timeout", "detail": f"{mode} exceeded {timeout}s"}
    stderr = result.stderr
    if result.returncode < 0:
        signature = f"signal:{-result.returncode}"
    elif result.returncode != 0:
        codes = sorted(set(
            part.split("[", 1)[1].split("]", 1)[0]
            for part in stderr.splitlines() if "[" in part and "]" in part
        ))
        signature = "rejected:" + (",".join(codes) if codes else str(result.returncode))
    else:
        signature = "ok"
    if result.returncode == 0 and mode == "--ast":
        try:
            document = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            return {"ok": False, "signature": "ast-json-invalid",
                    "detail": str(exc), "stderr": stderr[:2000]}
        return {"ok": True, "signature": "ok",
                "features": sorted(ast_kind_coverage(document))}
    if result.returncode == 0 and mode == "--tac":
        return {"ok": True, "signature": "ok"}
    return {"ok": False, "signature": signature,
            "detail": stderr[:2000] or result.stdout[:2000]}


def inspect_source(parser: Path, source: str, timeout: float) -> dict:
    ast_result = execute(parser, source, "--ast", timeout)
    if not ast_result["ok"]:
        return {"ok": False, "stage": "parse_or_ast", **ast_result}
    tac_result = execute(parser, source, "--tac", timeout)
    if not tac_result["ok"]:
        return {"ok": False, "stage": "tac_generation", **tac_result}
    return {"ok": True, "stage": "complete", "features": ast_result["features"]}


def locate_bug(stage: str, signature: str) -> str:
    if signature == "timeout":
        return "parser_or_codegen_nontermination"
    if signature.startswith("signal:"):
        return "native_crash_memory_or_signal"
    if signature == "ast-json-invalid":
        return "ast_serialization"
    if stage == "tac_generation":
        return "intermediate_code_generation"
    if signature.startswith("rejected:"):
        if "LEX" in signature:
            return "lexical_analysis"
        if "SYN" in signature:
            return "syntax_analysis"
        if "SEM" in signature:
            return "semantic_analysis"
        return "grammar_or_semantic_acceptance"
    return "unclassified"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parser", type=Path, default=DEFAULT_PARSER)
    ap.add_argument("--seed", type=int, default=31010)
    ap.add_argument("--cases", type=int, default=40)
    ap.add_argument("--timeout", type=float, default=3.0)
    ap.add_argument("--failure-dir", type=Path,
                    default=ROOT / "artifacts" / "stage310-failures")
    ap.add_argument("--regression-dir", type=Path,
                    default=ROOT / "artifacts" / "stage310-regressions")
    ap.add_argument("--minimize-attempts", type=int, default=160)
    args = ap.parse_args(argv)
    if not 1 <= args.cases <= 500:
        ap.error("--cases must be between 1 and 500")
    if args.timeout <= 0 or args.minimize_attempts < 0:
        ap.error("timeout must be positive and minimize-attempts non-negative")
    parser = resolve_parser(args.parser)
    if not parser.is_file():
        ap.error(f"parser executable not found: {parser}; run 'make' first")

    programs = generate_grammar_programs(args.seed, args.cases)
    results = []
    feature_sets = []
    failures = []
    for program in programs:
        result = inspect_source(parser, program.source, args.timeout)
        results.append(result)
        feature_sets.append(frozenset(result.get("features", [])))
        if not result["ok"]:
            failures.append((program, result))

    selected, covered = select_novel_inputs(programs, feature_sets)
    args.failure_dir.mkdir(parents=True, exist_ok=True)
    args.regression_dir.mkdir(parents=True, exist_ok=True)
    for program, result in failures:
        signature = result["signature"]
        stage = result["stage"]

        def predicate(candidate: str) -> bool:
            replay = inspect_source(parser, candidate, args.timeout)
            return (not replay["ok"] and replay["signature"] == signature
                    and replay["stage"] == stage)

        minimized = minimize_failing_source(
            program.source, predicate, max_attempts=args.minimize_attempts
        )
        stem = program.name
        failure_source = args.failure_dir / f"{stem}.c"
        failure_meta = args.failure_dir / f"{stem}.json"
        regression_source = args.regression_dir / f"{stem}.c"
        regression_meta = args.regression_dir / f"{stem}.json"
        failure_source.write_text(minimized, encoding="utf-8")
        regression_source.write_text(minimized, encoding="utf-8")
        metadata = {
            "name": stem, "seed": args.seed, "index": program.index,
            "stage": stage, "failure_signature": signature,
            "likely_bug_location": locate_bug(stage, signature),
            "original_bytes": len(program.source), "minimized_bytes": len(minimized),
            "minimization_attempts": args.minimize_attempts,
            "replay_command": (
                f"python intelligent_fuzz.py --seed {args.seed} --cases {args.cases}"
            ),
            "regression_source": str(regression_source.relative_to(ROOT)),
            "expected": "reproduce the same failure signature",
            "detail": result.get("detail", ""),
        }
        encoded = json.dumps(metadata, indent=2) + "\n"
        failure_meta.write_text(encoded, encoding="utf-8")
        regression_meta.write_text(encoded, encoding="utf-8")

    report = {
        "seed": args.seed, "generated": len(programs),
        "passed": len(programs) - len(failures), "failed": len(failures),
        "ast_feature_kinds": sorted(covered),
        "novel_corpus_inputs": [item.name for item in selected],
        "feedback_model": "AST node-kind structural coverage (not machine-code edge coverage)",
        "failures": [
            {"name": p.name, "stage": r["stage"], "signature": r["signature"],
             "likely_bug_location": locate_bug(r["stage"], r["signature"])}
            for p, r in failures
        ],
    }
    report_path = args.failure_dir / "stage310-report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Stage 3.10 grammar-based fuzz campaign — seed={args.seed}")
    print(f"Generated programs: {len(programs)}")
    print(f"AST structural features: {len(covered)} kinds")
    print(f"Novel corpus inputs retained: {len(selected)}")
    for failure in report["failures"]:
        print(f"[FAIL] {failure['name']}: {failure['stage']} / "
              f"{failure['signature']} -> {failure['likely_bug_location']}")
    print(f"Summary: {report['passed']}/{report['generated']} passed, "
          f"{report['failed']} failed")
    print(f"Report: {report_path}")
    if failures:
        print(f"Minimized failures: {args.failure_dir}")
        print(f"Regression-ready fixtures: {args.regression_dir}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
