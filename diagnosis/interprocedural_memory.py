"""Stage 3.23: bounded interprocedural points-to and Memory SSA analysis.

This deliberately models only address escapes visible in generated TAC and
unique project-local calls. Unknown calls/indirect operations conservatively
clobber the unknown memory partition. Code-motion results are proof-obligation
candidates, not automatic transformations.
"""
from __future__ import annotations
import re
from collections import defaultdict
from diagnosis.memory_ssa import CALL, MEMORY_SYNTAX
from compiler.tac_optimizer import ASSIGN, IDENT

ADDRESS = re.compile(r"&\s*([A-Za-z_]\w*)")
DEREF = re.compile(r"\*\s*([A-Za-z_]\w*)")
INDEX = re.compile(r"([A-Za-z_]\w*)\s*\[")
FUNCTION = re.compile(r"^function\s+([A-Za-z_]\w*)")
END = re.compile(r"^end function")
GLOBAL = re.compile(r"^# declare \w+\s+([A-Za-z_]\w*)")

def _split_functions(tac):
    functions={}; current=None
    for raw in tac.splitlines():
        line=raw.strip()
        m=FUNCTION.match(line)
        if m: current=m.group(1); functions.setdefault(current,[]); continue
        if END.match(line): current=None; continue
        if current is not None and line: functions[current].append(line)
    return functions

def analyze_project_memory(files: dict[str,str], tac_by_file: dict[str,str]) -> dict:
    globals_by_name=defaultdict(list)
    for path,tac in tac_by_file.items():
        for line in tac.splitlines():
            m=GLOBAL.match(line.strip())
            if m: globals_by_name[m.group(1)].append(path)
    all_functions={}
    for path,tac in tac_by_file.items():
        for fn,lines in _split_functions(tac).items():
            all_functions[f"{path}:{fn}"]={"path":path,"name":fn,"lines":lines}
    by_name=defaultdict(list)
    for key,item in all_functions.items(): by_name[item["name"]].append(key)
    points_to={key:defaultdict(set) for key in all_functions}
    escaped=set(); unknown_aliases=[]; direct={}
    for key,item in all_functions.items():
        lines=item["lines"]; pts=points_to[key]; reads=set(); writes=set(); calls=[]
        pointer_targets=defaultdict(set)
        for line in lines:
            match=ASSIGN.match(line)
            if match:
                lhs,rhs=match.groups()
                address=ADDRESS.search(rhs)
                if address:
                    target=address.group(1)
                    pointer_targets[lhs].add(target)
                    pts["escaped_objects"].add(target); escaped.add(target)
                elif re.fullmatch(r"[A-Za-z_]\\w*",rhs) and rhs in pointer_targets:
                    pointer_targets[lhs].update(pointer_targets[rhs])
            for m in ADDRESS.finditer(line):
                name=m.group(1); pts["escaped_objects"].add(name); escaped.add(name)
            for pattern in (DEREF,INDEX):
                for m in pattern.finditer(line):
                    name=m.group(1)
                    resolved=pointer_targets.get(name,set())
                    pts["indirect_targets"].update(resolved or {"*unknown*"})
                    if not resolved: unknown_aliases.append({"function":key,"instruction":line,"target":name})
            call=CALL.search(line)
            if call:
                targets=by_name.get(call.group(1),[])
                calls.append(targets[0] if len(targets)==1 else None)
            match=ASSIGN.match(line)
            rhs=match.group(2) if match else line
            lhs=match.group(1) if match else ""
            reads.update(set(IDENT.findall(rhs)) & set(globals_by_name))
            if lhs in globals_by_name: writes.add(lhs)
        direct[key]={"reads":reads,"writes":writes,"calls":calls,"pointer_targets":pointer_targets}
    # Propagate global effects and escaped/indirect object sets to a fixed point.
    summaries={k:{"reads":set(v["reads"]),"writes":set(v["writes"]),
                  "escaped":set(points_to[k]["escaped_objects"]),
                  "indirect":set(points_to[k]["indirect_targets"])} for k,v in direct.items()}
    changed=True; iterations=0; limit=max(1,len(summaries)*(len(globals_by_name)+1)+1)
    while changed and iterations<limit:
        changed=False;iterations+=1
        for key,v in direct.items():
            s=summaries[key]
            for callee in v["calls"]:
                if callee is None:
                    before=(len(s["reads"]),len(s["writes"]))
                    s["reads"].update(globals_by_name);s["writes"].update(globals_by_name)
                    s["indirect"].add("*unknown*")
                    changed |= before!=(len(s["reads"]),len(s["writes"]))
                    continue
                other=summaries[callee]
                for field in ("reads","writes","escaped","indirect"):
                    n=len(s[field]);s[field].update(other[field]);changed |= len(s[field])!=n
    # Interprocedural memory SSA event stream: each function starts at entry;
    # project call events import callee effects as a single conservative event.
    reports={}
    for key,item in all_functions.items():
        s=summaries[key]; versions={g:0 for g in globals_by_name}
        chains={g:[{"version":0,"definition":"entry","uses":[]}] for g in globals_by_name}
        unknown=0; events=[]
        for i,line in enumerate(item["lines"]):
            m=ASSIGN.match(line); lhs=m.group(1) if m else ""; rhs=m.group(2) if m else line
            reads=sorted(set(IDENT.findall(rhs)) & set(globals_by_name))
            writes=[lhs] if lhs in globals_by_name else []
            call=CALL.search(line); indirect=bool(MEMORY_SYNTAX.search(line))
            call_targets=by_name.get(call.group(1),[]) if call else []
            if call:
                if len(call_targets)==1:
                    cs=summaries[call_targets[0]]
                    reads=sorted(set(reads)|cs["reads"]);writes=sorted(set(writes)|cs["writes"])
                    indirect |= bool(cs["escaped"] or cs["indirect"])
                else: indirect=True;reads=sorted(set(reads)|set(globals_by_name));writes=sorted(set(writes)|set(globals_by_name))
            for name in reads:
                chains[name][-1]["uses"].append({"instruction":i,"text":line})
            incoming={n:versions[n] for n in set(reads)|set(writes)}
            for name in writes:
                versions[name]+=1;chains[name].append({"version":versions[name],"definition":line,"uses":[]})
            if indirect:
                unknown+=1
            if reads or writes or indirect:
                events.append({"instruction":i,"text":line,"reads":reads,"writes":writes,
                    "memory_in":incoming,"memory_out":{n:versions[n] for n in writes},
                    "unknown_memory_version":unknown if indirect else None,
                    "call_targets":call_targets})
        reports[key]={"memory_ssa":chains,"events":events,"unknown_memory_clobbers":unknown,
            "transitive_effects":{"reads":sorted(s["reads"]),"writes":sorted(s["writes"])},
            "points_to":{"escaped_objects":sorted(s["escaped"]),"indirect_targets":sorted(s["indirect"]),"pointer_targets":{p:sorted(v) for p,v in direct[key]["pointer_targets"].items()}}}
    # Dependence-aware global code motion screening: only arithmetic temporaries
    # with no global/indirect dependencies become eligible advisory candidates.
    candidates=[]
    for key,item in all_functions.items():
        report=reports[key]; event_lines={e["text"] for e in report["events"]}
        for i,line in enumerate(item["lines"]):
            m=ASSIGN.match(line)
            if not m: continue
            target,rhs=m.groups()
            if not re.fullmatch(r"t\d+",target): continue
            if not re.fullmatch(r"[\w\s.+*/%|^<>!=()-]+",rhs): continue
            if set(IDENT.findall(rhs)) & set(globals_by_name): continue
            if any(CALL.search(x) or MEMORY_SYNTAX.search(x) for x in item["lines"][:i]): continue
            candidates.append({"function":key,"instruction":line,"instruction_index":i,
                "motion_class":"pure_scalar_candidate","memory_dependencies":[],
                "eligible_for_global_code_motion":True,
                "transformation_applied":False})
    return {"ok":not changed,"global_objects":sorted(globals_by_name),
        "function_count":len(all_functions),"functions":reports,
        "call_graph":{k:[c for c in v["calls"] if c] for k,v in direct.items()},
        "interprocedural_points_to":{"escaped_objects":sorted(escaped),
          "unknown_alias_operations":unknown_aliases,
          "precision":"bounded address-escape/indirection scan; not a complete points-to solver"},
        "global_code_motion_candidates":candidates,
        "candidate_count":len(candidates),"fixed_point_iterations":iterations,
        "fixed_point_reached":not changed,
        "limitations":["Per-function entry memory versions are not a linker-level unified memory graph.",
          "Points-to propagation handles direct address assignments and simple pointer copies only; arbitrary pointer arithmetic and alias joins are not solved.",
          "Unknown/external calls conservatively read and write all indexed globals.",
          "Heap, arrays/aggregates, function pointers, volatile/atomic, concurrency and external I/O are incomplete.",
          "Global code motion is screened and reported as proof obligations; this stage does not rewrite TAC.",
          "Differential agreement on bounded test cases is not a proof for all C programs."]}
