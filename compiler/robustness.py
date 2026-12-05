"""Deterministic stress, mutation, parser-recovery and regression-corpus helpers."""
from __future__ import annotations
import random
from dataclasses import dataclass

@dataclass(frozen=True)
class RobustnessInput:
    name: str
    source: str
    expected_success: bool
    category: str
    expected_diagnostics: int = 0

def generate_stress_inputs(seed: int, count: int) -> list[RobustnessInput]:
    if count < 1 or count > 500:
        raise ValueError("stress case count must be between 1 and 500")
    rng = random.Random(seed)
    cases = []
    for index in range(count):
        mode = index % 4
        if mode == 0:
            depth = rng.randint(12, 64)
            expression = "(" * depth + str(rng.randint(1, 9)) + ")" * depth
            source = f"int main(void) {{ int value = {expression}; return value; }}\n"
            category = "nested_expression"
        elif mode == 1:
            width = rng.randint(40, 180)
            declarations = "\n".join(f"int stress_value_{index}_{n} = {n % 17};" for n in range(width))
            source = f"int main(void) {{\n{declarations}\nreturn stress_value_{index}_{width - 1};\n}}\n"
            category = "declaration_volume"
        elif mode == 2:
            identifier = "identifier_" + ("x" * rng.randint(128, 2048))
            source = f"int main(void) {{ int {identifier} = 7; return {identifier}; }}\n"
            category = "long_identifier"
        else:
            functions = "\n".join(
                f"int stress_fn_{index}_{n}(int value) {{ return value + {n % 9}; }}"
                for n in range(rng.randint(8, 35))
            )
            source = f"{functions}\nint main(void) {{ return stress_fn_{index}_0(1); }}\n"
            category = "function_volume"
        cases.append(RobustnessInput(f"stress_{index:04d}_{category}", source, True, category))
    return cases

def generate_mutations(seed: int, count: int) -> list[RobustnessInput]:
    if count < 1 or count > 500:
        raise ValueError("mutation case count must be between 1 and 500")
    rng = random.Random(seed)
    base = "int main(void) { int value = 8 + 2; if (value > 5) value = value * 2; return value; }"
    operations = [
        ("delete_semicolon", lambda s: s.replace("int value = 8 + 2;", "int value = 8 + 2", 1), False),
        ("delete_rparen", lambda s: s.replace("if (value > 5)", "if (value > 5", 1), False),
        ("delete_rbrace", lambda s: s[:-1], False),
        ("insert_invalid_byte", lambda s: s.replace("value = 8", "value = @8", 1), False),
        ("duplicate_operator", lambda s: s.replace("8 + 2", "8 ++ + 2", 1), False),
        ("replace_operator", lambda s: s.replace("8 + 2", "8 * 2", 1), True),
        ("replace_comparison", lambda s: s.replace("value > 5", "value <= 5", 1), True),
        ("insert_parentheses", lambda s: s.replace("8 + 2", "(8 + 2)", 1), True),
    ]
    cases = []
    for index in range(count):
        operation = operations[index % len(operations)]
        name, mutate, expected = operation
        # Seed controls a harmless whitespace perturbation while keeping replay stable.
        source = mutate(base)
        if rng.randrange(2):
            source = source.replace("int main", "int  main", 1)
        cases.append(RobustnessInput(
            f"mutation_{index:04d}_{name}", source, expected, f"mutation:{name}"
        ))
    return cases

def recovery_input() -> RobustnessInput:
    source = "int main(void) { int first = ; int second = ; return 0; }\n"
    return RobustnessInput("parser_multi_error_recovery", source, False,
                           "parser_recovery", expected_diagnostics=2)
