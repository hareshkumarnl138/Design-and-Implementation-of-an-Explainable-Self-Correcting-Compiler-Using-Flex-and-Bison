"""Stage 3.19: CFG path-sensitive SSA construction and proof-guided TAC DCE.

SSA is built over the compiler's existing TAC CFG. Phi nodes represent values
that differ across predecessor paths. Dead-code removal is restricted to unused
temporary assignments with side-effect-free scalar RHS expressions; the result
must pass raw-vs-transformed TAC differential execution before it is eligible.
"""
from __future__ import annotations
import re, subprocess
from collections import defaultdict
from pathlib import Path
from compiler.tac_optimizer import build_basic_blocks, ASSIGN, IDENT
from compiler.tac_vm import compare_tac
from diagnosis.repair import resolve_parser_path

LABEL=re.compile(r"^(L[\w]*):$"); TEMP=re.compile(r"^t\d+$")
PURE=re.compile(r"^[\w\s.+*/%|^<>!=()-]+$")

def _dominators(blocks):
 names={b.name for b in blocks}; preds={n:set() for n in names}
 for b in blocks:
  for s in b.successors:
   if s in preds:preds[s].add(b.name)
 entries={n for n in names if not preds[n]}
 if not entries and blocks:entries={blocks[0].name}
 dom={n:({n} if n in entries else set(names)) for n in names}; changed=True
 while changed:
  changed=False
  for n in names-entries:
   ps=preds[n]; common=set.intersection(*(dom[p] for p in ps)) if ps else set()
   value={n}|common
   if value!=dom[n]:dom[n]=value;changed=True
 idom={}
 for n in names-entries:
  strict=dom[n]-{n}
  parent=next((d for d in strict if all(d==o or d not in dom[o] for o in strict)),None)
  if parent is not None:idom[n]=parent
 children={n:[] for n in names}
 for n,p in idom.items():children[p].append(n)
 frontier={n:set() for n in names}
 for b in names:
  if len(preds[b])>=2:
   for p in preds[b]:
    runner=p
    while runner is not None and runner!=idom.get(b):
     frontier[runner].add(b);runner=idom.get(runner)
 return preds,entries,dom,idom,children,frontier

def _ssa_function(blocks):
 preds,entries,dom,idom,children,frontier=_dominators(blocks); by={b.name:b for b in blocks}
 defs=defaultdict(set)
 for b in blocks:
  for line in b.instructions:
   m=ASSIGN.match(line.strip())
   if m:defs[m.group(1)].add(b.name)
 phi={b.name:set() for b in blocks}
 for var,sites in defs.items():
  work=list(sites);seen=set()
  while work:
   n=work.pop()
   for y in frontier[n]:
    if y not in seen:
     seen.add(y);phi[y].add(var)
     if y not in sites:work.append(y)
 counters=defaultdict(int);stacks=defaultdict(list)
 for var in defs:stacks[var].append(var+"_0")
 rendered={b.name:[] for b in blocks};phi_inputs=[]
 def fresh(var):counters[var]+=1;return f"{var}_{counters[var]}"
 def current(var):return stacks[var][-1] if stacks[var] else var+"_undef"
 def rename(text):
  return IDENT.sub(lambda m:current(m.group(0)) if m.group(0) in defs else m.group(0),text)
 visited=set()
 def visit(n):
  if n in visited:return
  visited.add(n);pushed=defaultdict(int)
  for var in sorted(phi[n]):
   version=fresh(var);stacks[var].append(version);pushed[var]+=1
   rendered[n].append(f"{version} = phi(?)")
  for raw in by[n].instructions:
   line=raw.strip()
   if LABEL.match(line) or line.startswith(("function ","end function","#")) or not line:
    rendered[n].append(raw);continue
   m=ASSIGN.match(line)
   if m:
    target,rhs=m.groups();rhs=rename(rhs)
    version=fresh(target) if target in defs else target
    rendered[n].append(f"{version} = {rhs}")
    if target in defs:stacks[target].append(version);pushed[target]+=1
   else:rendered[n].append(rename(line))
  for succ in by[n].successors:
   if succ in by:
    for var in sorted(phi[succ]):
     phi_inputs.append({"block":succ,"variable":var,"predecessor":n,"version":current(var)})
  for child in sorted(children[n]):visit(child)
  for var,count in pushed.items():
   for _ in range(count):stacks[var].pop()
 for entry in sorted(entries):visit(entry)
 for b in blocks:
  if b.name not in visited:visit(b.name)
 return {"blocks":{n:{"predecessors":sorted(preds[n]),"dominators":sorted(dom[n]),
  "dominance_frontier":sorted(frontier[n]),"phi_variables":sorted(phi[n]),
  "ssa_instructions":rendered[n]} for n in by},
  "phi_nodes":[{"block":n,"variable":v,
  "result":next((x.split(" = ")[0] for x in rendered[n] if " = phi(?)" in x and x.startswith(v+"_")),v+"_?"),
  "incoming":[e for e in phi_inputs if e["block"]==n and e["variable"]==v]} for n in by for v in sorted(phi[n])],
  "path_edges":[{"from":b.name,"to":s} for b in blocks for s in b.successors],
  "dominance_frontier":{n:sorted(v) for n,v in frontier.items()}}

def build_ssa(text):
 blocks=build_basic_blocks(text.splitlines());groups=defaultdict(list)
 for b in blocks:groups[b.function_name].append(b)
 functions={name:_ssa_function(items) for name,items in groups.items()}
 return {"functions":functions,"function_count":len(functions),
  "phi_node_count":sum(len(v["phi_nodes"]) for v in functions.values()),
  "path_sensitive":True,"source_modified":False,
  "limitations":["SSA is built over supported TAC CFG instructions, not the full ISO C abstract machine.",
  "CFG predecessor distinctions and phi operands are modelled; relational/path-condition constraint solving is not implemented.",
  "Pointer aliasing, memory SSA, volatile/atomic accesses, exceptions and concurrency are outside this scalar TAC model."]}

def eliminate_proven_dead_tac(text):
 """Remove only unused, pure temporary assignments; return audit evidence."""
 blocks=build_basic_blocks(text.splitlines()); ssa=build_ssa(text); candidates=[]
 # Map TAC instruction occurrence to line index in original text.
 lines=text.splitlines(keepends=True); cursor=0; removals=set()
 for b in blocks:
  for instruction in b.instructions:
   target_line=instruction.strip()
   while cursor<len(lines) and lines[cursor].strip()!=target_line:cursor+=1
   if cursor>=len(lines):continue
   idx=cursor;cursor+=1;m=ASSIGN.match(target_line)
   if not m or not TEMP.fullmatch(m.group(1)):continue
   target,rhs=m.groups()
   pure=bool(PURE.fullmatch(rhs)) and not any(x in rhs for x in ("call ","[","]","&","\"","'"))
   later="".join(lines[idx+1:])
   if pure and not re.search(r"\b"+re.escape(target)+r"\b",later):
    removals.add(idx);candidates.append({"line":idx+1,"instruction":target_line,
      "reason":"Temporary has no later use and its RHS is a pure scalar expression.","removed":True})
 output="".join(line for i,line in enumerate(lines) if i not in removals)
 return output,{"candidates":candidates,"removed_count":len(candidates),
  "proof_scope":"Conservative TAC-level unused-temporary proof; not a general C observational-equivalence theorem.",
  "ssa_phi_node_count":ssa["phi_node_count"]}

def analyze_source_ssa(source, *, timeout=10.0):
 parser=resolve_parser_path()
 if not parser.is_file():raise RuntimeError("Compiler executable not found; run make first.")
 result=subprocess.run([str(parser.resolve()),"--tac","-"],input=source,text=True,
  capture_output=True,cwd=Path(__file__).resolve().parents[1],timeout=timeout,check=False)
 if result.returncode:raise ValueError(result.stderr.strip() or result.stdout.strip())
 report=build_ssa(result.stdout);transformed,audit=eliminate_proven_dead_tac(result.stdout)
 return {"ssa":report,"dead_code_audit":audit,"original_tac":result.stdout,
  "candidate_tac":transformed,"automatic_source_changes_applied":False}

def validate_ssa_optimization(source, *, target_abi="lp64", timeout=20.0):
 path=Path(source)
 if path.is_absolute() or ".." in path.parts or path.suffix!=".c":raise ValueError("source must be a safe repository-relative .c path")
 root=Path(__file__).resolve().parents[1];full=root/path
 if not full.is_file():raise ValueError("source fixture does not exist")
 parser=resolve_parser_path()
 result=subprocess.run([str(parser.resolve()),"--tac",str(full)],cwd=root,text=True,
  capture_output=True,timeout=timeout,check=False)
 if result.returncode:raise RuntimeError(result.stderr or result.stdout)
 raw=result.stdout;transformed,audit=eliminate_proven_dead_tac(raw)
 comparison=compare_tac(raw,transformed,target_abi=target_abi)
 return {"validated":comparison.passed,"comparisons":comparison.comparisons,
  "dead_code_audit":audit,"validation":"raw TAC vs SSA-guided dead-assignment-eliminated TAC",
  "cases":[{"args":list(c.args),"equal":c.equal,"reason":c.reason} for c in comparison.cases]}
