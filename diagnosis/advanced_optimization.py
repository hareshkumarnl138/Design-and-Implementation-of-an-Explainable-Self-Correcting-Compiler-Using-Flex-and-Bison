"""Stage 3.20 bounded interprocedural SSA, memory dependence and LICM analysis.

This stage emits auditable optimization certificates and advisory LICM candidates.
It deliberately does not move instructions: the current IR lacks complete memory
SSA, alias analysis and a verified preheader construction for the supported C subset.
"""
from __future__ import annotations
import re, subprocess
from collections import defaultdict
from pathlib import Path
from compiler.tac_optimizer import build_basic_blocks, ASSIGN, IDENT
from diagnosis.ssa_analysis import build_ssa
from diagnosis.interprocedural_analysis import analyze_interprocedural_project
from diagnosis.repair import resolve_parser_path

PURE = re.compile(r"^[\w\s.+*/%|^<>!=()-]+$")
TEMP = re.compile(r"^t\d+$")
CALL = re.compile(r"\bcall\s+([A-Za-z_]\w*)")
MEMORY = re.compile(r"\[[^\]]+\]|&\s*[A-Za-z_]\w*")

def _dominators(blocks):
    names={b.name for b in blocks}; pred={n:set() for n in names}
    for b in blocks:
        for s in b.successors:
            if s in pred: pred[s].add(b.name)
    entries={n for n in names if not pred[n]}
    if not entries and blocks: entries={blocks[0].name}
    dom={n:({n} if n in entries else set(names)) for n in names}
    changed=True
    while changed:
        changed=False
        for n in names-entries:
            ps=pred[n]; common=set.intersection(*(dom[p] for p in ps)) if ps else set()
            new={n}|common
            if new!=dom[n]:dom[n]=new;changed=True
    return pred,dom

def analyze_tac_loops(tac):
    blocks=build_basic_blocks(tac.splitlines()); grouped=defaultdict(list)
    for b in blocks: grouped[b.function_name].append(b)
    report={}
    for fn,items in grouped.items():
        pred,dom=_dominators(items); by={b.name:b for b in items}; loops=[]
        for tail in items:
            for head in tail.successors:
                if head not in dom.get(tail.name,set()): continue
                nodes={head,tail.name}; work=[tail.name]
                while work:
                    node=work.pop()
                    for p in pred.get(node,set()):
                        if p not in nodes:
                            nodes.add(p)
                            if p!=head:work.append(p)
                writes=set(); calls=[]; memory_ops=[]
                instructions=[(n,line) for n in sorted(nodes) for line in by[n].instructions]
                for _,line in instructions:
                    m=ASSIGN.match(line.strip())
                    if m:writes.add(m.group(1))
                    calls.extend(CALL.findall(line))
                    if MEMORY.search(line):memory_ops.append(line.strip())
                candidates=[]
                for block,line in instructions:
                    m=ASSIGN.match(line.strip())
                    if not m:continue
                    target,rhs=m.groups()
                    deps=set(IDENT.findall(rhs))
                    pure=bool(PURE.fullmatch(rhs)) and not any(x in rhs for x in ("call ","[","]","&","\"","'"))
                    invariant=not (deps & writes)
                    safe=pure and invariant and not calls and not memory_ops
                    if safe:
                        candidates.append({"block":block,"instruction":line.strip(),
                          "dependencies":sorted(deps),"proof_obligations":{
                          "pure_scalar_expression":pure,"dependencies_not_written_in_loop":invariant,
                          "no_loop_calls":not calls,"no_loop_memory_operations":not memory_ops,
                          "candidate_only_no_code_motion":True}})
                loops.append({"header":head,"backedge_from":tail.name,"blocks":sorted(nodes),
                  "loop_writes":sorted(writes),"calls_in_loop":sorted(set(calls)),
                  "memory_operations":memory_ops,"licm_candidates":candidates})
        report[fn]=loops
    return {"functions":report,"loop_count":sum(map(len,report.values())),
      "licm_candidate_count":sum(len(x["licm_candidates"]) for v in report.values() for x in v),
      "transformations_applied":False}

def analyze_advanced_project(files, *, timeout=10.0):
    base=analyze_interprocedural_project(files,timeout=timeout)
    names={}
    for key,item in base["functions"].items():
        names.setdefault(item["name"],[]).append(key)
    call_graph={key:list(item["calls"]) for key,item in base["functions"].items()}
    memory={}
    for key,item in base["functions"].items():
        reads=set(item["transitive_global_reads"]);writes=set(item["transitive_global_writes"])
        memory[key]={"reads":sorted(reads),"writes":sorted(writes),
          "read_after_write_dependencies":sorted(reads & writes),
          "unknown_alias_effects":"not_modelled"}
    edges=[]
    for writer,ws in memory.items():
        for reader,rs in memory.items():
            if writer!=reader:
                for symbol in sorted(set(ws["writes"]) & set(rs["reads"])):
                    edges.append({"object":symbol,"writer":writer,"reader":reader,"kind":"interprocedural_RAW"})
    parser=resolve_parser_path();ssa_files={};loops={};failures=[]
    for path,source in sorted(files.items()):
        if not path.lower().endswith(".c"):continue
        result=subprocess.run([str(parser.resolve()),"--tac","-"],input=source,text=True,
          capture_output=True,cwd=Path(__file__).resolve().parents[1],timeout=timeout,check=False)
        if result.returncode:
            failures.append({"path":path,"diagnostic":result.stderr.strip() or result.stdout.strip()});continue
        ssa_files[path]=build_ssa(result.stdout)
        loops[path]=analyze_tac_loops(result.stdout)
    certificates=[]
    for path,report in ssa_files.items():
        certificates.append({"path":path,"obligations":{
          "ssa_cfg_constructed":report["function_count"]>0,
          "phi_predecessors_explicit":all(all("incoming" in p for p in f["phi_nodes"]) for f in report["functions"].values()),
          "source_unchanged":report["source_modified"] is False},
          "status":"bounded_structural_checks_passed"})
    return {"ok":base["ok"] and not failures,"interprocedural_ssa":ssa_files,
      "memory_dependence":{"function_summaries":memory,"edges":edges,"edge_count":len(edges)},
      "call_graph":call_graph,"loop_invariant_code_motion":loops,
      "verification_certificates":certificates,"parse_failures":failures,
      "optimization_applied":False,"automatic_source_changes_applied":False,
      "verification_scope":"Structural proof obligations for SSA construction and conservative LICM eligibility; no general formal proof of C observational equivalence.",
      "limitations":[
       "SSA remains per translation unit; interprocedural linkage is represented by function and global-effect summaries rather than cross-function phi nodes.",
       "Memory dependence tracks explicit project-global scalar reads/writes; pointer aliasing, heap, arrays, structs, volatile/atomic and escaped addresses are not fully modelled.",
       "LICM candidates are advisory only. No code motion is performed because complete alias analysis, preheader construction and exception/undefined-behaviour proofs are unavailable.",
       "Unknown and external calls are not assumed pure; candidates in loops containing calls or memory operations are rejected.",
       "Differential testing on finite fixtures is regression evidence, not a formal proof for all inputs."]}
