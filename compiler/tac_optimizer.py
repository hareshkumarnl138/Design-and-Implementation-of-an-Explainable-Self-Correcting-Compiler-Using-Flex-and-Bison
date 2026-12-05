"""CFG-based global TAC optimization with call-aware constant invalidation."""
from __future__ import annotations

import argparse
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .type_aware import (
    TypeEnvironment, TypedConstant, evaluate_expression, format_constant,
)

LABEL = re.compile(r"^(L[\w]*):$")
GOTO = re.compile(r"^goto\s+(L[\w]*)(?:\s+#.*)?$")
COND_BRANCH = re.compile(
    r"^(if|ifFalse)\s+(.+?)\s+goto\s+(L[\w]*)(?:\s+#.*)?$"
)
ASSIGN = re.compile(r"^([A-Za-z_]\w*)\s*=\s*(.+)$")
FLOAT_BODY = r"(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)"
INT_BODY = r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*)"
FLOAT_LITERAL = re.compile(rf"^[+-]?{FLOAT_BODY}[fFlL]?$")
NUMBER = re.compile(
    rf"^[+-]?(?:{FLOAT_BODY}[fFlL]?|{INT_BODY}(?:[uU](?:[lL]{{1,2}})?|[lL]{{1,2}}[uU]?)?)$"
)
OPERAND = rf"(?:[A-Za-z_]\w*|[+-]?(?:{FLOAT_BODY}[fFlL]?|{INT_BODY}(?:[uU](?:[lL]{{1,2}})?|[lL]{{1,2}}[uU]?)?))"
BINARY = re.compile(
    rf"^({OPERAND})\s*(==|!=|<=|>=|<<|>>|&&|\|\||[+*/%&|^<>-])\s*({OPERAND})$"
)
UNARY = re.compile(rf"^(!|~|\+|-)\s*({OPERAND})$")
IDENT = re.compile(r"\b[A-Za-z_]\w*\b")
TEMP = re.compile(r"^t\d+$")


@dataclass
class BasicBlock:
    name: str
    instructions: list[str] = field(default_factory=list)
    successors: list[str] = field(default_factory=list)
    function_name: str = ""


DECLARATION = re.compile(r"^#\s*declare\s+.+?\s+([A-Za-z_]\w*)\s*$")
ADDRESS_OF = re.compile(r"(?:^\s*|=\s*|[,(]\s*)&\s*([A-Za-z_]\w*)\b")


@dataclass
class CallEffects:
    """Names a call may modify in each function's TAC namespace."""
    global_variables: set[str] = field(default_factory=set)
    locals_by_function: dict[str, set[str]] = field(default_factory=dict)
    escaped_by_function: dict[str, set[str]] = field(default_factory=dict)

    def invalidated_for(self, function_name: str) -> set[str]:
        return (
            self.global_variables
            | self.escaped_by_function.get(function_name, set())
        )


def _collect_call_effects(lines: list[str]) -> CallEffects:
    """Find global objects and function-local objects whose addresses escape."""
    effects = CallEffects()
    active_function: str | None = None

    for raw in lines:
        line = raw.strip()
        if line.startswith("function "):
            active_function = line[len("function "):].rstrip(":").strip()
            effects.locals_by_function.setdefault(active_function, set())
            effects.escaped_by_function.setdefault(active_function, set())
            continue
        if line.startswith("end function"):
            active_function = None
            continue

        declaration = DECLARATION.match(line)
        if declaration:
            name = declaration.group(1)
            if active_function is None:
                effects.global_variables.add(name)
            else:
                effects.locals_by_function[active_function].add(name)

        if active_function is not None:
            address = ADDRESS_OF.search(line)
            if address:
                effects.escaped_by_function[active_function].add(address.group(1))

    return effects


def _invalidate_call_constants(constants: dict[str, str],
                               modified_names: set[str]) -> None:
    """Invalidate only values that an unknown call could modify."""
    for name in modified_names:
        constants.pop(name, None)


def _is_terminator(line: str) -> bool:
    return bool(
        GOTO.match(line)
        or COND_BRANCH.match(line)
        or line.startswith("return")
        or line.startswith("end function")
    )


def _build_segment(lines: list[str], function_name: str,
                   next_block_number: int) -> tuple[list[BasicBlock], int]:
    leaders = {0} if lines else set()
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if LABEL.match(line) and index:
            leaders.add(index)
        if line.startswith("function ") and index:
            leaders.add(index)
        if _is_terminator(line) and index + 1 < len(lines):
            leaders.add(index + 1)

    starts = sorted(leaders)
    blocks: list[BasicBlock] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        chunk = [item.strip() for item in lines[start:end] if item.strip()]
        if not chunk:
            continue
        label = LABEL.match(chunk[0])
        if label:
            name = label.group(1)
        else:
            name = f"B{next_block_number}"
            next_block_number += 1
        blocks.append(BasicBlock(name, chunk, [], function_name))

    label_to_block = {
        block.name: block.name
        for block in blocks
        if block.instructions and LABEL.match(block.instructions[0])
    }
    for index, block in enumerate(blocks):
        last = block.instructions[-1]
        branch = GOTO.match(last)
        conditional = COND_BRANCH.match(last)
        if branch:
            target = label_to_block.get(branch.group(1))
            if target:
                block.successors.append(target)
        elif conditional:
            target = label_to_block.get(conditional.group(3))
            if target:
                block.successors.append(target)
            if index + 1 < len(blocks):
                block.successors.append(blocks[index + 1].name)
        elif not last.startswith(("return", "end function")) and index + 1 < len(blocks):
            block.successors.append(blocks[index + 1].name)
    return blocks, next_block_number


def build_basic_blocks(lines: list[str]) -> list[BasicBlock]:
    """Split TAC into per-function basic blocks and build CFG successors."""
    blocks: list[BasicBlock] = []
    segment: list[str] = []
    active_function = ""
    next_block_number = 1
    saw_function = False

    def flush() -> None:
        nonlocal segment, next_block_number, blocks, active_function
        if segment:
            built, next_block_number = _build_segment(
                segment, active_function, next_block_number
            )
            blocks.extend(built)
            segment = []

    for raw in lines:
        line = raw.strip()
        if line.startswith("function "):
            if segment:
                flush()
            saw_function = True
            active_function = line[len("function "):].rstrip(":").strip()
        segment.append(raw)
        if line.startswith("end function"):
            flush()
            active_function = ""

    flush()
    if not saw_function and not blocks and lines:
        blocks, _ = _build_segment(lines, "", next_block_number)
    return blocks


def _value(token: str, constants: dict[str, TypedConstant]) -> str:
    constant = constants.get(token)
    if constant is None:
        return token
    rendered = format_constant(constant)
    return rendered if rendered is not None else token


def _parse_number(token: str) -> int | float | None:
    """Parse the supported C integer and decimal floating literal forms."""
    text = token.strip()
    if not NUMBER.fullmatch(text):
        return None

    unsigned = text.lstrip("+-")
    sign = -1 if text.startswith("-") else 1
    if FLOAT_LITERAL.fullmatch(text):
        core = unsigned[:-1] if unsigned[-1:] in "fFlL" else unsigned
        try:
            return sign * float(core)
        except ValueError:
            return None

    suffix_match = re.search(r"(?:[uU](?:[lL]{1,2})?|[lL]{1,2}[uU]?)$", unsigned)
    digits = unsigned[:suffix_match.start()] if suffix_match else unsigned
    try:
        if digits.lower().startswith("0x"):
            value = int(digits[2:], 16)
        elif digits.lower().startswith("0b"):
            value = int(digits[2:], 2)
        elif len(digits) > 1 and digits.startswith("0"):
            value = int(digits, 8)
        else:
            value = int(digits, 10)
        return sign * value
    except ValueError:
        return None


def _format_number(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    if not (float("-inf") < value < float("inf")):
        raise ValueError("non-finite constant")
    rendered = format(value, ".12g")
    if "." not in rendered and "e" not in rendered.lower():
        rendered += ".0"
    return rendered


def _fold(left: str, op: str, right: str) -> str | None:
    a = _parse_number(left)
    b = _parse_number(right)
    if a is None or b is None:
        return None
    try:
        if op == "+":
            value = a + b
        elif op == "-":
            value = a - b
        elif op == "*":
            value = a * b
        elif op == "/":
            if b == 0:
                return None
            if isinstance(a, int) and isinstance(b, int):
                quotient = abs(a) // abs(b)
                value = -quotient if (a < 0) != (b < 0) else quotient
            else:
                value = a / b
        elif op == "%":
            if b == 0:
                return None
            if isinstance(a, int) and isinstance(b, int):
                quotient = abs(a) // abs(b)
                quotient = -quotient if (a < 0) != (b < 0) else quotient
                value = a - quotient * b
            else:
                import math
                value = math.fmod(a, b)
        elif op in {"&", "|", "^", "<<", ">>"}:
            if not isinstance(a, int) or not isinstance(b, int):
                return None
            if op in {"<<", ">>"} and not 0 <= b < 64:
                return None
            if op == "&":
                value = a & b
            elif op == "|":
                value = a | b
            elif op == "^":
                value = a ^ b
            elif op == "<<":
                value = a << b
            else:
                value = a >> b
        elif op == "&&":
            return "1" if a != 0 and b != 0 else "0"
        elif op == "||":
            return "1" if a != 0 or b != 0 else "0"
        elif op == "==":
            return "1" if a == b else "0"
        elif op == "!=":
            return "1" if a != b else "0"
        elif op == "<":
            return "1" if a < b else "0"
        elif op == ">":
            return "1" if a > b else "0"
        elif op == "<=":
            return "1" if a <= b else "0"
        elif op == ">=":
            return "1" if a >= b else "0"
        else:
            return None
    except (ArithmeticError, ValueError, OverflowError):
        return None
    if isinstance(value, float) and not (float("-inf") < value < float("inf")):
        return None
    return _format_number(value)


def _fold_unary(expression: str) -> str | None:
    match = UNARY.fullmatch(expression.strip())
    if not match:
        return None
    operator, operand = match.groups()
    value = _parse_number(operand)
    if value is None:
        return None
    try:
        if operator == "!":
            return "1" if value == 0 else "0"
        if operator == "~" and isinstance(value, int):
            return _format_number(~value)
        if operator == "+":
            return _format_number(value)
        if operator == "-":
            return _format_number(-value)
    except (ArithmeticError, ValueError, OverflowError):
        return None
    return None


def _replace_constants(text: str, constants: dict[str, str]) -> str:
    # Keep the operand of address-of intact: replacing "&local" with "&5"
    # would change the program and hide an escaped local from call analysis.
    address_names: list[str] = []

    def mask_address(match: re.Match[str]) -> str:
        address_names.append(match.group(1))
        return match.group(0).replace(match.group(1), f"__ADDR_KEEP_{len(address_names) - 1}__")

    protected = ADDRESS_OF.sub(mask_address, text)

    # Do not substitute identifiers inside TAC string/character literals.
    literal = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
    pieces = literal.split(protected)
    literals = literal.findall(protected)
    rendered: list[str] = []
    for index, piece in enumerate(pieces):
        rendered.append(IDENT.sub(lambda match: _value(match.group(0), constants), piece))
        if index < len(literals):
            rendered.append(literals[index])
    result = "".join(rendered)
    for index, name in enumerate(address_names):
        result = result.replace(f"__ADDR_KEEP_{index}__", name)
    return result


def _constant_truth(text: str) -> bool | None:
    value = _parse_number(text.strip())
    return None if value is None else value != 0



def _transfer(block: BasicBlock, incoming: dict[str, TypedConstant],
              call_effects: CallEffects,
              type_env: TypeEnvironment) -> dict[str, TypedConstant]:
    constants = dict(incoming)
    for raw in block.instructions:
        line = raw.strip()
        if not line or LABEL.match(line) or line.startswith("#"):
            continue
        assignment = ASSIGN.match(line)
        if assignment:
            target, rhs = assignment.groups()
            if rhs.lstrip().startswith("call "):
                _invalidate_call_constants(
                    constants, call_effects.invalidated_for(block.function_name)
                )
                constants.pop(target, None)
            else:
                evaluated = evaluate_expression(
                    rhs, constants, type_env, block.function_name, target_name=target
                )
                if evaluated is not None:
                    constants[target] = evaluated
                else:
                    constants.pop(target, None)
            continue
        if line.startswith("call "):
            _invalidate_call_constants(
                constants, call_effects.invalidated_for(block.function_name)
            )
    return constants


def _block_maps(blocks: list[BasicBlock]):
    by_name = {block.name: block for block in blocks}
    predecessors: dict[str, list[str]] = {block.name: [] for block in blocks}
    for block in blocks:
        for successor in block.successors:
            if successor in predecessors:
                predecessors[successor].append(block.name)
    entries: dict[str, str] = {}
    for block in blocks:
        entries.setdefault(block.function_name, block.name)
    return by_name, predecessors, set(entries.values())


def _reachable(blocks: list[BasicBlock]) -> set[str]:
    by_name, _, entries = _block_maps(blocks)
    visited: set[str] = set()
    queue = deque(entries)
    while queue:
        name = queue.popleft()
        if name in visited or name not in by_name:
            continue
        visited.add(name)
        queue.extend(by_name[name].successors)
    return visited


def _meet_constants(states: list[dict[str, str]]) -> dict[str, str]:
    if not states:
        return {}
    common = dict(states[0])
    for name, value in list(common.items()):
        if any(state.get(name) != value for state in states[1:]):
            common.pop(name, None)
    return common


def _global_constant_propagation(blocks: list[BasicBlock],
                                 call_effects: CallEffects,
                                 type_env: TypeEnvironment) -> None:
    """Solve forward available-constant facts over the whole CFG to a fixed point."""
    by_name, predecessors, entries = _block_maps(blocks)
    reachable = _reachable(blocks)
    in_states: dict[str, dict[str, str] | None] = {
        block.name: ({} if block.name in entries else None) for block in blocks
    }
    out_states: dict[str, dict[str, str] | None] = {
        block.name: None for block in blocks
    }

    changed = True
    while changed:
        changed = False
        for block in blocks:
            name = block.name
            if name not in reachable:
                continue
            if name in entries:
                incoming: dict[str, str] = {}
            else:
                available = [
                    out_states[pred]
                    for pred in predecessors[name]
                    if pred in reachable and out_states[pred] is not None
                ]
                if not available:
                    continue
                incoming = _meet_constants(available)  # type: ignore[arg-type]
            if in_states[name] != incoming:
                in_states[name] = incoming
                changed = True
            outgoing = _transfer(block, incoming, call_effects, type_env)
            if out_states[name] != outgoing:
                out_states[name] = outgoing
                changed = True

    for block in blocks:
        incoming = in_states[block.name]
        if block.name not in reachable or incoming is None:
            continue
        constants = dict(incoming)
        rewritten: list[str] = []
        for raw in block.instructions:
            line = raw.strip()
            if not line or LABEL.match(line) or line.startswith(("#", "function ", "end function")):
                rewritten.append(raw)
                continue
            assignment = ASSIGN.match(line)
            if assignment:
                target, rhs = assignment.groups()
                evaluated = None
                if not rhs.lstrip().startswith("call "):
                    evaluated = evaluate_expression(
                        rhs, constants, type_env, block.function_name, target_name=target
                    )
                constant_text = format_constant(evaluated) if evaluated is not None else None
                rendered_rhs = (
                    constant_text if constant_text is not None
                    else _replace_constants(rhs, constants)
                )
                rewritten.append(f"{target} = {rendered_rhs}")
                if rhs.lstrip().startswith("call "):
                    _invalidate_call_constants(
                        constants, call_effects.invalidated_for(block.function_name)
                    )
                    constants.pop(target, None)
                elif evaluated is not None:
                    constants[target] = evaluated
                else:
                    constants.pop(target, None)
            else:
                rewritten_line = _replace_constants(line, constants)
                if line.startswith("return "):
                    return_expression = line[len("return "):].strip()
                    return_type = type_env.return_types.get(block.function_name)
                    evaluated_return = evaluate_expression(
                        return_expression, constants, type_env, block.function_name,
                        target_ctype=return_type,
                    )
                    if evaluated_return is not None:
                        return_text = format_constant(evaluated_return)
                        if return_text is not None:
                            rewritten_line = f"return {return_text}"
                rewritten.append(rewritten_line)
                if line.startswith("call "):
                    _invalidate_call_constants(
                        constants, call_effects.invalidated_for(block.function_name)
                    )
        block.instructions = rewritten


def _simplify_constant_branches(blocks: list[BasicBlock]) -> bool:
    changed = False
    for block in blocks:
        if not block.instructions:
            continue
        match = COND_BRANCH.match(block.instructions[-1].strip())
        if not match:
            continue
        kind, condition, target = match.groups()
        truth = _constant_truth(condition.strip())
        if truth is None:
            continue
        take_branch = truth if kind == "if" else not truth
        if take_branch:
            block.instructions[-1] = f"goto {target}"
        else:
            block.instructions.pop()
        changed = True
    return changed


def _remove_unreachable(blocks: list[BasicBlock]) -> list[BasicBlock]:
    reachable = _reachable(blocks)
    return [block for block in blocks if block.name in reachable]


def _temp_uses(line: str) -> set[str]:
    return {name for name in IDENT.findall(line) if TEMP.fullmatch(name)}


def _instruction_def_use(line: str) -> tuple[set[str], set[str]]:
    match = ASSIGN.match(line.strip())
    if match:
        target, rhs = match.groups()
        defs = {target} if TEMP.fullmatch(target) else set()
        return defs, _temp_uses(rhs)
    return set(), _temp_uses(line)


def _global_dead_temporary_elimination(blocks: list[BasicBlock]) -> None:
    """Backward liveness over CFG; preserve call results with side effects."""
    by_name = {block.name: block for block in blocks}
    live_in = {block.name: set() for block in blocks}
    live_out = {block.name: set() for block in blocks}
    uses: dict[str, set[str]] = {}
    definitions: dict[str, set[str]] = {}

    for block in blocks:
        block_use: set[str] = set()
        block_def: set[str] = set()
        for line in block.instructions:
            defs, refs = _instruction_def_use(line)
            block_use.update(refs - block_def)
            block_def.update(defs)
        uses[block.name] = block_use
        definitions[block.name] = block_def

    changed = True
    while changed:
        changed = False
        for block in reversed(blocks):
            outgoing: set[str] = set()
            for successor in block.successors:
                if successor in live_in:
                    outgoing.update(live_in[successor])
            incoming = uses[block.name] | (outgoing - definitions[block.name])
            if outgoing != live_out[block.name] or incoming != live_in[block.name]:
                live_out[block.name] = outgoing
                live_in[block.name] = incoming
                changed = True

    for block in blocks:
        live = set(live_out[block.name])
        kept_reversed: list[str] = []
        for line in reversed(block.instructions):
            match = ASSIGN.match(line.strip())
            if match and TEMP.fullmatch(match.group(1)):
                target, rhs = match.groups()
                has_call = "call " in rhs
                has_index = "[" in rhs
                if target not in live and not has_call and not has_index:
                    continue
                live.discard(target)
                live.update(_temp_uses(rhs))
                kept_reversed.append(line)
            else:
                _, refs = _instruction_def_use(line)
                live.update(refs)
                kept_reversed.append(line)
        block.instructions = list(reversed(kept_reversed))


def optimize_block(block: BasicBlock) -> BasicBlock:
    """Retained single-block optimizer for callers needing local-only behavior."""
    constants: dict[str, str] = {}
    optimized: list[str] = []
    for line in block.instructions:
        match = ASSIGN.match(line)
        if not match:
            optimized.append(line)
            continue
        target, rhs = match.groups()
        rhs = _replace_constants(rhs, constants)
        unary = _fold_unary(rhs)
        if unary is not None:
            rhs = unary
        binary = BINARY.fullmatch(rhs)
        if binary:
            left, operator, right = binary.groups()
            folded = _fold(left, operator, right)
            rhs = folded if folded is not None else rhs
        optimized.append(f"{target} = {rhs}")
        if _parse_number(rhs) is not None:
            constants[target] = _format_number(_parse_number(rhs))
        else:
            constants.pop(target, None)
    block.instructions = optimized
    return block


def optimize_tac(text: str, target_abi: str = "lp64") -> tuple[str, list[BasicBlock]]:
    """Run typed global propagation, safe folding, branch pruning and DCE."""
    if target_abi not in {"lp64", "llp64"}:
        raise ValueError(f"unsupported target ABI: {target_abi}")
    lines = text.splitlines()
    blocks = build_basic_blocks(lines)
    call_effects = _collect_call_effects(lines)
    type_env = TypeEnvironment.from_lines(lines, target_abi)

    # Branch pruning can expose new unreachable blocks and new join facts.
    for _ in range(max(2, len(blocks) + 1)):
        before = [line for block in blocks for line in block.instructions]
        _global_constant_propagation(blocks, call_effects, type_env)
        _simplify_constant_branches(blocks)
        blocks = _remove_unreachable(blocks)
        after = [line for block in blocks for line in block.instructions]
        if after == before:
            break
        blocks = build_basic_blocks(after)

    _global_dead_temporary_elimination(blocks)
    rendered = [line for block in blocks for line in block.instructions]
    return "\n".join(rendered) + ("\n" if rendered else ""), blocks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="TAC text file, or - for stdin")
    parser.add_argument("-o", "--output", help="write optimized TAC to this file")
    parser.add_argument("--blocks", action="store_true", help="print basic-block and CFG summary")
    parser.add_argument(
        "--target-abi", choices=("lp64", "llp64"), default="lp64",
        help="C data model: lp64 (Unix-like 64-bit) or llp64 (Windows 64-bit)",
    )
    args = parser.parse_args()
    import sys

    source = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    optimized, blocks = optimize_tac(source, target_abi=args.target_abi)
    if args.output:
        Path(args.output).write_text(optimized, encoding="utf-8")
    else:
        sys.stdout.write(optimized)
    if args.blocks:
        print("\n# Basic blocks and successors", file=sys.stderr)
        for block in blocks:
            print(f"{block.name}: {', '.join(block.successors) or '(exit)'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
