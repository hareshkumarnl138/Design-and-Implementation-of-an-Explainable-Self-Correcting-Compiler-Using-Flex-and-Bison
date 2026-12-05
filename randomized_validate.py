"""Run reproducible randomized native-vs-TAC differential validation."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from compiler.native_validate import _resolve_executable
from compiler.randomized_testing import run_randomized_differential

ROOT = Path(__file__).resolve().parent
DEFAULT_COMPILER = ROOT / "compiler" / "build" / "parser"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7351, help="reproducible PRNG seed")
    parser.add_argument("--cases", type=int, default=20, help="number of generated C programs (1..500)")
    parser.add_argument("--compiler", type=Path, default=DEFAULT_COMPILER,
                        help="path to the Flex/Bison parser executable")
    parser.add_argument("--target-abi", choices=("lp64", "llp64"), default="lp64")
    parser.add_argument("--native-compiler", default="cc",
                        help="GCC/Clang executable used for native execution")
    parser.add_argument("--compile-timeout", type=float, default=20.0)
    parser.add_argument("--run-timeout", type=float, default=5.0)
    args = parser.parse_args(argv)

    if args.cases < 1 or args.cases > 500:
        parser.error("--cases must be between 1 and 500")
    if args.compile_timeout <= 0 or args.run_timeout <= 0:
        parser.error("timeouts must be greater than zero")

    try:
        _resolve_executable(args.native_compiler)
        report = run_randomized_differential(
            seed=args.seed,
            count=args.cases,
            source_compiler=args.compiler,
            target_abi=args.target_abi,
            native_compiler=args.native_compiler,
            compile_timeout=args.compile_timeout,
            run_timeout=args.run_timeout,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"randomized validation: {exc}", file=sys.stderr)
        return 2

    print(f"Randomized differential validation — seed={report.seed}")
    for case in report.cases:
        status = "PASS" if case.passed else "FAIL"
        print(f"[{status}] case {case.index:04d}: {case.reason}")
        if case.passed:
            print(f"       stdout={case.stdout.rstrip()!r}; return={case.return_value!r}")
        else:
            print("       Generated source:")
            for line in case.source.splitlines():
                print(f"         {line}")

    print(
        f"Summary: {report.passed_count}/{report.requested_cases} passed, "
        f"{report.failed_count} failed."
    )
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
