"""Stage 3.25 bounded interprocedural summaries, specialization and verified leaf inlining."""
from __future__ import annotations
import re
from collections import defaultdict
from compiler.tac_vm import compare_tac

FUNCTION=re.compile(r"^function\s+([A-Za-z_]\w*):$")
END=re.compile(r"^end function(?:\s+[A-Za-z_]\w*)?$")
PARAMETER=re.compile(r"^#\s*parameter\s+.+?\s+([A-Za-z_]\w*)$")
PARAM=re.compile(r"^param\s+(.+)$")
CALL=re.compile(r"^(?P<target>[A-Za-z_]\w*)\s*=\s*call\s+(?P<name>[A-Za-z_]\w*),\s*(?P<count>\d+)\s*$")
ASSIGN=re.compile(r"^([A-Za-z_]\w*)\s*=\s*(.+)$")
IDENT=re.compile(r"\b[A-Za-z_]\w*\b")
def _functions(tac):
    out={};current=None
    for line in tac.splitlines():
        s=line.strip()
        m=FUNCTION.match(s)
        if m: current=m.group(1);out[current]=[];continue
        if END.match(s):current=None;continue
        if current is not None:out[current].append(s)
    return out
def _summary(name,lines):
    params=[];reads=set();writes=set();calls=[];side=[]
    for line in lines:
        if not line:continue
        p=PARAMETER.match(line)
        if p:params.append(p.group(1));continue
        m=ASSIGN.match(line)
        if m:
            lhs,rhs=m.groups()
            if lhs.startswith(("g_","global_")):writes.add(lhs)
            reads.update(x for x in IDENT.findall(rhs) if x.startswith(("g_","global_")))
            c=re.search(r"\bcall\s+([A-Za-z_]\w*)",rhs)
            if c:calls.append(c.group(1))
            if "[" in rhs or "*" in rhs or "&" in rhs:side.append("indirect-memory")
        else:
            c=re.search(r"^call\s+([A-Za-z_]\w*)",line)
            if c:calls.append(c.group(1))
            if line.startswith(("printf","puts","putchar")) or "call " in line:side.append("call-or-io")
            if "[" in line or "*" in line or "&" in line:side.append("indirect-memory")
    return {"parameters":params,"direct_global_reads":sorted(reads),"direct_global_writes":sorted(writes),"calls":sorted(set(calls)),"side_effects":sorted(set(side))}
def analyze_interprocedural_optimization(tac):
    funcs=_functions(tac);direct={n:_summary(n,ls) for n,ls in funcs.items()}
    summaries={n:{"reads":set(v["direct_global_reads"]),"writes":set(v["direct_global_writes"]),"calls":v["calls"]} for n,v in direct.items()}
    changed=True;rounds=0;limit=max(1,len(funcs)*(sum(len(x["direct_global_reads"])+len(x["direct_global_writes"]) for x in direct.values())+1)+1)
    while changed and rounds<limit:
        changed=False;rounds+=1
        for name,s in summaries.items():
            for callee in s["calls"]:
                if callee not in summaries:continue
                for field in ("reads","writes"):
                    n=len(s[field]);s[field].update(summaries[callee][field]);changed|=len(s[field])!=n
    special=[];inline=[]
    for caller,lines in funcs.items():
        pending=[]
        for i,line in enumerate(lines):
            pm=PARAM.match(line)
            if pm:pending.append(pm.group(1));continue
            cm=CALL.match(line)
            if cm:
                target,callee,count=cm.groups();count=int(count)
                if callee in funcs and len(pending)>=count:
                    args=pending[-count:] if count else []
                    summary=direct[callee]
                    if len(args)==len(summary["parameters"]):
                        consts={p:a for p,a in zip(summary["parameters"],args) if re.fullmatch(r"[-+]?\d+(?:\.\d+)?",a.strip())}
                        if consts:special.append({"caller":caller,"callee":callee,"call_instruction":line,"constant_arguments":consts,"specialization_key":callee+"("+",".join(args)+")","transformation_applied":False})
                        eligible=_inlineable(funcs[callee],summary)
                        inline.append({"caller":caller,"callee":callee,"call_instruction":line,"eligible":eligible,"reason":"pure straight-line leaf with scalar return" if eligible else "callee uses unsupported control flow, memory, side effects or nested calls","transformation_applied":False})
                pending=[]
            elif line and not line.startswith("#"):pending=[]
    return {"ok":not changed,"functions":{n:{"direct":direct[n],"transitive_global_reads":sorted(summaries[n]["reads"]),"transitive_global_writes":sorted(summaries[n]["writes"])} for n in funcs},"fixed_point_iterations":rounds,"fixed_point_reached":not changed,"specialization_candidates":special,"function_inlining_candidates":inline,"source_modified":False,"limitations":["Only explicit scalar globals and direct calls are summarized.","Constant specialization is a candidate report; clones are not emitted.","Inlining supports only a bounded straight-line scalar TAC subset and is differentially checked before a candidate is returned.","Indirect calls, complete pointer aliasing, recursion transformations, ABI corner cases and full C semantics are outside this pass."]}
def _inlineable(lines,summary):
 if summary["side_effects"] or summary["calls"]:return False
 instructions=[x for x in lines if x and not x.startswith("#")]
 if not instructions or not instructions[-1].startswith("return "):return False
 return all(ASSIGN.match(x) for x in instructions[:-1]) and len(instructions)<=8
def inline_leaf_calls(tac,*,target_abi="lp64"):
    funcs=_functions(tac);output=[];current=None;pending=[];counter=0;changes=[];lines=tac.splitlines()
    # Keep original function boundaries and metadata; only replace supported call sites.
    for raw in lines:
        s=raw.strip()
        fm=FUNCTION.match(s)
        if fm:current=fm.group(1);pending=[];output.append(raw);continue
        if END.match(s):current=None;pending=[];output.append(raw);continue
        if current is None:output.append(raw);continue
        pm=PARAM.match(s)
        if pm:pending.append(pm.group(1));continue
        cm=CALL.match(s)
        if cm:
            target,callee,count=cm.groups();count=int(count);args=pending[-count:] if count else []
            if callee in funcs and len(args)==count and all(re.fullmatch(r"[A-Za-z_]\\w*|[-+]?\\d+(?:\\.\\d+)?", a.strip()) for a in args) and _inlineable(funcs[callee],_summary(callee,funcs[callee])):
                params=[PARAMETER.match(x).group(1) for x in funcs[callee] if PARAMETER.match(x)]
                if len(params)==count:
                    mapping=dict(zip(params,args));tempmap={}
                    body=[x for x in funcs[callee] if x and not x.startswith("#")]
                    for item in body[:-1]:
                        m=ASSIGN.match(item)
                        if not m:break
                        lhs,rhs=m.groups();counter+=1;new="__inl"+str(counter)+"_"+lhs;tempmap[lhs]=new
                        for old,newname in {**mapping,**tempmap}.items():rhs=re.sub(r"\b"+re.escape(old)+r"\b", newname,rhs)
                        output.append("    "+new+" = "+rhs)
                    ret=body[-1][len("return "):]
                    for old,newname in {**mapping,**tempmap}.items():ret=re.sub(r"\b"+re.escape(old)+r"\b","("+newname+")" if old in mapping else newname,ret)
                    output.append("    "+target+" = "+ret)
                    changes.append({"caller":current,"callee":callee,"call_instruction":s,"replacement":"; ".join(output[-(len(body)):]),"applied":True})
                    pending=[];continue
            # Unsupported calls are retained, including their argument setup.
            if count and len(pending)>=count:
                for arg in pending[-count:]:output.insert(len(output), "param "+arg)
                del pending[-count:]
            output.append(raw);pending=[];continue
        if pending:
            output.extend("param "+x for x in pending);pending=[]
        output.append(raw)
    candidate="\n".join(output)+"\n"
    try:
        report=compare_tac(tac,candidate,target_abi=target_abi)
        verified=report.passed
        cases=[{"args":list(c.args),"equal":c.equal,"reason":c.reason} for c in report.cases]
    except Exception as exc:
        verified=False;cases=[{"equal":False,"reason":str(exc)}]
    return {"candidate_tac":candidate if verified else tac,"changed":bool(changes) and verified,"verified":verified,"inline_sites":changes if verified else [],"comparisons":len(cases),"cases":cases,"claim_scope":"Only bounded TAC VM comparison cases; not a formal proof for all C programs."}
