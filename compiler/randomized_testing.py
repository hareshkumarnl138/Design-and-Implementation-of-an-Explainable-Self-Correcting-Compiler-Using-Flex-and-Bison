"""Seeded generation and native differential testing for the supported C subset."""
from __future__ import annotations

import random
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .native_validate import NativeValidationError, compare_native
from .tac_optimizer import optimize_tac


@dataclass(frozen=True)
class GeneratedProgram:
    index: int
    source: str


@dataclass(frozen=True)
class RandomizedCaseResult:
    index: int
    passed: bool
    reason: str
    source: str
    stdout: str = ""
    return_value: int | float | str | None = None


@dataclass(frozen=True)
class RandomizedReport:
    seed: int
    requested_cases: int
    cases: tuple[RandomizedCaseResult, ...]

    @property
    def passed(self) -> bool:
        return len(self.cases) == self.requested_cases and all(
            case.passed for case in self.cases
        )

    @property
    def passed_count(self) -> int:
        return sum(case.passed for case in self.cases)

    @property
    def failed_count(self) -> int:
        return len(self.cases) - self.passed_count


def generate_programs(seed: int, count: int) -> list[GeneratedProgram]:
    """Generate bounded, initialized, deterministic C programs with defined behaviour."""
    if count < 1:
        raise ValueError("count must be at least 1")
    if count > 500:
        raise ValueError("count must not exceed 500")

    rng = random.Random(seed)
    programs: list[GeneratedProgram] = []
    loop_kinds = ("for", "while", "do-while")

    for index in range(count):
        initial = rng.randint(0, 20)
        step = rng.randint(1, 7)
        limit = rng.randint(1, 5)
        bias = rng.randint(1, 11)
        multiplier = rng.randint(2, 4)
        modulus = rng.choice((83, 89, 97, 101))
        branch_modulus = rng.choice((2, 3, 5))
        branch_remainder = rng.randrange(branch_modulus)
        loop_kind = loop_kinds[index % len(loop_kinds)]

        lines = [
            "#include <stdio.h>",
            "",
            "int main(void) {",
            f"    int case_id = {index};",
            f"    int value = {initial};",
            f"    int step = {step};",
            f"    int limit = {limit};",
            f"    int bias = {bias};",
            f"    int multiplier = {multiplier};",
        ]

        if loop_kind == "for":
            lines.extend([
                "    for (int i = 0; i < limit; i++) {",
                f"        value = (value + step + i * {multiplier}) % {modulus};",
                "    }",
            ])
        elif loop_kind == "while":
            lines.extend([
                "    int i = 0;",
                "    while (i < limit) {",
                f"        value = (value * multiplier + step + i) % {modulus};",
                "        i++;",
                "    }",
            ])
        else:
            lines.extend([
                "    int i = 0;",
                "    do {",
                f"        value = (value + step * multiplier + i) % {modulus};",
                "        i++;",
                "    } while (i < limit);",
            ])

        lines.extend([
            f"    if (value % {branch_modulus} == {branch_remainder}) {{",
            f"        value = (value + bias) % {modulus};",
            "    } else {",
            f"        value = (value + bias * {multiplier}) % {modulus};",
            "    }",
            '    printf("random[%d]=%d\\\\n", case_id, value);',
            "    return value % 100;",
            "}",
            "",
        ])
        programs.append(GeneratedProgram(index=index, source="\n".join(lines)))

    return programs


def run_randomized_differential(
    seed: int,
    count: int,
    source_compiler: Path,
    target_abi: str = "lp64",
    native_compiler: str = "cc",
    compile_timeout: float = 20.0,
    run_timeout: float = 5.0,
) -> RandomizedReport:
    """Compile, optimize and natively compare each generated C program."""
    from compiler_pipeline import compile_to_tac

    programs = generate_programs(seed, count)
    results: list[RandomizedCaseResult] = []

    with tempfile.TemporaryDirectory(prefix="compiler-randomized-") as directory:
        root = Path(directory)
        for program in programs:
            source_path = root / f"random_case_{program.index:04d}.c"
            source_path.write_text(program.source, encoding="utf-8")
            try:
                raw_tac = compile_to_tac(str(source_path), source_compiler)
                optimized_tac, _ = optimize_tac(raw_tac, target_abi=target_abi)
                native_report = compare_native(
                    source_path,
                    raw_tac,
                    optimized_tac,
                    target_abi=target_abi,
                    cases=[[]],
                    native_compiler=native_compiler,
                    compile_timeout=compile_timeout,
                    run_timeout=run_timeout,
                )
                if not native_report.passed:
                    case = native_report.cases[0]
                    results.append(RandomizedCaseResult(
                        index=program.index,
                        passed=False,
                        reason=case.reason or "native/raw/optimized comparison failed",
                        source=program.source,
                        stdout=case.native.stdout if case.native else "",
                        return_value=case.optimized_vm.return_value if case.optimized_vm else None,
                    ))
                else:
                    case = native_report.cases[0]
                    results.append(RandomizedCaseResult(
                        index=program.index,
                        passed=True,
                        reason="native C, raw TAC and optimized TAC match",
                        source=program.source,
                        stdout=case.native.stdout if case.native else "",
                        return_value=case.optimized_vm.return_value if case.optimized_vm else None,
                    ))
            except (OSError, RuntimeError, NativeValidationError, ValueError) as exc:
                results.append(RandomizedCaseResult(
                    index=program.index,
                    passed=False,
                    reason=f"{type(exc).__name__}: {exc}",
                    source=program.source,
                ))

    return RandomizedReport(seed=seed, requested_cases=count, cases=tuple(results))
