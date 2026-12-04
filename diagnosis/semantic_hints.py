"""Turn compiler semantic diagnostics into actionable, explainable hints."""
from __future__ import annotations

import re

from .diagnose import Finding

_COMPILER_DIAGNOSTIC = re.compile(
    r"^-:(\d+):(\d+):\s+(error|warning)\[(SEM\d+)\]:\s+(.*)$"
)
_DECLARATION = re.compile(
    r"\b(?:int|float|double|char|void)\s+([A-Za-z_]\w*)"
)


def _distance(left: str, right: str) -> int:
    """Small Levenshtein distance implementation; no third-party dependency."""
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (a != b),
            ))
        previous = current
    return previous[-1]


def compiler_findings(source: str, stderr: str) -> list[Finding]:
    """Convert compiler semantic errors and warnings to structured UI findings."""
    declared = list(dict.fromkeys(_DECLARATION.findall(source)))
    findings: list[Finding] = []
    for raw in stderr.splitlines():
        match = _COMPILER_DIAGNOSTIC.match(raw.strip())
        if not match:
            continue
        line, column, severity, code, message = match.groups()
        line_number, column_number = int(line), int(column)
        if code == "SEM013" and severity == "warning":
            variable = re.search(r"(?:Variable|Compound assignment reads) '([^']+)'", message)
            name = variable.group(1) if variable else "variable"
            findings.append(Finding(
                code, "warning", line_number, column_number,
                f"Variable '{name}' may be read before it is initialized.",
                "At least one reachable control-flow path may reach this read without first assigning a value.",
                f"Initialize '{name}' before this statement, or assign it on every branch that can reach this read.",
            ))
        elif code == "SEM002" and severity == "error":
            unknown = re.search(r"undeclared identifier '([^']+)'", message)
            name = unknown.group(1) if unknown else ""
            ranked = sorted(
                ((_distance(name, item), item) for item in declared if item != name),
                key=lambda item: (item[0], item[1]),
            )
            suggestion = ""
            # Offer a spelling hint only when the closest declaration is unique.
            # Equal-distance candidates are ambiguous and must not be guessed.
            unique_closest = (
                ranked
                and ranked[0][0] <= max(2, len(name) // 3)
                and (len(ranked) == 1 or ranked[0][0] < ranked[1][0])
            )
            if unique_closest:
                suggestion = (
                    f"Did you mean '{ranked[0][1]}'? Check the spelling and scope; "
                    "the compiler will not rename it automatically."
                )
            elif ranked and ranked[0][0] <= max(2, len(name) // 3):
                suggestion = (
                    "More than one declared identifier is equally close. Check the "
                    "intended name and scope; no spelling correction was guessed."
                )
            else:
                suggestion = (
                    "Declare the identifier in the correct scope or use the intended "
                    "existing variable. No automatic rename was applied."
                )
            close_candidates = (
                [item for distance, item in ranked if distance == ranked[0][0]]
                if ranked and ranked[0][0] <= max(2, len(name) // 3)
                else []
            )
            findings.append(Finding(
                code, "error", line_number, column_number,
                f"Undeclared identifier '{name}'.",
                "This name is used, but no visible declaration was found at this point.",
                suggestion,
                tuple(close_candidates),
            ))
        elif code == "SEM001" and severity == "error":
            redeclared = re.search(r"Redeclaration of '([^']+)'", message)
            name = redeclared.group(1) if redeclared else "identifier"
            findings.append(Finding(
                code, "error", line_number, column_number,
                f"'{name}' is declared more than once in the same scope.",
                "The compiler found an earlier declaration with the same name in this scope.",
                "Rename one declaration if these are different variables, or remove the "
                "duplicate if it was accidental. No automatic change was applied.",
            ))
    return findings
