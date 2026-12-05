"""Grammar-based, deterministic fuzz inputs and AST-feedback corpus helpers."""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class FuzzInput:
    name: str
    source: str
    seed: int
    index: int


_TYPES = ("int",)
_BINARY = ("+", "-", "*", "<", ">", "==", "!=", "&&", "||")


def _expression(rng: random.Random, names: list[str], depth: int) -> str:
    if depth <= 0 or rng.random() < 0.38:
        return rng.choice(names + [str(rng.randint(0, 9))])
    if rng.random() < 0.16:
        return f"({rng.choice(('-', '!', '~'))}{_expression(rng, names, depth - 1)})"
    left = _expression(rng, names, depth - 1)
    right = _expression(rng, names, depth - 1)
    return f"({left} {rng.choice(_BINARY)} {right})"


def _statement(rng: random.Random, names: list[str], depth: int) -> str:
    target = rng.choice(names)
    if depth <= 0:
        return f"{target} = {_expression(rng, names, 1)};"
    choice = rng.randrange(5)
    if choice == 0:
        return f"{target} = {_expression(rng, names, 2)};"
    if choice == 1:
        return (
            f"if ({_expression(rng, names, 1)}) {{ {target} = "
            f"{_expression(rng, names, 1)}; }} else {{ {target} = "
            f"{_expression(rng, names, 1)}; }}"
        )
    if choice == 2:
        return (
            f"while ({target} < {rng.randint(1, 4)}) {{ "
            f"{target} = {target} + 1; }}"
        )
    if choice == 3:
        return (
            f"do {{ {target} = {target} + 1; }} while "
            f"({target} < {rng.randint(1, 4)});"
        )
    return (
        f"for ({target} = 0; {target} < {rng.randint(1, 4)}; {target}++) "
        f"{{ {target} = {target} + 1; }}"
    )


def generate_grammar_programs(seed: int, count: int) -> list[FuzzInput]:
    """Generate bounded, syntactically valid programs in the repository C subset."""
    if count < 1 or count > 500:
        raise ValueError("fuzz case count must be between 1 and 500")
    rng = random.Random(seed)
    programs: list[FuzzInput] = []
    for index in range(count):
        variable_count = rng.randint(1, 5)
        names = [f"fuzz_value_{index}_{n}" for n in range(variable_count)]
        declarations = [
            f"int {name} = {rng.randint(0, 5)};" for name in names
        ]
        statements = [
            _statement(rng, names, rng.randint(0, 2))
            for _ in range(rng.randint(2, 8))
        ]
        # Keep one deterministic, initialized return expression in every program.
        body = "\n    ".join(declarations + statements)
        source = (
            f"int main(void) {{\n    {body}\n"
            f"    return {names[0]};\n}}\n"
        )
        programs.append(FuzzInput(
            f"grammar_{index:04d}", source, seed, index
        ))
    return programs


def ast_kind_coverage(ast_document: object) -> frozenset[str]:
    """Return AST node-kind features used for structural-feedback corpus selection."""
    found: set[str] = set()

    def visit(value: object) -> None:
        if isinstance(value, dict):
            kind = value.get("kind")
            if isinstance(kind, str):
                found.add(kind)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(ast_document)
    return frozenset(found)


def select_novel_inputs(
    programs: list[FuzzInput], feature_sets: list[frozenset[str]]
) -> tuple[list[FuzzInput], frozenset[str]]:
    """Keep programs that add at least one previously unseen AST kind."""
    covered: set[str] = set()
    selected: list[FuzzInput] = []
    for program, features in zip(programs, feature_sets):
        novel = features - covered
        if novel:
            selected.append(program)
            covered.update(novel)
    return selected, frozenset(covered)


def minimize_failing_source(
    source: str, still_fails: Callable[[str], bool], max_attempts: int = 160
) -> str:
    """Bounded delta-debugging minimizer that preserves a caller-defined failure."""
    if not still_fails(source):
        return source
    current = source
    granularity = 2
    attempts = 0
    while len(current) >= 2 and attempts < max_attempts:
        chunk_size = max(1, (len(current) + granularity - 1) // granularity)
        reduced = False
        for start in range(0, len(current), chunk_size):
            if attempts >= max_attempts:
                break
            candidate = current[:start] + current[start + chunk_size:]
            attempts += 1
            if candidate and still_fails(candidate):
                current = candidate
                granularity = max(2, granularity - 1)
                reduced = True
                break
        if not reduced:
            if granularity >= len(current):
                break
            granularity = min(len(current), granularity * 2)
    return current
