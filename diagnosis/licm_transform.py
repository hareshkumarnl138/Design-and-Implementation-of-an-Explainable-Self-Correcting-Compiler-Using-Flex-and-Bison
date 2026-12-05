"""Stage 3.22: conservative alias analysis and executable TAC LICM.

The pass only hoists pure scalar assignments from a natural loop when every
operand is loop-invariant and the loop has no memory/unknown side effects.
It creates a dedicated preheader immediately before the loop header and
redirects outside branches. Unsupported or ambiguous CFG shapes are unchanged.
"""
from __future__ import annotations
import re
from collections import defaultdict
from compiler.tac_optimizer import build_basic_blocks, ASSIGN, IDENT, LABEL, GOTO, COND_BRANCH

CALL = re.compile(r"\\bcall\\s+([A-Za-z_]\\w*)")
MEMORY = re.compile(r"\\[[^\\]]*\\]|&\\s*[A-Za-z_]\\w*|\\*\\s*[A-Za-z_]\\w*")
PURE = re.compile(r"^[\\w\\s.+*/%|^<>!=()-]+$")
TEMP = re.compile(r"^t\\d+$")
TARGET = re.compile(r"\\bgoto\\s+(L[\\w]*)")

def alias_classify(tac: str) -> dict:
    """Classify the bounded TAC memory model; unknown operations may alias anything."""
    objects=set(); escaped=set(); accesses=[]; active=None
    for raw in tac.splitlines():
        line=raw.strip()
        if line.startswith("function "): active=line[9:].rstrip(":").strip(); continue
        if line.startswith("end function"): active=None; continue
        if line.startswith("# declare "):
            name=line.split()[-1]; objects.add(name)
        if active is not None and MEMORY.search(line):
            escaped.update(IDENT.findall(line))
            accesses.append({"function":active,"instruction":line,
                "alias_set":"unknown","may_alias_all":True})
        if CALL.search(line):
            accesses.append({"function":active,"instruction":line,
                "alias_set":"unknown","may_alias_all":True})
    return {"objects":sorted(objects),"escaped_names":sorted(escaped),
        "accesses":accesses,"unknown_alias_present":bool(accesses),
        "precision":"bounded identifier/indirection scan; not points-to analysis"}

def _natural_loops(blocks):
    grouped=defaultdict(list)
    for b in blocks: grouped[b.function_name].append(b)
    found=[]
    for fn,items in grouped.items():
        names={b.name for b in items}; pred={n:set() for n in names}
        for b in items:
            for s in b.successors:
                if s in pred: pred[s].add(b.name)
        entries={n for n in names if not pred[n]}
        dom={n:({n} if n in entries else set(names)) for n in names}
        changed=True
        while changed:
            changed=False
            for n in names-entries:
                ps=pred[n]; common=set.intersection(*(dom[p] for p in ps)) if ps else set()
                new={n}|common
                if new!=dom[n]: dom[n]=new; changed=True
        by={b.name:b for b in items}
        for tail in items:
            for head in tail.successors:
                if head not in dom.get(tail.name,set()): continue
                nodes={head,tail.name}; work=[tail.name]
                while work:
                    cur=work.pop()
                    for p in pred[cur]:
                        if p not in nodes: nodes.add(p); work.append(p)
                outside=set().union(*(pred[n] for n in nodes))-nodes
                found.append({"function":fn,"header":head,"tail":tail.name,
                    "nodes":nodes,"outside":outside,"pred":pred,"by":by})
    return found

def transform_licm(tac: str) -> dict:
    lines=tac.splitlines()
    blocks=build_basic_blocks(lines)
    alias=alias_classify(tac)
    loops=_natural_loops(blocks)
    report=[]; transformations=[]
    # Work from a single, innermost loop candidate per function. Rebuild CFG after
    # each transformation on a subsequent invocation to avoid stale block indices.
    chosen=set()
    for loop in loops:
        fn,head=loop["function"],loop["header"]
        if fn in chosen: continue
        body=[(b.name,line.strip()) for b in loop["by"].values()
              if b.name in loop["nodes"] for line in b.instructions]
        writes=set(); has_effect=False
        for _,line in body:
            m=ASSIGN.match(line)
            if m: writes.add(m.group(1))
            if CALL.search(line) or MEMORY.search(line): has_effect=True
        candidates=[]
        if not has_effect:
            for block,line in body:
                m=ASSIGN.match(line)
                if not m: continue
                target,rhs=m.groups()
                deps=set(IDENT.findall(rhs))
                pure=bool(PURE.fullmatch(rhs)) and not any(x in rhs for x in ("call ","[","]","&","\\\"","'"))
                invariant=not (deps & writes) and target not in writes - {target}
                # Temporary result is required so a source-visible variable's
                # lifetime/observable store is never moved across loop entry.
                if pure and invariant and TEMP.fullmatch(target):
                    candidates.append((block,line,target,rhs,sorted(deps)))
        loop_report={"function":fn,"header":head,"blocks":sorted(loop["nodes"]),
            "loop_writes":sorted(writes),"unknown_memory_effect":has_effect,
            "candidates":[{"instruction":x[1],"dependencies":x[4]} for x in candidates],
            "preheader_created":False}
        if candidates:
            header=loop["by"][head]
            label_index=next((i for i,x in enumerate(lines)
                if x.strip()==head+":"),None)
            if label_index is not None:
                pre=f"L_licm_{re.sub('[^A-Za-z0-9_]','_',fn)}_{len(transformations)+1}"
                moved={x[1] for x in candidates}
                # Remove moved assignments from original positions.
                out=[]
                for raw in lines:
                    if raw.strip() in moved and raw.strip() not in out: continue
                    out.append(raw)
                # Locate header after removal, insert preheader immediately before it.
                hi=next(i for i,x in enumerate(out) if x.strip()==head+":")
                pre_lines=[pre+":"]+[x[1] for x in candidates]+[f"goto {head}"]
                out[hi:hi]=pre_lines
                # Redirect only edges from outside the natural loop. The new
                # preheader is also reached by ordinary fallthrough.
                for i,raw in enumerate(out):
                    stripped=raw.strip()
                    if stripped.startswith(("function ","end function")): continue
                    owner=None
                    for b in blocks:
                        if b.function_name==fn and b.name in loop["outside"]:
                            if stripped in [v.strip() for v in b.instructions]: owner=b.name; break
                    if owner:
                        out[i]=TARGET.sub(lambda m:m.group(0).replace(m.group(1),pre),raw)
                lines=out; chosen.add(fn); loop_report["preheader_created"]=True
                loop_report["preheader"]=pre
                loop_report["hoisted_instructions"]=[x[1] for x in candidates]
                transformations.append({"function":fn,"header":head,"preheader":pre,
                    "moved_count":len(candidates)})
        report.append(loop_report)
    transformed="\\n".join(lines)+("\\n" if tac.endswith("\\n") else "")
    return {"tac":transformed,"alias_analysis":alias,"loops":report,
        "transformations":transformations,"transformation_count":len(transformations),
        "transformed":transformed!=tac,
        "limitations":["Alias classification is conservative and is not a complete points-to analysis.",
          "Only pure scalar temporary assignments in loops with no calls or memory operations are hoisted.",
          "One eligible loop per function is transformed per pass; ambiguous or unsupported CFGs are left unchanged.",
          "Differential agreement on supplied tests is not a proof for all C inputs."]}
