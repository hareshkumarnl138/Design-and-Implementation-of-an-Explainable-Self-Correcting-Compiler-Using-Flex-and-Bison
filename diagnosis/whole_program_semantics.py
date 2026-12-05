"""Stage 3.17 whole-program control-flow, state and side-effect analysis.

The module builds conservative per-function control-flow summaries over the
compiler's AST subset, propagates effects through the project call graph, and
reports optimization opportunities without rewriting source or TAC.
"""
from __future__ import annotations

from diagnosis.interprocedural_analysis import analyze_interprocedural_project
from diagnosis.project_analysis import _children, _walk


def _merge(items):
    reads, writes = set(), set()
    for item in items:
        reads.update(item["may_read"])
        writes.update(item["may_write"])
    return reads, writes


def _empty():
    return {"may_read": set(), "may_write": set(), "must_write": set(),
            "terminates": False, "branches": 0, "loops": 0}


def _expr_effect(node, globals_set, summaries):
    result = _empty()
    if not isinstance(node, dict):
        return result
    kind = node.get("kind")
    children = _children(node)
    if kind == "identifier" and node.get("text") in globals_set:
        result["may_read"].add(node["text"])
    elif kind == "assignment" and children:
        lhs = children[0]
        op = node.get("text", "=")
        if lhs.get("kind") == "identifier" and lhs.get("text") in globals_set:
            name = lhs["text"]
            result["may_write"].add(name)
            result["must_write"].add(name)
            if op != "=":
                result["may_read"].add(name)
        else:
            result = _combine_expr(result, _expr_effect(lhs, globals_set, summaries))
        for child in children[1:]:
            result = _combine_expr(result, _expr_effect(child, globals_set, summaries))
        return result
    elif kind == "call":
        callee = children[0] if children else {}
        name = callee.get("text") if callee.get("kind") == "identifier" else None
        targets = summaries.get(name, [])
        if len(targets) == 1:
            effect = targets[0]
            result["may_read"].update(effect["may_read"])
            result["may_write"].update(effect["may_write"])
        else:
            # Unknown/external/ambiguous calls may observe or mutate any known global.
            result["may_read"].update(globals_set)
            result["may_write"].update(globals_set)
        for arg in children[1:]:
            result = _combine_expr(result, _expr_effect(arg, globals_set, summaries))
        return result
    elif kind == "unary" and children:
        op = node.get("text", "")
        target = children[0]
        if op in {"++", "--", "post++", "post--"} and target.get("kind") == "identifier" and target.get("text") in globals_set:
            result["may_read"].add(target["text"])
            result["may_write"].add(target["text"])
            result["must_write"].add(target["text"])
            return result
    for child in children:
        result = _combine_expr(result, _expr_effect(child, globals_set, summaries))
    return result


def _combine_expr(left, right):
    for key in ("may_read", "may_write", "must_write"):
        left[key].update(right[key])
    left["terminates"] = left["terminates"] or right["terminates"]
    left["branches"] += right["branches"]
    left["loops"] += right["loops"]
    return left


def _stmt(node, globals_set, summaries):
    result = _empty()
    if not isinstance(node, dict):
        return result
    kind = node.get("kind")
    children = _children(node)

    if kind in {"translation_unit", "function", "parameter_list", "parameter", "declaration", "declarator"}:
        for child in children:
            result = _combine_expr(result, _stmt(child, globals_set, summaries))
        return result
    if kind == "block":
        for child in children:
            if result["terminates"]:
                break
            result = _combine_expr(result, _stmt(child, globals_set, summaries))
        return result
    if kind in {"return", "break", "continue"}:
        for child in children:
            result = _combine_expr(result, _expr_effect(child, globals_set, summaries))
        result["terminates"] = True
        return result
    if kind == "if":
        condition = _expr_effect(children[0], globals_set, summaries) if children else _empty()
        then = _stmt(children[1], globals_set, summaries) if len(children) > 1 else _empty()
        otherwise = _stmt(children[2], globals_set, summaries) if len(children) > 2 else _empty()
        result = _combine_expr(condition, _empty())
        result["may_read"].update(then["may_read"] | otherwise["may_read"])
        result["may_write"].update(then["may_write"] | otherwise["may_write"])
        result["must_write"].update(then["must_write"] & otherwise["must_write"] if len(children) > 2 else set())
        result["branches"] += 1 + then["branches"] + otherwise["branches"]
        result["loops"] += then["loops"] + otherwise["loops"]
        result["terminates"] = len(children) > 2 and then["terminates"] and otherwise["terminates"]
        return result
    if kind in {"while", "for", "do_while"}:
        parts = [_expr_effect(child, globals_set, summaries) if child.get("kind") not in {"block", "if", "while", "for", "do_while", "return", "expression_statement"} else _stmt(child, globals_set, summaries) for child in children]
        for part in parts:
            result = _combine_expr(result, part)
        result["must_write"].clear()  # A loop may execute zero times (conservative for do-while too).
        result["loops"] += 1
        result["terminates"] = False
        return result
    if kind == "expression_statement":
        for child in children:
            result = _combine_expr(result, _expr_effect(child, globals_set, summaries))
        return result
    for child in children:
        result = _combine_expr(result, _stmt(child, globals_set, summaries))
    return result


def _tarjan(graph):
    index, stack, on_stack, indices, low, components = 0, [], set(), {}, {}, []
    def visit(node):
        nonlocal index
        indices[node] = low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in graph.get(node, []):
            if target not in indices:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], indices[target])
        if low[node] == indices[node]:
            component = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            components.append(sorted(component))
    for node in graph:
        if node not in indices:
            visit(node)
    return components


def analyze_whole_program_semantics(files: dict[str, str], *, timeout: float = 10.0) -> dict:
    base = analyze_interprocedural_project(files, timeout=timeout)
    functions = base["functions"]
    globals_set = {item["name"] for item in base["global_symbols"]}
    # Resolve AST bodies once per supplied source. Reuse the parser and AST helpers
    # through the existing stage-3.16 analysis interface's internal parse function.
    from diagnosis.interprocedural_analysis import _parse, _function_nodes
    bodies = {}
    for path, source in sorted(files.items()):
        if not path.lower().endswith(".c"):
            continue
        tree, error = _parse(path, source, timeout)
        if tree is None:
            continue
        for fn in _function_nodes(tree, path):
            key = f"{path}:{fn['name']}"
            if key in functions:
                bodies[key] = fn["body"] or {}

    keys_by_name = {}
    for key, item in functions.items():
        keys_by_name.setdefault(item["name"], []).append(key)
    graph = {key: [] for key in functions}
    for key, item in functions.items():
        graph[key] = [target for target in item["calls"] if target in functions]

    summaries = {}
    for key in functions:
        summaries[key] = {
            "may_read": set(functions[key]["direct_global_reads"]),
            "may_write": set(functions[key]["direct_global_writes"]),
            "must_write": set(functions[key]["direct_global_writes"]),
        }
    limit = max(1, len(functions) * (len(globals_set) + 1) + 1)
    iterations = 0
    changed = True
    while changed and iterations < limit:
        changed = False
        iterations += 1
        name_summaries = {}
        for name, keys in keys_by_name.items():
            name_summaries[name] = [summaries[key] for key in keys]
        for key in functions:
            flow = _stmt(bodies.get(key, {}), globals_set, name_summaries)
            new_read = summaries[key]["may_read"] | flow["may_read"]
            new_write = summaries[key]["may_write"] | flow["may_write"]
            if new_read != summaries[key]["may_read"] or new_write != summaries[key]["may_write"]:
                summaries[key]["may_read"] = new_read
                summaries[key]["may_write"] = new_write
                changed = True

    output = {}
    for key, item in functions.items():
        flow = _stmt(bodies.get(key, {}), globals_set, {
            name: [summaries[target] for target in targets]
            for name, targets in keys_by_name.items()
        })
        reads = summaries[key]["may_read"] | flow["may_read"]
        writes = summaries[key]["may_write"] | flow["may_write"]
        if writes:
            side_effect = "writes_global_state"
        elif reads:
            side_effect = "reads_global_state"
        elif graph[key]:
            side_effect = "calls_project_functions"
        else:
            side_effect = "no_detected_global_side_effects"
        output[key] = {
            "may_read_globals": sorted(reads),
            "may_write_globals": sorted(writes),
            "must_write_globals_in_straight_line_flow": sorted(flow["must_write"]),
            "side_effect_class": side_effect,
            "control_flow": {
                "branch_count": flow["branches"],
                "loop_count": flow["loops"],
                "may_terminate_early": flow["terminates"],
            },
            "calls": graph[key],
        }

    components = _tarjan(graph)
    recursive = [component for component in components
                 if len(component) > 1 or (component and component[0] in graph.get(component[0], []))]
    recommendations = []
    for key, summary in output.items():
        if not summary["may_read_globals"] and not summary["may_write_globals"] and not summary["calls"]:
            recommendations.append({
                "function": key, "opportunity": "pure_function_optimization_candidate",
                "reason": "No project-global reads/writes or project-local calls were detected.",
                "transformation_applied": False,
            })
        elif summary["may_read_globals"] and not summary["may_write_globals"]:
            recommendations.append({
                "function": key, "opportunity": "read_only_state_access",
                "reason": "The function reads project-global state but no global writes were detected; preserve state dependencies when considering motion or caching.",
                "transformation_applied": False,
            })
    return {
        "ok": base["ok"] and not changed,
        "project_analysis": base,
        "functions": output,
        "call_graph": graph,
        "recursive_components": recursive,
        "global_state_propagation_iterations": iterations,
        "fixed_point_reached": not changed,
        "optimization_recommendations": recommendations,
        "optimization_applied": False,
        "limitations": base["limitations"] + [
            "Control-flow summaries are conservative AST-level may-effect summaries, not a full basic-block CFG or path-sensitive proof.",
            "must-write summaries are limited to straight-line and explicit two-branch intersections.",
            "Pointer, alias, volatile, atomic, I/O, allocation, exception/signal, concurrency and external side effects are not fully modelled.",
            "Optimization recommendations are advisory; no source or TAC transformation is performed.",
        ],
    }
