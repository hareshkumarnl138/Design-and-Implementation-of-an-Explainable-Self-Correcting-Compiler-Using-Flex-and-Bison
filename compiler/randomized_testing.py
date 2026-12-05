"""Seeded generation and differential robustness testing for the supported C subset."""
from __future__ import annotations
import json
import random
import subprocess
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
    profile: str = "baseline"

@dataclass(frozen=True)
class RandomizedCaseResult:
    index: int
    passed: bool
    reason: str
    source: str
    stdout: str = ""
    return_value: int | float | str | None = None
    profile: str = "baseline"

@dataclass(frozen=True)
class RandomizedReport:
    seed: int
    requested_cases: int
    cases: tuple[RandomizedCaseResult, ...]
    @property
    def passed(self) -> bool:
        return len(self.cases) == self.requested_cases and all(c.passed for c in self.cases)
    @property
    def passed_count(self) -> int:
        return sum(c.passed for c in self.cases)
    @property
    def failed_count(self) -> int:
        return len(self.cases) - self.passed_count


def _validate_count(count: int) -> None:
    if count < 1:
        raise ValueError("count must be at least 1")
    if count > 500:
        raise ValueError("count must not exceed 500")


def generate_programs(seed: int, count: int) -> list[GeneratedProgram]:
    """Generate the original bounded Stage 3.7 programs for compatibility."""
    _validate_count(count)
    rng = random.Random(seed)
    programs = []
    loop_kinds = ("for", "while", "do-while")
    for index in range(count):
        initial, step, limit = rng.randint(0, 20), rng.randint(1, 7), rng.randint(1, 5)
        bias, multiplier = rng.randint(1, 11), rng.randint(2, 4)
        modulus = rng.choice((83, 89, 97, 101))
        branch_modulus = rng.choice((2, 3, 5))
        branch_remainder = rng.randrange(branch_modulus)
        loop_kind = loop_kinds[index % len(loop_kinds)]
        lines = [
            "#include <stdio.h>", "", "int main(void) {",
            f"    int case_id = {index};", f"    int value = {initial};",
            f"    int step = {step};", f"    int limit = {limit};",
            f"    int bias = {bias};", f"    int multiplier = {multiplier};",
        ]
        if loop_kind == "for":
            lines += ["    for (int i = 0; i < limit; i++) {",
                      f"        value = (value + step + i * {multiplier}) % {modulus};", "    }"]
        elif loop_kind == "while":
            lines += ["    int i = 0;", "    while (i < limit) {",
                      f"        value = (value * multiplier + step + i) % {modulus};",
                      "        i++;", "    }"]
        else:
            lines += ["    int i = 0;", "    do {",
                      f"        value = (value + step * multiplier + i) % {modulus};",
                      "        i++;", "    } while (i < limit);"]
        lines += [
            f"    if (value % {branch_modulus} == {branch_remainder}) {{",
            f"        value = (value + bias) % {modulus};", "    } else {",
            f"        value = (value + bias * {multiplier}) % {modulus};",
            "    }", '    printf("random[%d]=%d\\n", case_id, value);',
            "    return value % 100;", "}", "",
        ]
        programs.append(GeneratedProgram(index, "\n".join(lines)))
    return programs


def generate_advanced_programs(seed: int, count: int) -> list[GeneratedProgram]:
    """Generate bounded nested-control, boundary, function-call and branch cases."""
    _validate_count(count)
    rng = random.Random(seed)
    programs = []
    profiles = ("nested_control", "integer_boundaries", "function_calls", "branch_expressions")
    for index in range(count):
        profile = profiles[index % len(profiles)]
        a, b = rng.randint(2, 9), rng.randint(2, 9)
        if profile == "nested_control":
            source = f'''#include <stdio.h>
int main(void) {{
    int total = 0;
    for (int i = 0; i < {a}; i++) {{
        int j = 0;
        while (j < {b % 4 + 2}) {{
            if ((i + j) % 2 == 0) total += i + j + 1;
            else total += 2;
            j++;
        }}
    }}
    printf("nested[%d]=%d\\n", {index}, total);
    return total % 100;
}}
'''
        elif profile == "integer_boundaries":
            source = f'''#include <stdio.h>
int main(void) {{
    int high = 2147483647;
    int low = -2147483647;
    int left = high / {a};
    int right = low / {b};
    int value = (left % 97) + (right % 89);
    if (value < 0) value = -value;
    printf("boundary[%d]=%d\\n", {index}, value);
    return value % 100;
}}
'''
        elif profile == "function_calls":
            source = f'''#include <stdio.h>
int combine(int x, int y) {{
    int first = (x * 3 + y * 5) % 97;
    return (first + x * y) % 101;
}}
int adjust(int value) {{
    if (value % 2 == 0) return value + 7;
    return value + 11;
}}
int main(void) {{
    int value = combine({a}, {b});
    value = adjust(value);
    printf("calls[%d]=%d\\n", {index}, value);
    return value % 100;
}}
'''
        else:
            source = f'''#include <stdio.h>
int main(void) {{
    int x = {a};
    int y = {b};
    int value = (x + y * 3) - (x * 2 - y);
    if (value > 20) {{
        if (value % 3 == 0) value = value / 3;
        else value = value % 17;
    }} else {{
        value = value + (x << 1);
    }}
    printf("branch[%d]=%d\\n", {index}, value);
    return value % 100;
}}
'''
        programs.append(GeneratedProgram(index, source, profile))
    return programs


def run_randomized_differential(
    seed: int, count: int, source_compiler: Path, target_abi: str = "lp64",
    native_compiler: str = "cc", compile_timeout: float = 20.0,
    run_timeout: float = 5.0, advanced: bool = False,
    failure_dir: Path | None = None,
) -> RandomizedReport:
    """Compare generated C execution with raw and optimized TAC; fail closed."""
    from compiler_pipeline import compile_to_tac
    programs = generate_advanced_programs(seed, count) if advanced else generate_programs(seed, count)
    results = []
    if failure_dir is not None:
        failure_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compiler-randomized-") as directory:
        root = Path(directory)
        for program in programs:
            source_path = root / f"random_case_{program.index:04d}.c"
            source_path.write_text(program.source, encoding="utf-8")
            try:
                raw = compile_to_tac(str(source_path), source_compiler, timeout=compile_timeout)
                optimized, _ = optimize_tac(raw, target_abi=target_abi)
                report = compare_native(
                    source_path, raw, optimized, target_abi=target_abi, cases=[[]],
                    native_compiler=native_compiler, compile_timeout=compile_timeout,
                    run_timeout=run_timeout,
                )
                case = report.cases[0]
                passed = report.passed
                result = RandomizedCaseResult(
                    program.index, passed,
                    "native C, raw TAC and optimized TAC match" if passed
                    else case.reason or "native/raw/optimized comparison failed",
                    program.source, case.native.stdout if case.native else "",
                    case.optimized_vm.return_value if case.optimized_vm else None,
                    program.profile,
                )
            except (OSError, RuntimeError, NativeValidationError, ValueError,
                    subprocess.TimeoutExpired) as exc:
                result = RandomizedCaseResult(
                    program.index, False, f"{type(exc).__name__}: {exc}",
                    program.source, profile=program.profile,
                )
            results.append(result)
            if not result.passed and failure_dir is not None:
                stem = f"seed_{seed}_case_{program.index:04d}_{program.profile}"
                (failure_dir / f"{stem}.c").write_text(program.source, encoding="utf-8")
                metadata = {"seed": seed, "index": program.index,
                            "profile": program.profile, "reason": result.reason}
                (failure_dir / f"{stem}.json").write_text(
                    json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return RandomizedReport(seed, count, tuple(results))
