"""Small deterministic interpreter for the compiler's executable TAC subset.

It is used only as a differential oracle between raw and optimized TAC. Unsupported
instructions fail closed: they never produce a passing validation result.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass, field
from typing import Any

from .type_aware import (
    CType, TypeEnvironment, TypedConstant, _convert, _integer_type,
    evaluate_expression, parse_literal,
)


FUNCTION = re.compile(r"^function\s+([A-Za-z_]\w*):$")
END_FUNCTION = re.compile(r"^end function(?:\s+[A-Za-z_]\w*)?$")
LABEL = re.compile(r"^(L[\w]*):$")
GOTO = re.compile(r"^goto\s+(L[\w]*)(?:\s+#.*)?$")
BRANCH = re.compile(r"^(if|ifFalse)\s+(.+?)\s+goto\s+(L[\w]*)(?:\s+#.*)?$")
ASSIGN = re.compile(r"^([A-Za-z_]\w*)\s*=\s*(.+)$")
CALL = re.compile(r"^(?:(?P<target>[A-Za-z_]\w*)\s*=\s*)?call\s+(?P<name>[A-Za-z_]\w*),\s*(?P<count>\d+)\s*$")
PARAM = re.compile(r"^param\s+(.+)$")
DECL = re.compile(r"^#\s*declare\s+(.+?)\s+([A-Za-z_]\w*)$")
PARAMETER = re.compile(r"^#\s*parameter\s+(.+?)\s+([A-Za-z_]\w*)$")
FORMAT = re.compile(r"%(?P<flags>[-+ #0]*)(?P<width>\d+)?(?:\.(?P<precision>\d+))?(?:hh|h|ll|l|z|t|j)?(?P<kind>[diuoxXfFeEgGcs%])")


class UnsupportedTAC(RuntimeError):
    """The TAC uses an instruction or value outside the validation VM subset."""


@dataclass
class Function:
    name: str
    parameters: list[tuple[str, CType]] = field(default_factory=list)
    instructions: list[str] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ExecutionResult:
    stdout: str
    return_value: int | float | str | None
    trace: tuple[str, ...]


@dataclass(frozen=True)
class CaseComparison:
    args: tuple[Any, ...]
    equal: bool
    raw: ExecutionResult | None
    optimized: ExecutionResult | None
    reason: str = ""


@dataclass(frozen=True)
class DifferentialReport:
    cases: tuple[CaseComparison, ...]

    @property
    def passed(self) -> bool:
        return bool(self.cases) and all(case.equal for case in self.cases)

    @property
    def comparisons(self) -> int:
        return len(self.cases)


def _value_of(value: TypedConstant | str | None) -> int | float | str | None:
    if isinstance(value, TypedConstant):
        return value.value
    return value


def _arg_constant(value: Any, abi: str) -> TypedConstant | str:
    if isinstance(value, bool):
        literal = parse_literal("1" if value else "0", abi)
        assert literal is not None
        return literal
    if isinstance(value, int):
        literal = parse_literal(str(value), abi)
        if literal is None:
            raise UnsupportedTAC(f"validation argument {value!r} is outside supported C integer range")
        return literal
    if isinstance(value, float):
        literal = parse_literal(repr(value), abi)
        if literal is None:
            raise UnsupportedTAC(f"validation argument {value!r} is not a supported C float")
        return literal
    if isinstance(value, str):
        return value
    raise UnsupportedTAC(f"unsupported validation argument type: {type(value).__name__}")


def _read_quoted(text: str) -> str | None:
    value = text.strip()
    if len(value) < 2 or value[0] not in {"'", '"'}:
        return None
    try:
        decoded = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return None
    return decoded if isinstance(decoded, str) else None


def _truth(value: TypedConstant | str | None) -> bool:
    if isinstance(value, TypedConstant):
        return value.value != 0
    if isinstance(value, str):
        return len(value) != 0
    return False


def _zero(ctype: CType) -> TypedConstant:
    return TypedConstant(0.0 if ctype.category == "float" else 0, ctype)


def _format_printf(format_string: str, arguments: list[TypedConstant | str]) -> str:
    output: list[str] = []
    cursor = 0
    arg_index = 0
    for match in FORMAT.finditer(format_string):
        output.append(format_string[cursor:match.start()])
        cursor = match.end()
        kind = match.group("kind")
        if kind == "%":
            output.append("%")
            continue
        if arg_index >= len(arguments):
            raise UnsupportedTAC("printf has fewer arguments than its format string requires")
        argument = arguments[arg_index]
        arg_index += 1
        raw = _value_of(argument)
        flags = match.group("flags") or ""
        width = match.group("width") or ""
        precision = match.group("precision")
        precision_part = f".{precision}" if precision is not None else ""
        specifier = f"%{flags}{width}{precision_part}{kind}"
        try:
            if kind in "di":
                rendered_value = int(raw)  # type: ignore[arg-type]
            elif kind in "uoxX":
                rendered_value = int(raw)  # type: ignore[arg-type]
                if isinstance(argument, TypedConstant) and argument.ctype.category == "integer":
                    rendered_value %= 1 << argument.ctype.bits
                rendered_value %= 1 << 32
            elif kind == "c":
                rendered_value = raw if isinstance(raw, str) else chr(int(raw))  # type: ignore[arg-type]
            elif kind == "s":
                rendered_value = str(raw)
            else:
                rendered_value = float(raw)  # type: ignore[arg-type]
            output.append(specifier % rendered_value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise UnsupportedTAC(f"unsupported printf conversion %{kind}: {exc}") from exc
    output.append(format_string[cursor:])
    if arg_index != len(arguments):
        # Extra variadic arguments are legal in C and do not affect the output.
        pass
    return "".join(output)


class TACMachine:
    def __init__(self, tac: str, target_abi: str = "lp64", step_limit: int = 100_000):
        if target_abi not in {"lp64", "llp64"}:
            raise ValueError(f"unsupported target ABI: {target_abi}")
        self.lines = [line.strip() for line in tac.splitlines() if line.strip()]
        self.types = TypeEnvironment.from_lines(self.lines, target_abi)
        self.functions: dict[str, Function] = {}
        self.globals: dict[str, TypedConstant | str] = {}
        self.output: list[str] = []
        self.trace: list[str] = []
        self.steps_left = step_limit
        self._parse_program()

    def _parse_program(self) -> None:
        current: Function | None = None
        for line in self.lines:
            function_match = FUNCTION.match(line)
            if function_match:
                name = function_match.group(1)
                current = Function(name)
                self.functions[name] = current
                continue
            if END_FUNCTION.match(line):
                current = None
                continue
            if current is not None:
                parameter = PARAMETER.match(line)
                if parameter:
                    type_name, name = parameter.groups()
                    ctype = self.types.get(current.name, name)
                    if ctype is None:
                        raise UnsupportedTAC(f"missing parameter type for {current.name}.{name}")
                    current.parameters.append((name, ctype))
                elif not line.startswith("#"):
                    label = LABEL.match(line)
                    if label:
                        current.labels[label.group(1)] = len(current.instructions)
                    current.instructions.append(line)
            elif line.startswith("#"):
                declaration = DECL.match(line)
                if declaration:
                    _type_name, name = declaration.groups()
                    ctype = self.types.globals.get(name)
                    if ctype:
                        self.globals[name] = _zero(ctype)
        if not self.functions:
            raise UnsupportedTAC("TAC contains no function definitions")

    def _resolve(self, expression: str, values: dict[str, TypedConstant | str],
                 function_name: str) -> TypedConstant | str:
        text = expression.strip()
        quoted = _read_quoted(text)
        if quoted is not None:
            return quoted
        result = evaluate_expression(
            text, {name: value for name, value in values.items()
                   if isinstance(value, TypedConstant)},
            self.types, function_name,
        )
        if result is not None:
            return result
        if text in values and isinstance(values[text], str):
            return values[text]
        raise UnsupportedTAC(
            f"cannot evaluate TAC expression {text!r} in function {function_name}"
        )

    def _store(self, name: str, value: TypedConstant | str,
               values: dict[str, TypedConstant | str], function_name: str) -> None:
        target_type = self.types.get(function_name, name)
        if target_type and isinstance(value, TypedConstant):
            converted = _convert(value, target_type, self.types.abi)
            if converted is None:
                raise UnsupportedTAC(f"cannot convert assignment to {target_type.name}: {name}")
            value = converted
        if name in self.types.locals.get(function_name, {}):
            values[name] = value
        elif name in self.globals:
            self.globals[name] = value
        else:
            values[name] = value

    def _call(self, name: str, args: list[TypedConstant | str], depth: int) -> TypedConstant | str | None:
        if name == "printf":
            if not args or not isinstance(args[0], str):
                raise UnsupportedTAC("printf requires a string-literal format argument")
            rendered = _format_printf(args[0], args[1:])
            self.output.append(rendered)
            return parse_literal(str(len(rendered)), self.types.abi)
        if name == "puts":
            if not args:
                raise UnsupportedTAC("puts requires one string argument")
            rendered = str(_value_of(args[0]))
            self.output.append(rendered + "\n")
            return parse_literal("0", self.types.abi)
        if name == "putchar":
            if not args:
                raise UnsupportedTAC("putchar requires one argument")
            value = _value_of(args[0])
            self.output.append(value if isinstance(value, str) else chr(int(value)))
            return parse_literal(str(ord(self.output[-1][-1])), self.types.abi)
        if name not in self.functions:
            raise UnsupportedTAC(f"call to unsupported external function {name!r}")
        return self._execute_function(name, args, depth + 1)

    def _execute_function(self, name: str, args: list[TypedConstant | str],
                          depth: int) -> TypedConstant | str | None:
        if depth > 128:
            raise UnsupportedTAC("maximum TAC call depth exceeded")
        function = self.functions.get(name)
        if function is None:
            raise UnsupportedTAC(f"function {name!r} is not defined")
        if len(args) != len(function.parameters):
            raise UnsupportedTAC(
                f"function {name} expects {len(function.parameters)} arguments, got {len(args)}"
            )

        values: dict[str, TypedConstant | str] = {}
        for (parameter_name, parameter_type), argument in zip(function.parameters, args):
            if isinstance(argument, TypedConstant):
                converted = _convert(argument, parameter_type, self.types.abi)
                if converted is None:
                    raise UnsupportedTAC(f"cannot convert argument for {parameter_name}")
                values[parameter_name] = converted
            else:
                values[parameter_name] = argument

        pending_args: list[TypedConstant | str] = []
        pc = 0
        instructions = function.instructions
        while pc < len(instructions):
            self.steps_left -= 1
            if self.steps_left < 0:
                raise UnsupportedTAC("TAC execution step limit exceeded")
            line = instructions[pc]
            if LABEL.match(line):
                pc += 1
                continue
            self.trace.append(f"{name}:{pc}: {line}")
            if len(self.trace) > 40:
                self.trace.pop(0)

            if line.startswith("param "):
                pending_args.append(self._resolve(line[len("param "):], {**self.globals, **values}, name))
            else:
                branch = BRANCH.match(line)
                jump = GOTO.match(line)
                call = CALL.match(line)
                assignment = ASSIGN.match(line)
                if branch:
                    kind, condition, target = branch.groups()
                    result = self._resolve(condition, {**self.globals, **values}, name)
                    taken = _truth(result)
                    if kind == "ifFalse":
                        taken = not taken
                    if taken:
                        if target not in function.labels:
                            raise UnsupportedTAC(f"unknown branch label {target!r} in {name}")
                        pc = function.labels[target]
                        continue
                elif jump:
                    target = jump.group(1)
                    if target not in function.labels:
                        raise UnsupportedTAC(f"unknown jump label {target!r} in {name}")
                    pc = function.labels[target]
                    continue
                elif call:
                    target, callee, count_text = call.groups()
                    count = int(count_text)
                    if len(pending_args) < count:
                        raise UnsupportedTAC(f"call {callee} expects {count} pending TAC parameters")
                    call_args = pending_args[-count:] if count else []
                    if count:
                        del pending_args[-count:]
                    result = self._call(callee, call_args, depth)
                    if target and result is not None:
                        self._store(target, result, values, name)
                elif assignment:
                    target, expression = assignment.groups()
                    if "[" in target or "[" in expression:
                        raise UnsupportedTAC("array load/store is not yet supported by the differential VM")
                    if expression.startswith("call "):
                        call_match = re.match(r"^call\s+([A-Za-z_]\w*),\s*(\d+)$", expression)
                        if not call_match:
                            raise UnsupportedTAC(f"malformed call assignment: {line}")
                        callee, count_text = call_match.groups()
                        count = int(count_text)
                        if len(pending_args) < count:
                            raise UnsupportedTAC(f"call {callee} expects {count} pending TAC parameters")
                        call_args = pending_args[-count:] if count else []
                        if count:
                            del pending_args[-count:]
                        result = self._call(callee, call_args, depth)
                        if result is not None:
                            self._store(target, result, values, name)
                    else:
                        result = self._resolve(expression, {**self.globals, **values}, name)
                        self._store(target, result, values, name)
                elif line.startswith("return"):
                    expression = line[len("return"):].strip()
                    if not expression:
                        return None
                    result = self._resolve(expression, {**self.globals, **values}, name)
                    return_type = self.types.return_types.get(name)
                    if return_type and isinstance(result, TypedConstant):
                        converted = _convert(result, return_type, self.types.abi)
                        if converted is None:
                            raise UnsupportedTAC(f"cannot convert return value in {name}")
                        result = converted
                    return result
                elif line.startswith("#"):
                    pass
                else:
                    raise UnsupportedTAC(f"unsupported TAC instruction: {line}")
            pc += 1
        return None

    def run(self, args: list[Any] | None = None) -> ExecutionResult:
        converted = [_arg_constant(value, self.types.abi) for value in (args or [])]
        returned = self._execute_function("main", converted, 0)
        return ExecutionResult(
            stdout="".join(self.output),
            return_value=_value_of(returned),
            trace=tuple(self.trace),
        )


def execute_tac(tac: str, args: list[Any] | None = None,
                target_abi: str = "lp64", step_limit: int = 100_000) -> ExecutionResult:
    return TACMachine(tac, target_abi=target_abi, step_limit=step_limit).run(args)


def compare_tac(raw_tac: str, optimized_tac: str, target_abi: str = "lp64",
                cases: list[list[Any]] | None = None,
                step_limit: int = 100_000) -> DifferentialReport:
    """Compare stdout and main's return value for every input case."""
    selected_cases = cases if cases is not None else [[]]
    comparisons: list[CaseComparison] = []
    for args in selected_cases:
        try:
            raw = execute_tac(raw_tac, args, target_abi, step_limit)
            optimized = execute_tac(optimized_tac, args, target_abi, step_limit)
        except UnsupportedTAC as exc:
            comparisons.append(CaseComparison(tuple(args), False, None, None, str(exc)))
            continue
        equal = raw.stdout == optimized.stdout and raw.return_value == optimized.return_value
        reason = "" if equal else (
            f"observable behavior differs: raw stdout={raw.stdout!r}, "
            f"optimized stdout={optimized.stdout!r}, raw return={raw.return_value!r}, "
            f"optimized return={optimized.return_value!r}"
        )
        comparisons.append(CaseComparison(tuple(args), equal, raw, optimized, reason))
    return DifferentialReport(tuple(comparisons))
