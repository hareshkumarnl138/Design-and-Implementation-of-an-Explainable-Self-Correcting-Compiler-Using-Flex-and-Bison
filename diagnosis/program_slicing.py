"""Stage 3.18 conservative AST slicing and optimization validation."""
from __future__ import annotations
from pathlib import Path
import subprocess
from diagnosis.interprocedural_analysis import _parse, _function_nodes
from diagnosis.project_analysis import _children, _walk, _loc
from diagnosis.whole_program_semantics import analyze_whole_program_semantics

def _statements(node):
    if not isinstance(node, dict): return
    kind=node.get("kind")
    if kind in {"block","translation_unit"}:
        for child in _children(node): yield from _statements(child)
    elif kind in {"if","while","for","do_while"}:
        yield node
        for child in _children(node):
            if child.get("kind") in {"block","if","while","for","do_while"}: yield from _statements(child)
    elif kind in {"declaration","expression_statement","return","break","continue"}: yield node

def _effects(stmt):
    defs,uses,calls=set(),set(),[]
    for node in _walk(stmt):
        kind=node.get("kind"); children=_children(node)
        if kind=="call":
            callee=children[0] if children else {}
            if callee.get("kind")=="identifier": calls.append(callee.get("text",""))
        if kind=="declarator":
            if node.get("text"): defs.add(node["text"])
            for child in children:
                uses.update(x["text"] for x in _walk(child) if x.get("kind")=="identifier" and x.get("text"))
        elif kind=="assignment" and children:
            lhs=children[0]
            if lhs.get("kind")=="identifier" and lhs.get("text"):
                defs.add(lhs["text"])
                if node.get("text","=")!="=": uses.add(lhs["text"])
            else:
                uses.update(x["text"] for x in _walk(lhs) if x.get("kind")=="identifier" and x.get("text"))
            for child in children[1:]:
                uses.update(x["text"] for x in _walk(child) if x.get("kind")=="identifier" and x.get("text"))
    # Conservative extra reads can only suppress dead-code warnings.
    uses.update(x["text"] for x in _walk(stmt) if x.get("kind")=="identifier" and x.get("text") and x["text"] not in defs)
    return defs,uses,calls

def _slice(path,fn,globals_set):
    statements=list(_statements(fn.get("body") or {})); records=[]; last={}; edges=[]; sinks=set()
    for i,stmt in enumerate(statements,1):
        line,col=_loc(stmt); defs,uses,calls=_effects(stmt)
        ident=f"{path}:{fn['name']}:{i}"
        records.append({"id":ident,"index":i,"kind":stmt.get("kind","unknown"),"line":line,"column":col,
                        "definitions":sorted(defs),"uses":sorted(uses),"calls":sorted(set(calls))})
        for name in sorted(uses):
            if name in last: edges.append({"from":last[name],"to":ident,"symbol":name,"kind":"data_dependency"})
        for name in defs: last[name]=ident
        if stmt.get("kind")=="return" or calls or defs.intersection(globals_set): sinks.add(ident)
    reverse={}
    for edge in edges: reverse.setdefault(edge["to"],set()).add(edge["from"])
    live=set(sinks); todo=list(sinks)
    while todo:
        for dep in reverse.get(todo.pop(),()):
            if dep not in live: live.add(dep); todo.append(dep)
    dead=[]
    for rec in records:
        local=set(rec["definitions"])-globals_set
        if local and rec["id"] not in live and not rec["calls"]:
            dead.append({"node_id":rec["id"],"line":rec["line"],"symbols":sorted(local),
                         "reason":"Definition does not reach a detected return, call, or global-state sink in this conservative slice.",
                         "automatic_removal":False})
    return {"statements":records,"data_dependency_edges":edges,"slice_sinks":sorted(sinks),
            "backward_slice":sorted(live),"dead_code_candidates":dead}

def analyze_program_slices(files, *, timeout=10.0):
    semantics=analyze_whole_program_semantics(files,timeout=timeout); parsed={}; failures=[]
    for path,source in sorted(files.items()):
        if not path.lower().endswith(".c"): continue
        tree,error=_parse(path,source,timeout)
        if tree is None: failures.append({"path":path,"diagnostic":error}); continue
        for fn in _function_nodes(tree,path): parsed[f"{path}:{fn['name']}"]=(path,fn)
    globals_set={n for s in semantics["functions"].values() for n in s["may_read_globals"]+s["may_write_globals"]}
    functions={}; calls=[]
    for key,(path,fn) in parsed.items():
        functions[key]=_slice(path,fn,globals_set)
        for target in semantics["functions"].get(key,{}).get("calls",[]):
            calls.append({"from_function":key,"to_function":target,"kind":"interprocedural_call_dependency"})
    return {"ok":semantics["ok"] and not failures,"functions":functions,"function_count":len(functions),
            "interprocedural_dependency_edges":calls,
            "data_dependency_edge_count":sum(len(x["data_dependency_edges"]) for x in functions.values()),
            "dead_code_candidates":[{"function":k,**d} for k,v in functions.items() for d in v["dead_code_candidates"]],
            "parse_failures":failures,"automatic_source_changes_applied":False,
            "limitations":["Def-use links use conservative source order, not CFG reaching-definitions; branches and loops can be imprecise.",
            "Identifier binding is name-based; shadowing, pointer aliases, arrays, structs, indirect calls and function pointers are not fully modelled.",
            "Dead-code findings are advisory; volatile, I/O, allocation, external and concurrency effects are not completely represented.",
            "Backward slices use detected returns, calls and project-global writes as observable sinks."]}

def validate_optimization_semantics(source_path, *, target_abi="lp64",native_compiler="gcc",timeout=30.0):
    root=Path(__file__).resolve().parents[1]; path=Path(source_path)
    if path.is_absolute() or ".." in path.parts: raise ValueError("source_path must be repository-relative.")
    if path.suffix!=".c" or not (root/path).is_file(): raise ValueError("source_path must be an existing repository .c fixture.")
    command=["python3","compiler_pipeline.py",path.as_posix(),"-O1","--target-abi",target_abi,
             "--native-validate","--native-compiler",native_compiler]
    result=subprocess.run(command,cwd=root,text=True,capture_output=True,timeout=timeout,check=False)
    return {"validated":result.returncode==0,"return_code":result.returncode,"command":command,
            "stdout":result.stdout[-4000:],"stderr":result.stderr[-4000:],
            "comparison":"native C vs raw TAC vs optimized TAC",
            "scope":"Selected fixture and supported scalar cases only; not a proof for all inputs."}
