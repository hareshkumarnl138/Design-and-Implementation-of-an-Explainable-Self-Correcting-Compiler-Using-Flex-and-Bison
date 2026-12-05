"""Context-aware identifier visibility and auditable repair explanations.

This module deliberately models only the scalar declarations supported by the
current compiler subset. It is a conservative source-level aid, not a full C
name resolver; the Flex/Bison semantic pass remains authoritative.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class VisibleDeclaration:
    name: str
    type_name: str
    line: int
    column: int
    scope_depth: int

    def to_dict(self) -> dict:
        return asdict(self)


def _scope_map(source: str):
    """Return brace scopes and the innermost scope at every source offset."""
    scopes = [{"id": 0, "parent": None, "start": 0, "end": len(source), "depth": 0}]
    stack = [0]
    offset_scope = [0] * (len(source) + 1)
    state = "code"
    i = 0
    while i < len(source):
        offset_scope[i] = stack[-1]
        ch = source[i]
        nxt = source[i:i + 2]
        if state == "line_comment":
            if ch == "\n":
                state = "code"
        elif state == "block_comment":
            if nxt == "*/":
                state = "code"
                if i + 1 < len(source):
                    offset_scope[i + 1] = stack[-1]
                i += 1
        elif state in {"string", "char"}:
            if ch == "\\\\":
                if i + 1 < len(source):
                    offset_scope[i + 1] = stack[-1]
                i += 1
            elif (state == "string" and ch == '"') or (state == "char" and ch == "'"):
                state = "code"
        else:
            if nxt == "//":
                state = "line_comment"
                if i + 1 < len(source):
                    offset_scope[i + 1] = stack[-1]
                i += 1
            elif nxt == "/*":
                state = "block_comment"
                if i + 1 < len(source):
                    offset_scope[i + 1] = stack[-1]
                i += 1
            elif ch == '"':
                state = "string"
            elif ch == "'":
                state = "char"
            elif ch == "{":
                parent = stack[-1]
                scope_id = len(scopes)
                scopes.append({
                    "id": scope_id, "parent": parent, "start": i + 1,
                    "end": len(source), "depth": scopes[parent]["depth"] + 1,
                })
                stack.append(scope_id)
            elif ch == "}" and len(stack) > 1:
                scopes[stack[-1]]["end"] = i
                stack.pop()
        i += 1
    offset_scope[len(source)] = stack[-1]
    return scopes, offset_scope


def _is_ancestor(scopes, ancestor: int, child: int) -> bool:
    current = child
    while current is not None:
        if current == ancestor:
            return True
        current = scopes[current]["parent"]
    return False


def visible_declarations(source: str, line: int, column: int) -> list[VisibleDeclaration]:
    """Return declarations visible at a diagnostic location, respecting blocks."""
    if line < 1 or column < 1:
        return []
    lines = source.splitlines(keepends=True)
    if line > len(lines):
        return []
    line_start = sum(len(item) for item in lines[:line - 1])
    use_offset = line_start + column - 1
    if use_offset > len(source):
        return []
    scopes, offset_scope = _scope_map(source)
    use_scope = offset_scope[min(use_offset, len(source))]
    declarations: list[VisibleDeclaration] = []
    pattern = re.compile(
        r"\b(int|float|double|char|void)\s+([A-Za-z_]\w*)\b"
    )
    for match in pattern.finditer(source):
        name = match.group(2)
        decl_offset = match.start(2)
        decl_line = source.count("\n", 0, decl_offset) + 1
        decl_column = decl_offset - source.rfind("\n", 0, decl_offset)
        decl_scope = offset_scope[min(decl_offset, len(source))]
        # Function parameters appear before their body scope opens. Associate
        # them with the immediately following function body when appropriate.
        tail = source[match.end():]
        if re.match(r"\s*\([^{};]*\)\s*\{", tail):
            brace_offset = match.end() + re.search(
                r"\s*\([^{};]*\)\s*\{", tail
            ).end() - 1
            body_scope = next(
                (item["id"] for item in scopes if item["start"] == brace_offset + 1),
                None,
            )
            if body_scope is not None:
                decl_scope = body_scope
        if decl_offset > use_offset:
            continue
        if not _is_ancestor(scopes, decl_scope, use_scope):
            continue
        declarations.append(VisibleDeclaration(
            name=name, type_name=match.group(1), line=decl_line,
            column=decl_column, scope_depth=scopes[decl_scope]["depth"],
        ))
    # In a shadowed scope, the nearest declaration of a spelling wins.
    latest: dict[str, VisibleDeclaration] = {}
    for item in declarations:
        prior = latest.get(item.name)
        if prior is None or (item.scope_depth, item.line, item.column) > (
            prior.scope_depth, prior.line, prior.column
        ):
            latest[item.name] = item
    return sorted(latest.values(), key=lambda item: (item.name, -item.scope_depth))


def context_candidate_names(source: str, line: int, column: int,
                            unknown: str) -> list[str]:
    """Filter edit-distance suggestions to declarations visible at the use."""
    visible = visible_declarations(source, line, column)
    names = [item.name for item in visible if item.name != unknown]
    if not names:
        return []
    def distance(left: str, right: str) -> int:
        previous = list(range(len(right) + 1))
        for i, a in enumerate(left, 1):
            current = [i]
            for j, b in enumerate(right, 1):
                current.append(min(
                    current[-1] + 1, previous[j] + 1,
                    previous[j - 1] + (a != b),
                ))
            previous = current
        return previous[-1]
    ranked = sorted((distance(unknown, name), name) for name in names)
    best = ranked[0][0]
    threshold = max(2, len(unknown) // 3)
    return [name for score, name in ranked if score == best] if best <= threshold else []


def explain_repair(original: str, repaired: str, *, rule: str,
                   explanation: str, compiler_validated: bool,
                   tac_generated: bool, confidence_score: float | None = None) -> dict:
    """Create a before/after diff and explicit limits of semantic evidence."""
    before_lines = original.splitlines()
    after_lines = repaired.splitlines()
    diff = list(difflib.unified_diff(
        before_lines, after_lines, fromfile="original.c", tofile="repaired.c",
        lineterm="",
    ))
    if not diff:
        change_summary = "No source changes."
    else:
        added = sum(line.startswith("+") and not line.startswith("+++") for line in diff)
        removed = sum(line.startswith("-") and not line.startswith("---") for line in diff)
        change_summary = f"{added} line(s) added and {removed} line(s) removed or replaced."
    return {
        "rule": rule,
        "explanation": explanation,
        "change_summary": change_summary,
        "unified_diff": "\n".join(diff),
        "compiler_validated": bool(compiler_validated),
        "tac_generated": bool(tac_generated),
        "semantic_preservation": {
            "status": "not_proven",
            "reason": (
                "Compiler acceptance and TAC generation establish that the repaired "
                "program is accepted by the supported subset. They do not prove that "
                "the edit preserves the programmer's intended behaviour. Review the "
                "diff and run differential tests with representative inputs."
            ),
        },
        "confidence_score": confidence_score,
        "confidence_kind": "heuristic_score_not_probability",
    }
