"""Multi-file project analysis, cross-function dependency tracking and safe repair proposals.

The current compiler accepts a C subset and function definitions, not full C
header prototypes/linking. This project layer parses each .c translation unit
independently, then resolves calls across the supplied project files. Header
include edges are indexed from quoted includes; headers are not independently
parsed as translation units.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import difflib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from diagnosis.repair import ROOT, resolve_parser_path

MAX_PROJECT_FILES = 32
MAX_FILE_CHARS = 100_000
SOURCE_SUFFIXES = {".c", ".h"}
BUILTIN_EXTERNALS = {
    "printf", "scanf", "puts", "putchar", "getchar", "malloc", "calloc",
    "realloc", "free", "strlen", "strcmp", "strcpy", "memcpy", "exit",
    "sqrt", "pow", "abs",
}


@dataclass(frozen=True)
class ProjectIssue:
    code: str
    severity: str
    path: str
    line: int
    column: int
    symbol: str
    message: str
    candidates: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def _walk(node: dict):
    yield node
    for child in node.get("children", []):
        if isinstance(child, dict):
            yield from _walk(child)


def _children(node: dict) -> list[dict]:
    return [item for item in node.get("children", []) if isinstance(item, dict)]


def _loc(node: dict) -> tuple[int, int]:
    loc = node.get("loc") or {}
    return int(loc.get("line", 1)), int(loc.get("column", 1))


def _parse_translation_unit(path: str, source: str, timeout: float) -> tuple[dict | None, str]:
    parser = resolve_parser_path()
    if not parser.is_file():
        raise RuntimeError("Compiler executable not found; run make first.")
    result = subprocess.run(
        [str(parser.resolve()), "--ast", "-"], input=source, text=True,
        capture_output=True, cwd=ROOT, timeout=timeout, check=False,
    )
    if result.returncode != 0:
        return None, result.stderr.strip() or result.stdout.strip() or "Compiler rejected source."
    try:
        tree = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return None, f"Compiler returned invalid AST JSON: {exc}"
    return tree, result.stderr.strip()


def _function_info(tree: dict, path: str) -> list[dict]:
    functions = []
    for node in _children(tree):
        if node.get("kind") != "function":
            continue
        params = next((child for child in _children(node)
                       if child.get("kind") == "parameter_list"), None)
        parameter_nodes = _children(params) if params else []
        body = next((child for child in _children(node)
                     if child.get("kind") == "block"), None)
        line, column = _loc(node)
        functions.append({
            "name": node.get("text", ""),
            "return_type": node.get("type", "int"),
            "parameters": [
                {"name": p.get("text", ""), "type": p.get("type", "int")}
                for p in parameter_nodes if p.get("kind") == "parameter"
            ],
            "parameter_count": len([
                p for p in parameter_nodes if p.get("kind") == "parameter"
            ]),
            "path": path, "line": line, "column": column,
            "body": body,
        })
    return functions


def _calls(function: dict) -> list[dict]:
    found = []
    body = function.get("body")
    if not body:
        return found
    for node in _walk(body):
        if node.get("kind") != "call":
            continue
        children = _children(node)
        callee = children[0] if children else {}
        if callee.get("kind") != "identifier":
            continue
        line, column = _loc(callee)
        found.append({
            "name": callee.get("text", ""),
            "line": line, "column": column,
            "argument_count": max(0, len(children) - 1),
            "caller": function["name"],
            "caller_path": function["path"],
        })
    return found


def _include_edges(files: dict[str, str]) -> list[dict]:
    edges = []
    known = set(files)
    for path, source in files.items():
        for line_no, line in enumerate(source.splitlines(), 1):
            match = re.match(r'\s*#\s*include\s*"([^"]+)"', line)
            if not match:
                continue
            target = str((Path(path).parent / match.group(1)).as_posix())
            if target in known:
                edges.append({"from": path, "to": target, "line": line_no})
    return edges


def _cycles(edges: list[dict]) -> list[list[str]]:
    graph: dict[str, list[str]] = {}
    for edge in edges:
        graph.setdefault(edge["from"], []).append(edge["to"])
    visiting: list[str] = []
    done: set[str] = set()
    cycles: list[list[str]] = []

    def visit(node: str):
        if node in visiting:
            cycle = visiting[visiting.index(node):] + [node]
            normalized = tuple(cycle)
            if not any(tuple(item) == normalized or tuple(item) == normalized[::-1]
                       for item in cycles):
                cycles.append(cycle)
            return
        if node in done:
            return
        visiting.append(node)
        for target in graph.get(node, []):
            visit(target)
        visiting.pop()
        done.add(node)

    for node in graph:
        visit(node)
    return cycles


def analyze_project(files: dict[str, str], *, timeout: float = 10.0) -> dict:
    """Analyze all supplied .c files and resolve project-local function calls."""
    if not isinstance(files, dict) or not files or len(files) > MAX_PROJECT_FILES:
        raise ValueError(f"Provide between 1 and {MAX_PROJECT_FILES} project files.")
    normalized: dict[str, str] = {}
    for raw_path, source in files.items():
        if not isinstance(raw_path, str) or not isinstance(source, str):
            raise ValueError("Each project entry must map a relative path to source text.")
        path = Path(raw_path)
        if path.is_absolute() or ".." in path.parts or not raw_path.strip():
            raise ValueError(f"Unsafe project-relative path: {raw_path!r}")
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            raise ValueError(f"Only .c translation units are currently supported: {raw_path}")
        if len(source) > MAX_FILE_CHARS:
            raise ValueError(f"Source exceeds {MAX_FILE_CHARS} characters: {raw_path}")
        canonical = path.as_posix()
        if canonical in normalized:
            raise ValueError(f"Duplicate normalized project path: {canonical}")
        normalized[canonical] = source

    trees: dict[str, dict] = {}
    parse_failures = []
    for path, source in sorted(normalized.items()):
        tree, diagnostic = _parse_translation_unit(path, source, timeout)
        if tree is None:
            parse_failures.append({
                "path": path, "diagnostic": diagnostic,
            })
        else:
            trees[path] = tree

    definitions: dict[str, list[dict]] = {}
    for path, tree in trees.items():
        for function in _function_info(tree, path):
            definitions.setdefault(function["name"], []).append(function)

    issues: list[ProjectIssue] = []
    for name, entries in definitions.items():
        if len(entries) > 1:
            for duplicate in entries[1:]:
                issues.append(ProjectIssue(
                    "PRJ001", "error", duplicate["path"], duplicate["line"],
                    duplicate["column"], name,
                    f"Function '{name}' has multiple definitions in the supplied project.",
                ))

    calls = []
    dependency_edges = []
    for path, tree in trees.items():
        for function in _function_info(tree, path):
            for call in _calls(function):
                call["resolved_definitions"] = [
                    {"path": item["path"], "line": item["line"]}
                    for item in definitions.get(call["name"], [])
                ]
                calls.append(call)
                targets = definitions.get(call["name"], [])
                if targets:
                    for target in targets:
                        dependency_edges.append({
                            "from": f"{path}:{function['name']}",
                            "to": f"{target['path']}:{target['name']}",
                            "kind": "function_call",
                            "line": call["line"],
                        })
                    expected = targets[0]["parameter_count"]
                    if call["argument_count"] != expected:
                        issues.append(ProjectIssue(
                            "PRJ002", "error", path, call["line"], call["column"],
                            call["name"],
                            f"Call to '{call['name']}' supplies {call['argument_count']} "
                            f"argument(s); project definition expects {expected}.",
                        ))
                elif call["name"] not in BUILTIN_EXTERNALS:
                    issues.append(ProjectIssue(
                        "PRJ003", "warning", path, call["line"], call["column"],
                        call["name"],
                        f"Call to '{call['name']}' has no definition in the supplied project. "
                        "It may be provided by an external library or omitted source file.",
                    ))

    include_edges = _include_edges(normalized)
    result_issues = [item.to_dict() for item in issues]
    result_issues.extend({
        "code": "PRJ000", "severity": "error", "path": item["path"],
        "line": 1, "column": 1, "symbol": "",
        "message": f"Translation unit could not be analyzed: {item['diagnostic']}",
        "candidates": [],
    } for item in parse_failures)
    return {
        "ok": not any(item["severity"] == "error" for item in result_issues),
        "files_received": len(normalized),
        "translation_units_analyzed": len(trees),
        "parse_failures": parse_failures,
        "functions": [
            {key: value for key, value in item.items() if key != "body"}
            for name in sorted(definitions) for item in definitions[name]
        ],
        "function_count": sum(len(items) for items in definitions.values()),
        "calls": calls,
        "dependency_edges": dependency_edges,
        "include_edges": include_edges,
        "include_cycles": _cycles(include_edges),
        "function_dependency_cycles": _cycles([
            {"from": edge["from"], "to": edge["to"]}
            for edge in dependency_edges
        ]),
        "callers_by_function": {
            name: sorted({call["caller_path"] + ":" + call["caller"]
                          for call in calls if call["name"] == name})
            for name in sorted(definitions)
        },
        "issues": result_issues,
        "limitations": [
            "The compiler grammar currently supports function definitions, not full C prototypes.",
            "Only supplied .c files are parsed; supplied .h files are used for quoted-include dependency indexing, not parsed as translation units.",
            "Project-wide call resolution is limited to definitions present in the submitted project.",
            "Function argument-count checks are exact; complete C type, linkage, macro and ABI analysis is not implemented.",
        ],
    }


def _distance(left: str, right: str) -> int:
    return sum(1 for _ in difflib.SequenceMatcher(a=left, b=right).get_opcodes()
               if _[0] != "equal") if False else _levenshtein(left, right)


def _levenshtein(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def generate_project_repair_candidates(files: dict[str, str]) -> list[dict]:
    """Suggest only unique, same-arity project function-name corrections."""
    analysis = analyze_project(files)
    definitions: dict[str, list[dict]] = {}
    for function in analysis["functions"]:
        definitions.setdefault(function["name"], []).append(function)
    candidates = []
    for call in analysis["calls"]:
        if call["name"] in definitions or call["name"] in BUILTIN_EXTERNALS:
            continue
        arity_matches = [
            item for name, entries in definitions.items()
            if any(entry["parameter_count"] == call["argument_count"] for entry in entries)
            for item in [name]
        ]
        ranked = sorted(
            (_levenshtein(call["name"], name), name)
            for name in arity_matches
        )
        if not ranked:
            continue
        threshold = max(1, len(call["name"]) // 4)
        best_distance = ranked[0][0]
        best_names = [name for distance, name in ranked if distance == best_distance]
        if best_distance > threshold or len(best_names) != 1:
            continue
        replacement = best_names[0]
        path = call["caller_path"]
        source = files[path]
        lines = source.splitlines(keepends=True)
        if not (1 <= call["line"] <= len(lines)):
            continue
        line = lines[call["line"] - 1]
        start = call["column"] - 1
        token = re.match(r"[A-Za-z_]\w*", line[start:])
        if not token or token.group(0) != call["name"]:
            continue
        lines[call["line"] - 1] = line[:start] + replacement + line[start + token.end():]
        changed = "".join(lines)
        candidates.append({
            "candidate_id": f"PRJ-FUNC-{path}-{call['line']}-{call['column']}",
            "rule": "PROJECT-FUNCTION-NAME",
            "path": path,
            "line": call["line"],
            "column": call["column"],
            "original": call["name"],
            "replacement": replacement,
            "source": changed,
            "explanation": (
                f"'{call['name']}' is not defined in the supplied project. "
                f"'{replacement}' is the unique closest project function with "
                f"{call['argument_count']} parameter(s). Confirm programmer intent."
            ),
            "semantic_equivalence_to_original_claimed": False,
        })
    return candidates


def validate_project_repair(files: dict[str, str], candidate: dict) -> dict:
    """Re-analyze the complete project after one proposed source-file edit."""
    path = candidate["path"]
    if path not in files:
        return {"eligible": False, "reason": "Candidate path is not in the project."}
    changed_files = dict(files)
    changed_files[path] = candidate["source"]
    before = analyze_project(files)
    after = analyze_project(changed_files)
    before_errors = sum(item["severity"] == "error" for item in before["issues"])
    after_errors = sum(item["severity"] == "error" for item in after["issues"])
    resolved = any(
        call["name"] == candidate["replacement"]
        and call["caller_path"] == path
        and call["line"] == candidate["line"]
        for call in after["calls"]
    )
    eligible = after["ok"] and resolved and after_errors <= before_errors
    return {
        "eligible": eligible,
        "project_before_ok": before["ok"],
        "project_after_ok": after["ok"],
        "errors_before": before_errors,
        "errors_after": after_errors,
        "target_call_resolved": resolved,
        "source_preserved_until_approval": True,
        "semantic_equivalence_to_original_claimed": False,
        "reason": (
            "Whole-project analysis passes and the corrected call resolves. "
            "Review and approve the source diff; behaviour equivalence is not proven."
            if eligible else
            "The proposed edit did not pass whole-project validation; original files remain unchanged."
        ),
        "project_analysis": after,
    }


def analyze_and_repair_project(files: dict[str, str]) -> dict:
    """Return whole-project diagnostics and fully re-analyzed repair proposals."""
    analysis = analyze_project(files)
    proposals = []
    for candidate in generate_project_repair_candidates(files):
        verification = validate_project_repair(files, candidate)
        proposals.append({
            **{key: value for key, value in candidate.items() if key != "source"},
            "source": candidate["source"],
            "verification": verification,
            "eligible": verification["eligible"],
        })
    return {
        "analysis": analysis,
        "repair_candidates": proposals,
        "eligible_repair_count": sum(item["eligible"] for item in proposals),
        "automatic_changes_applied": False,
    }
