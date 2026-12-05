"""End-to-end C-to-TAC pipeline with optional TAC optimization.

Run from the repository root:
    python3 compiler_pipeline.py source.c -O0
    python3 compiler_pipeline.py source.c -O1 --blocks --report
    python3 compiler_pipeline.py source.c -O1 --target-abi llp64
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from compiler.tac_optimizer import optimize_tac
from compiler.tac_vm import compare_tac
from compiler.native_validate import compare_native

ROOT = Path(__file__).resolve().parent
DEFAULT_COMPILER = ROOT / "compiler" / "build" / "parser"


def resolve_compiler_path(compiler: Path) -> Path:
    """Resolve GCC/MSYS2 executable names on Windows, where binaries use .exe."""
    if compiler.is_file():
        return compiler
    if compiler.suffix.lower() != ".exe":
        windows_executable = compiler.with_name(compiler.name + ".exe")
        if windows_executable.is_file():
            return windows_executable
    return compiler


def compile_to_tac(source: str, compiler: Path, timeout: float = 15.0) -> str:
    """Run the Flex/Bison compiler and return TAC, raising on compiler errors."""
    compiler = resolve_compiler_path(compiler)
    if not compiler.is_file():
        raise FileNotFoundError(
            f"Compiler executable not found: {compiler}. Build it first with 'make'."
        )
    result = subprocess.run(
        [str(compiler), "--tac", source],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "Compilation failed."
        raise RuntimeError(detail)
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="C source file to compile")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-O0", dest="optimization", action="store_const", const=0,
                      help="emit raw TAC without optimization (default)")
    mode.add_argument("-O1", dest="optimization", action="store_const", const=1,
                      help="apply global CFG data-flow optimizations")
    parser.set_defaults(optimization=0)
    parser.add_argument("--compiler", type=Path, default=DEFAULT_COMPILER,
                        help="path to the compiled Flex/Bison parser")
    parser.add_argument(
        "--target-abi", choices=("lp64", "llp64"), default="lp64",
        help="C data model: lp64 (Unix-like 64-bit) or llp64 (Windows 64-bit)",
    )
    parser.add_argument("--blocks", action="store_true",
                        help="print basic blocks and CFG successors (with -O1)")
    parser.add_argument("--report", action="store_true",
                        help="print before/after TAC instruction counts (with -O1)")
    parser.add_argument(
        "--validate", action="store_true",
        help="execute raw and optimized TAC in the differential VM and compare output/return",
    )
    parser.add_argument(
        "--case", action="append", default=[],
        help="JSON array of main() arguments for one validation case; repeat for a test matrix",
    )
    parser.add_argument(
        "--native-validate", action="store_true",
        help="compile the original C source natively and compare it with raw/optimized TAC",
    )
    parser.add_argument(
        "--native-compiler", default="cc",
        help="native C compiler executable (default: cc; GCC and Clang are supported)",
    )
    parser.add_argument(
        "--native-timeout", type=float, default=5.0,
        help="maximum seconds for each native program execution (default: 5)",
    )
    args = parser.parse_args(argv)
    if (args.validate or args.native_validate) and args.optimization != 1:
        print("differential/native validation requires -O1", file=sys.stderr)
        return 2
    if args.native_timeout <= 0:
        print("--native-timeout must be greater than zero", file=sys.stderr)
        return 2

    try:
        raw = compile_to_tac(args.source, args.compiler)
        if args.optimization == 0:
            sys.stdout.write(raw)
            if args.blocks or args.report:
                print("Note: --blocks and --report require -O1; no optimization was run.",
                      file=sys.stderr)
            return 0

        optimized, blocks = optimize_tac(raw, target_abi=args.target_abi)
        sys.stdout.write(optimized)
        if args.validate:
            import json
            try:
                validation_cases = [json.loads(case) for case in args.case] if args.case else [[]]
                if any(not isinstance(case, list) for case in validation_cases):
                    raise ValueError("each --case value must be a JSON array")
            except (json.JSONDecodeError, ValueError) as exc:
                print(f"differential validation: invalid --case: {exc}", file=sys.stderr)
                return 2
            report = compare_tac(
                raw, optimized, target_abi=args.target_abi, cases=validation_cases
            )
            if not report.passed:
                print(
                    f"Differential validation FAILED ({report.comparisons} case(s)).",
                    file=sys.stderr,
                )
                for index, case in enumerate(report.cases, 1):
                    if not case.equal:
                        print(f"  Case {index}, main args={list(case.args)!r}: {case.reason}",
                              file=sys.stderr)
                        if case.raw is not None:
                            print("  Raw trace:", file=sys.stderr)
                            for entry in case.raw.trace[-8:]:
                                print(f"    {entry}", file=sys.stderr)
                        if case.optimized is not None:
                            print("  Optimized trace:", file=sys.stderr)
                            for entry in case.optimized.trace[-8:]:
                                print(f"    {entry}", file=sys.stderr)
                return 3
            print(
                f"Differential validation PASSED ({report.comparisons} case(s)): "
                "stdout and return values match.",
                file=sys.stderr,
            )
        if args.native_validate:
            import json
            try:
                validation_cases = [json.loads(case) for case in args.case] if args.case else [[]]
                if any(not isinstance(case, list) for case in validation_cases):
                    raise ValueError("each --case value must be a JSON array")
            except (json.JSONDecodeError, ValueError) as exc:
                print(f"native validation: invalid --case: {exc}", file=sys.stderr)
                return 2
            native_report = compare_native(
                args.source, raw, optimized, target_abi=args.target_abi,
                cases=validation_cases, native_compiler=args.native_compiler,
                run_timeout=args.native_timeout,
            )
            if not native_report.passed:
                print(
                    f"Native validation FAILED ({native_report.comparisons} case(s)).",
                    file=sys.stderr,
                )
                for index, case in enumerate(native_report.cases, 1):
                    if not (case.raw_matches_native and case.optimized_matches_native):
                        print(
                            f"  Case {index}, main args={list(case.args)!r}: {case.reason}",
                            file=sys.stderr,
                        )
                        if case.raw_vm is not None:
                            print(f"  Raw TAC trace: {case.raw_vm.trace[-8:]!r}", file=sys.stderr)
                        if case.optimized_vm is not None:
                            print(
                                f"  Optimized TAC trace: {case.optimized_vm.trace[-8:]!r}",
                                file=sys.stderr,
                            )
                return 4
            print(
                f"Native validation PASSED ({native_report.comparisons} case(s)): "
                "native C output/exit status match raw and optimized TAC.",
                file=sys.stderr,
            )
        if args.blocks:
            print("\nBasic blocks and CFG successors:", file=sys.stderr)
            for block in blocks:
                print(f"  {block.name}: {', '.join(block.successors) or '(exit)'}",
                      file=sys.stderr)
        if args.report:
            before = sum(bool(line.strip()) and not line.lstrip().startswith("#")
                         for line in raw.splitlines())
            after = sum(bool(line.strip()) and not line.lstrip().startswith("#")
                        for line in optimized.splitlines())
            print(f"TAC instructions: {before} -> {after} "
                  f"(removed {before - after})", file=sys.stderr)
        return 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"compiler pipeline: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
