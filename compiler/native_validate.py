"""Native C execution oracle for validating optimized TAC.

Only invoke this module for source code you trust: native programs execute with the
current user's permissions. Unsupported source signatures/TAC instructions fail closed.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .tac_vm import ExecutionResult, UnsupportedTAC, execute_tac
from .type_aware import CType, TypeEnvironment


FUNCTION = re.compile(r"^function\s+([A-Za-z_]\w*):$")
PARAMETER = re.compile(r"^#\s*parameter\s+(.+?)\s+([A-Za-z_]\w*)$")


class NativeValidationError(RuntimeError):
    """Native compilation or execution could not be performed safely."""


@dataclass(frozen=True)
class NativeExecution:
    stdout: str
    stderr: str
    exit_code: int
    command: tuple[str, ...]


@dataclass(frozen=True)
class NativeCaseComparison:
    args: tuple[Any, ...]
    native: NativeExecution | None
    raw_vm: ExecutionResult | None
    optimized_vm: ExecutionResult | None
    raw_matches_native: bool
    optimized_matches_native: bool
    reason: str = ""


@dataclass(frozen=True)
class NativeDifferentialReport:
    cases: tuple[NativeCaseComparison, ...]
    compiler: str
    compile_command: tuple[str, ...]
    compile_stdout: str = ""
    compile_stderr: str = ""

    @property
    def passed(self) -> bool:
        return bool(self.cases) and all(
            case.native is not None
            and case.raw_vm is not None
            and case.optimized_vm is not None
            and case.raw_matches_native
            and case.optimized_matches_native
            for case in self.cases
        )

    @property
    def comparisons(self) -> int:
        return len(self.cases)


_INTEGER_TYPES = {
    "signed char", "unsigned char", "char", "short", "signed short",
    "unsigned short", "int", "signed", "signed int", "unsigned",
    "unsigned int", "long", "signed long", "unsigned long",
    "long long", "signed long long", "unsigned long long", "_Bool", "bool",
}
_FLOAT_TYPES = {"float", "double"}


def _main_signature(raw_tac: str, target_abi: str) -> tuple[str, list[CType]]:
    types = TypeEnvironment.from_lines(raw_tac.splitlines(), target_abi)
    return_type = types.return_types.get("main")
    if return_type is None or return_type.category != "integer" or return_type.bits != 32:
        raise NativeValidationError(
            "native validation supports main() with an int-compatible return type only"
        )

    parameters: list[CType] = []
    active_function: str | None = None
    for raw in raw_tac.splitlines():
        line = raw.strip()
        function = FUNCTION.match(line)
        if function:
            active_function = function.group(1)
            continue
        if line.startswith("end function"):
            active_function = None
            continue
        if active_function == "main":
            match = PARAMETER.match(line)
            if match:
                ctype = types.get("main", match.group(2))
                if ctype is None:
                    raise NativeValidationError(
                        f"missing scalar type for main parameter {match.group(2)!r}"
                    )
                if ctype.category == "unsupported" or ctype.name not in _INTEGER_TYPES | _FLOAT_TYPES:
                    raise NativeValidationError(
                        f"unsupported native main parameter type: {ctype.name}"
                    )
                parameters.append(ctype)
    return return_type.name, parameters


def _native_argument(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise NativeValidationError("NaN and infinity are not supported as native test arguments")
        return format(value, ".17g")
    if isinstance(value, str):
        # Strings are argv values, not source fragments. Limit them to a numeric
        # spelling because the generated wrapper parses scalar C parameters.
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value.strip()):
            raise NativeValidationError(
                f"native scalar argument {value!r} must be a decimal number"
            )
        return value.strip()
    raise NativeValidationError(
        f"unsupported native argument type: {type(value).__name__}"
    )


def _wrapper_source(return_type: str, parameters: list[CType]) -> str:
    if return_type not in _INTEGER_TYPES:
        raise NativeValidationError(f"unsupported native main return type: {return_type}")
    declarations = ", ".join(
        f"{ctype.name} arg{index}" for index, ctype in enumerate(parameters)
    ) or "void"
    args: list[str] = []
    parse_lines: list[str] = []
    for index, ctype in enumerate(parameters):
        if ctype.category == "float":
            parser = "strtof" if ctype.name == "float" else "strtod"
            storage = "float" if ctype.name == "float" else "double"
            parse_lines.extend([
                f"    errno = 0; char *end{index} = NULL;",
                f"    {storage} value{index} = {parser}(argv[{index + 1}], &end{index});",
                f"    if (errno == ERANGE || end{index} == argv[{index + 1}] || *end{index}) return 126;",
            ])
        elif ctype.name in {"unsigned char", "unsigned short", "unsigned", "unsigned int",
                             "unsigned long", "unsigned long long", "bool", "_Bool"}:
            parse_lines.extend([
                f"    errno = 0; char *end{index} = NULL;",
                f"    unsigned long long value{index} = strtoull(argv[{index + 1}], &end{index}, 10);",
                f"    if (errno == ERANGE || end{index} == argv[{index + 1}] || *end{index}) return 126;",
            ])
        else:
            parse_lines.extend([
                f"    errno = 0; char *end{index} = NULL;",
                f"    long long value{index} = strtoll(argv[{index + 1}], &end{index}, 10);",
                f"    if (errno == ERANGE || end{index} == argv[{index + 1}] || *end{index}) return 126;",
            ])
        args.append(f"({ctype.name})value{index}")

    call = f"compiler_native_entry({', '.join(args)})" if args else "compiler_native_entry()"
    return "\n".join([
        "#include <errno.h>",
        "#include <stdlib.h>",
        "#undef main",
        f"extern {return_type} compiler_native_entry({declarations});",
        "int main(int argc, char **argv) {",
        f"    if (argc != {len(parameters) + 1}) return 125;",
        *parse_lines,
        f"    return (int){call};",
        "}",
        "",
    ])


def _resolve_executable(command: str) -> str:
    resolved = shutil.which(command)
    if resolved:
        return resolved
    candidate = Path(command)
    if candidate.is_file():
        return str(candidate.resolve())
    if os.name == "nt" and not candidate.suffix:
        windows_candidate = Path(command + ".exe")
        resolved = shutil.which(str(windows_candidate))
        if resolved:
            return resolved
    raise NativeValidationError(
        f"native C compiler {command!r} was not found; install GCC or Clang and add it to PATH"
    )


def _compile_native(source: Path, raw_tac: str, compiler: str,
                    target_abi: str, compile_timeout: float) -> tuple[Path, tempfile.TemporaryDirectory[str], tuple[str, ...]]:
    return_type, parameters = _main_signature(raw_tac, target_abi)
    temp = tempfile.TemporaryDirectory(prefix="compiler-native-check-")
    root = Path(temp.name)
    wrapper = root / "native_wrapper.c"
    executable = root / ("native_program.exe" if os.name == "nt" else "native_program")
    wrapper.write_text(_wrapper_source(return_type, parameters), encoding="utf-8")
    compiler_path = _resolve_executable(compiler)
    macro = "compiler_native_entry"
    command = (
        compiler_path, "-std=c11", "-O0", f"-Dmain={macro}",
        str(source.resolve()), str(wrapper), "-o", str(executable),
    )
    try:
        result = subprocess.run(
            list(command), cwd=str(source.resolve().parent),
            text=True, capture_output=True, check=False, timeout=compile_timeout,
        )
    except subprocess.TimeoutExpired as exc:
        temp.cleanup()
        raise NativeValidationError(
            f"native compilation exceeded {compile_timeout:g} seconds"
        ) from exc
    if result.returncode != 0:
        temp.cleanup()
        details = result.stderr.strip() or result.stdout.strip() or "native compilation failed"
        raise NativeValidationError(details)
    return executable, temp, command


def _run_native(executable: Path, args: list[Any], cwd: Path,
                timeout: float) -> NativeExecution:
    command = (str(executable), *(_native_argument(value) for value in args))
    try:
        result = subprocess.run(
            list(command), cwd=str(cwd), text=True, encoding="utf-8",
            errors="replace", capture_output=True, check=False, timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise NativeValidationError(
            f"native program exceeded {timeout:g} seconds for arguments {args!r}"
        ) from exc
    return NativeExecution(
        stdout=result.stdout,
        stderr=result.stderr,
        exit_code=result.returncode & 0xFF,
        command=command,
    )


def compare_native(
    source: str | Path,
    raw_tac: str,
    optimized_tac: str,
    target_abi: str = "lp64",
    cases: list[list[Any]] | None = None,
    native_compiler: str = "cc",
    compile_timeout: float = 20.0,
    run_timeout: float = 5.0,
    step_limit: int = 100_000,
) -> NativeDifferentialReport:
    """Compare native C execution against raw and optimized TAC for each case."""
    source_path = Path(source).resolve()
    if not source_path.is_file():
        raise NativeValidationError(f"source file does not exist: {source_path}")
    selected_cases = cases if cases is not None else [[]]
    if not selected_cases or any(not isinstance(case, list) for case in selected_cases):
        raise NativeValidationError("native validation requires one or more argument arrays")

    executable, temp, compile_command = _compile_native(
        source_path, raw_tac, native_compiler, target_abi, compile_timeout
    )
    comparisons: list[NativeCaseComparison] = []
    try:
        for args in selected_cases:
            native = _run_native(executable, args, source_path.parent, run_timeout)
            raw_vm: ExecutionResult | None = None
            optimized_vm: ExecutionResult | None = None
            errors: list[str] = []
            try:
                raw_vm = execute_tac(raw_tac, args, target_abi, step_limit)
            except UnsupportedTAC as exc:
                errors.append(f"raw TAC VM unsupported: {exc}")
            try:
                optimized_vm = execute_tac(optimized_tac, args, target_abi, step_limit)
            except UnsupportedTAC as exc:
                errors.append(f"optimized TAC VM unsupported: {exc}")

            def matches(vm: ExecutionResult | None) -> bool:
                if vm is None:
                    return False
                vm_status = 0 if vm.return_value is None else int(vm.return_value) & 0xFF
                return vm.stdout == native.stdout and vm_status == native.exit_code and not native.stderr

            raw_match = matches(raw_vm)
            optimized_match = matches(optimized_vm)
            if errors:
                reason = "; ".join(errors)
            elif not raw_match or not optimized_match:
                reason = (
                    f"native stdout={native.stdout!r}, exit={native.exit_code}, stderr={native.stderr!r}; "
                    f"raw TAC match={raw_match}, optimized TAC match={optimized_match}"
                )
            else:
                reason = ""
            comparisons.append(NativeCaseComparison(
                tuple(args), native, raw_vm, optimized_vm,
                raw_match, optimized_match, reason,
            ))
    finally:
        temp.cleanup()

    return NativeDifferentialReport(
        tuple(comparisons), native_compiler, compile_command,
    )
