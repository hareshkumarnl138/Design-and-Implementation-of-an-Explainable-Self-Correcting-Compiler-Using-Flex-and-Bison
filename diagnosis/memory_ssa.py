"""Stage 3.21: conservative Memory SSA and alias-aware dependence analysis."""
from __future__ import annotations
import re
from collections import defaultdict
from compiler.tac_optimizer import IDENT, DECLARATION, ASSIGN

CALL = re.compile(r"\bcall\s+([A-Za-z_]\w*)")
MEMORY_SYNTAX = re.compile(r"\[[^\]]*\]|&\s*[A-Za-z_]\w*|\*\s*[A-Za-z_]\w*")

def build_memory_ssa(tac: str) -> dict:
    globals_ = set()
    active = None
    functions = defaultdict(list)
    for raw in tac.splitlines():
        line = raw.strip()
        if line.startswith("function "):
            active = line[len("function "):].rstrip(":").strip()
            continue
        if line.startswith("end function"):
            active = None
            continue
        declaration = DECLARATION.match(line)
        if declaration and active is None:
            globals_.add(declaration.group(1))
        if active is not None and line and not line.endswith(":"):
            functions[active].append(line)

    result = {}
    for fn, lines in functions.items():
        versions = {name: 0 for name in sorted(globals_)}
        chains = {name: [{"version": 0, "definition": "entry", "uses": []}]
                  for name in sorted(globals_)}
        events = []
        unknown_version = 0
        unknown_chain = [{"version": 0, "definition": "entry", "reason": "initial"}]
        for index, line in enumerate(lines):
            call = CALL.search(line)
            uncertain = bool(MEMORY_SYNTAX.search(line)) or bool(call)
            match = ASSIGN.match(line)
            lhs = match.group(1) if match else None
            rhs = match.group(2) if match else line
            reads = sorted(set(IDENT.findall(rhs)) & globals_)
            writes = [lhs] if lhs in globals_ else []
            if uncertain:
                unknown_version += 1
                unknown_chain.append({"version": unknown_version, "definition": line,
                                      "reason": "call_or_indirect_memory_effect"})
            for name in reads:
                chains[name][-1]["uses"].append({"instruction": index, "text": line})
            for name in writes:
                versions[name] += 1
                chains[name].append({"version": versions[name], "definition": line, "uses": []})
            if reads or writes or uncertain:
                events.append({"instruction": index, "text": line, "reads": reads,
                    "writes": writes, "unknown_memory_clobber": uncertain,
                    "memory_versions_in": {n: versions[n] - (1 if n in writes else 0) for n in reads + writes},
                    "memory_versions_out": {n: versions[n] for n in writes},
                    "unknown_memory_version": unknown_version if uncertain else None})
        result[fn] = {"objects": sorted(globals_), "chains": chains,
            "unknown_memory_chain": unknown_chain, "events": events,
            "unknown_alias_effects_present": unknown_version > 0}
    return {"functions": result, "object_count": len(globals_),
        "memory_event_count": sum(len(x["events"]) for x in result.values()),
        "model": "per-function scalar-global Memory SSA with conservative unknown-memory clobbers",
        "complete_alias_analysis": False}

def analyze_memory_dependence(tac: str) -> dict:
    ssa = build_memory_ssa(tac)
    edges = []
    for fn, report in ssa["functions"].items():
        for obj, chain in report["chains"].items():
            for version in chain[1:]:
                for use in version["uses"]:
                    edges.append({"function": fn, "object": obj,
                        "definition": version["version"], "use_instruction": use["instruction"],
                        "kind": "memory_def_use"})
    return {"memory_ssa": ssa, "dependence_edges": edges,
        "dependence_edge_count": len(edges)}
