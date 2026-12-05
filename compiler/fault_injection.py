"""Semantic-aware fault injection for the supported educational C subset."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InjectedFault:
    name: str
    category: str
    expected_code: str
    source: str
    description: str
    automatically_repairable: bool


_VALID_PROGRAM = """int main(void) {
    int counter = 1;
    counter = counter + 1;
    return counter;
}
"""


def valid_seed_program() -> str:
    """Return a small, semantically valid source used as the injection seed."""
    return _VALID_PROGRAM


def generate_fault_cases() -> list[InjectedFault]:
    """Create deterministic syntax and semantic faults with known expectations."""
    source = _VALID_PROGRAM
    missing_semicolon = source.replace(
        "    int counter = 1;\n", "    int counter = 1\n", 1
    )
    typo_identifier = source.replace(
        "    return counter;\n", "    return counte;\n", 1
    )
    duplicate_declaration = source.replace(
        "    counter = counter + 1;\n",
        "    int counter = 2;\n    counter = counter + 1;\n", 1
    )
    break_outside_loop = source.replace(
        "    return counter;\n", "    break;\n    return counter;\n", 1
    )
    return [
        InjectedFault(
            "missing_semicolon", "syntax", "SYN", missing_semicolon,
            "Remove the terminator from a scalar declaration.",
            True,
        ),
        InjectedFault(
            "identifier_typo", "semantic", "SEM002", typo_identifier,
            "Change a return expression to a one-edit undeclared identifier.",
            True,
        ),
        InjectedFault(
            "duplicate_declaration", "semantic", "SEM001", duplicate_declaration,
            "Insert a second declaration with the same name in one scope.",
            False,
        ),
        InjectedFault(
            "break_outside_loop", "semantic", "SEM009", break_outside_loop,
            "Insert break outside any enclosing loop.",
            False,
        ),
    ]


def classify_diagnostics(stderr: str) -> list[str]:
    """Extract stable lexer/parser/semantic diagnostic codes from compiler output."""
    import re

    return sorted(set(re.findall(r"\[((?:LEX|SYN|SEM)\d+)\]", stderr)))


def fault_detected(fault: InjectedFault, stderr: str) -> bool:
    codes = classify_diagnostics(stderr)
    if fault.expected_code == "SYN":
        return any(code.startswith("SYN") for code in codes)
    return fault.expected_code in codes
