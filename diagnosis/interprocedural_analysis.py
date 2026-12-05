"""Whole-project interprocedural global-variable data-flow analysis.

This is a conservative AST-based analysis for the repository's supported C subset.
It tracks direct and transitive global reads/writes through known function calls.
It does not model pointer aliasing, indirect calls, concurrency, or full C linkage.
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import subprocess

from diagnosis.repair import ROOT, resolve_parser_path
from diagnosis.project_analysis import analyze_project, _children, _walk, _loc

MAX_CALL_DEPTH = 10


def _parse(path: str, source: str, timeout: float = 10.0):
    parser = resolve_parser_path()
    if not parser.is_file():
        raise RuntimeError("Compiler executable not found; run make first.")
    result = subprocess.run(
        [str(parser.resolve()), "--ast", "-"], input=source, text=True,
        capture_output=True, cwd=ROOT, timeout=timeout, check=False,
    )
    if result.returncode != 0:
        return None, result.stderr.strip() or result.stdout.strip()
    try:
        return json.loads(result.stdout), ""
    except json.JSONDecodeError as exc:
        return None, f"Invalid AST JSON: {exc}"


def _global_symbols(tree: dict, path: str) -> list[dict]:
    symbols = []
    for declaration in _children(tree):
        if declaration.get("kind") != "declaration":
            continue
        for declarator in _children(declaration):
            if declarator.get("kind") != "declarator":
                continue
            symbols.append({
                "name": declarator.get("text", ""),
                "type": declaration.get("text", "int"),
                "path": path,
                "line": _loc(declarator)[0],
                "column": _loc(declarator)[1],
                "initialized": bool(_children(declarator)),
            })
    return symbols


def _function_nodes(tree: dict, path: str) -> list[dict]:
    result = []
    for node in _children(tree):
        if node.get("kind") != "function":
            continue
        body = next((child for child in _children(node)
                     if child.get("kind") == "block"), None)
        result.append({"name": node.get("text", ""), "path": path, "body": body})
    return result


def _identifier_effects(body: dict, globals_by_name: set[str]) -> tuple[set[str], set[str]]:
    reads: set[str] = set()
    writes: set[str] = set()

    def visit(node: dict, mode: str = "read"):
        if not isinstance(node, dict):
            return
        kind = node.get("kind")
        children = _children(node)
        if kind == "assignment" and children:
            lhs = children[0]
            op = node.get("text", "=")
            if lhs.get("kind") == "identifier" and lhs.get("text") in globals_by_name:
                name = lhs["text"]
                writes.add(name)
                if op != "=":
                    reads.add(name)
            else:
                visit(lhs, "read")
            for child in children[1:]:
                visit(child, "read")
            return
        if kind == "unary" and children:
            op = node.get("text", "")
            target = children[0]
            if op in {"++", "--", "post++", "post--"} and target.get("kind") == "identifier" and target.get("text") in globals_by_name:
                reads.add(target["text"])
                writes.add(target["text"])
                return
        if kind == "identifier" and node.get("text") in globals_by_name:
            (writes if mode == "write" else reads).add(node["text"])
            return
        for child in children:
            visit(child, "read")

    visit(body)
    return reads, writes


def analyze_interprocedural_project(files: dict[str, str], *, timeout: float = 10.0) -> dict:
    """Compute direct and transitive global effects for each supplied function."""
    base = analyze_project(files, timeout=timeout)
    trees = {}
    parse_failures = []
    for path, source in sorted(files.items()):
        if Path(path).suffix.lower() != ".c":
            continue
        tree, error = _parse(path, source, timeout)
        if tree is None:
            parse_failures.append({"path": path, "diagnostic": error})
        else:
            trees[path] = tree

    globals_list = [item for tree_path, tree in trees.items()
                    for item in _global_symbols(tree, tree_path)]
    globals_by_name = {}
    for item in globals_list:
        globals_by_name.setdefault(item["name"], []).append(item)
    global_names = set(globals_by_name)

    functions = {}
    for path, tree in trees.items():
        for function in _function_nodes(tree, path):
            key = f"{path}:{function['name']}"
            direct_reads, direct_writes = _identifier_effects(
                function["body"] or {}, global_names
            )
            functions[key] = {
                "path": path, "name": function["name"],
                "direct_global_reads": sorted(direct_reads),
                "direct_global_writes": sorted(direct_writes),
                "calls": [],
            }

    # Bind call names to unique project definitions; ambiguous names stay unresolved.
    name_to_keys = {}
    for key, item in functions.items():
        name_to_keys.setdefault(item["name"], []).append(key)
    for path, tree in trees.items():
        for function in _function_nodes(tree, path):
            key = f"{path}:{function['name']}"
            body = function["body"] or {}
            for node in _walk(body):
                if node.get("kind") != "call":
                    continue
                children = _children(node)
                callee = children[0] if children else {}
                name = callee.get("text") if callee.get("kind") == "identifier" else None
                targets = name_to_keys.get(name, [])
                if len(targets) == 1:
                    functions[key]["calls"].append(targets[0])

    # Monotone union fixed point: transitive effects flow from callees to callers.
    summaries = {
        key: {
            "reads": set(item["direct_global_reads"]),
            "writes": set(item["direct_global_writes"]),
        } for key, item in functions.items()
    }
    changed = True
    iterations = 0
    while changed and iterations < max(1, len(functions) * (len(global_names) + 1) + 1):
        changed = False
        iterations += 1
        for key, item in functions.items():
            for callee in item["calls"]:
                for effect in ("reads", "writes"):
                    before = len(summaries[key][effect])
                    summaries[key][effect].update(summaries[callee][effect])
                    changed |= len(summaries[key][effect]) != before

    for key, item in functions.items():
        item["transitive_global_reads"] = sorted(summaries[key]["reads"])
        item["transitive_global_writes"] = sorted(summaries[key]["writes"])
        item["calls"] = sorted(set(item["calls"]))

    readers = {name: [] for name in sorted(global_names)}
    writers = {name: [] for name in sorted(global_names)}
    for key, summary in summaries.items():
        for name in summary["reads"]:
            readers[name].append(key)
        for name in summary["writes"]:
            writers[name].append(key)

    dependencies = []
    for name in sorted(global_names):
        for writer in writers[name]:
            for reader in readers[name]:
                if writer != reader:
                    dependencies.append({
                        "global": name, "from_function": writer,
                        "to_function": reader, "kind": "write_to_read",
                    })

    issues = []
    for name, definitions in globals_by_name.items():
        if len(definitions) > 1:
            issues.append({
                "code": "IPR001", "severity": "warning", "symbol": name,
                "message": "Multiple translation units define this global name; external linkage/ODR-style conflicts need manual review.",
                "definitions": definitions,
            })
    if parse_failures:
        issues.extend({
            "code": "IPR000", "severity": "error", "symbol": "",
            "path": item["path"], "message": item["diagnostic"],
        } for item in parse_failures)

    return {
        "ok": base["ok"] and not parse_failures,
        "project_analysis": base,
        "global_symbols": globals_list,
        "global_count": len(globals_list),
        "functions": functions,
        "global_readers": readers,
        "global_writers": writers,
        "global_dependency_edges": dependencies,
        "function_summary_iterations": iterations,
        "summary_fixed_point_reached": not changed,
        "issues": issues,
        "limitations": [
            "Global effects are inferred from explicit scalar identifier AST nodes in the supported C subset.",
            "Pointer aliases, address escapes, arrays, structs, function pointers, indirect calls and concurrency are not modelled.",
            "Only unique project-local direct calls propagate summaries; ambiguous and external calls are conservatively not expanded.",
            "This is not full C linkage, extern declaration, translation-unit type compatibility, or memory-model analysis.",
        ],
    }


def generate_interprocedural_repair_candidates(files: dict[str, str]) -> list[dict]:
    """Suggest unique global-name typo repairs; proposals remain unapproved."""
    global_defs = {}
    for path, source in files.items():
        if Path(path).suffix.lower() != ".c":
            continue
        tree, _ = _parse(path, source)
        if tree is None:
            continue
        for item in _global_symbols(tree, path):
            global_defs.setdefault(item["name"], []).append(item)

    candidates = []
    identifier_re = re.compile(r"\b[A-Za-z_]\w*\b")
    for path, source in files.items():
        if Path(path).suffix.lower() != ".c":
            continue
        # Only consider unresolved identifiers reported by compiler semantic diagnostics.
        parser = resolve_parser_path()
        result = subprocess.run(
            [str(parser.resolve()), "--ast", "-"], input=source, text=True,
            capture_output=True, cwd=ROOT, timeout=10.0, check=False,
        )
        diagnostic_text = result.stderr + "\n" + result.stdout
        for match in re.finditer(r"Undeclared identifier '([^']+)'", diagnostic_text):
            original = match.group(1)
            ranked = sorted(
                (_distance(original, name), name)
                for name in global_defs
                if name != original
            )
            if not ranked:
                continue
            best = ranked[0][0]
            names = [name for distance, name in ranked if distance == best]
            if len(names) != 1 or best > max(1, len(original) // 4):
                continue
            replacement = names[0]
            token = re.search(r"\b" + re.escape(original) + r"\b", source)
            if not token:
                continue
            changed = source[:token.start()] + replacement + source[token.end():]
            candidate_files = dict(files)
            candidate_files[path] = changed
            try:
                verification = analyze_interprocedural_project(candidate_files)
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
                continue
            eligible = verification["ok"]
            candidates.append({
                "path": path, "original": original, "replacement": replacement,
                "source": changed, "eligible": eligible,
                "whole_project_reanalysis_passed": eligible,
                "semantic_equivalence_to_original_claimed": False,
                "note": "Review the cross-file binding and behaviour before approval; validation is not proof of intended semantics.",
            })
    return candidates


def _distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def analyze_and_repair_interprocedural_project(files: dict[str, str]) -> dict:
    analysis = analyze_interprocedural_project(files)
    candidates = generate_interprocedural_repair_candidates(files)
    return {
        "analysis": analysis,
        "repair_candidates": candidates,
        "eligible_repair_count": sum(bool(item["eligible"]) for item in candidates),
        "automatic_changes_applied": False,
    }
