"""Stage 3.24: bounded SCCP, memory-aware GVN/PRE and verified TAC motion."""
from __future__ import annotations
import ast, operator, re
from collections import defaultdict
from compiler.tac_optimizer import build_basic_blocks, ASSIGN, IDENT, COND_BRANCH
from diagnosis.licm_transform import transform_licm
from compiler.tac_vm import compare_tac
UNDEF="UNDEF"; OVER="OVERDEFINED"
OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.floordiv,ast.Mod:operator.mod,ast.BitAnd:operator.and_,ast.BitOr:operator.or_,ast.BitXor:operator.xor,ast.LShift:operator.lshift,ast.RShift:operator.rshift,ast.Eq:operator.eq,ast.NotEq:operator.ne,ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge}
def _eval(expr,env):
 try:
  tree=ast.parse(expr.strip(),mode="eval")
  def w(n):
   if isinstance(n,ast.Expression):return w(n.body)
   if isinstance(n,ast.Constant) and isinstance(n.value,(int,bool)):return n.value
   if isinstance(n,ast.Name):
    v=env.get(n.id,UNDEF);return v if isinstance(v,(int,bool)) else None
   if isinstance(n,ast.UnaryOp):
    x=w(n.operand)
    if x is None:return None
    if isinstance(n.op,ast.USub):return -x
    if isinstance(n.op,ast.UAdd):return +x
    if isinstance(n.op,ast.Not):return int(not x)
    if isinstance(n.op,ast.Invert):return ~x
   if isinstance(n,ast.BinOp) and type(n.op) in OPS:
    a,b=w(n.left),w(n.right)
    if a is None or b is None:return None
    try:return OPS[type(n.op)](a,b)
    except (ArithmeticError,ValueError,TypeError):return None
   if isinstance(n,ast.Compare) and len(n.ops)==1 and type(n.ops[0]) in OPS:
    a,b=w(n.left),w(n.comparators[0])
    if a is not None and b is not None:return int(OPS[type(n.ops[0])](a,b))
   return None
  return w(tree)
 except (SyntaxError,ValueError,TypeError):return None
def _meet(states):
 if not states:return {}
 keys=set.intersection(*(set(s) for s in states));out={}
 for k in keys:
  vals=[s[k] for s in states]
  if all(v==vals[0] for v in vals) and vals[0]!=UNDEF:out[k]=vals[0]
  elif any(v==OVER for v in vals) or len(set(vals))>1:out[k]=OVER
 return out
def _transfer(block,state):
 env=dict(state)
 for raw in block.instructions:
  m=ASSIGN.match(raw.strip())
  if not m:continue
  lhs,rhs=m.groups()
  if rhs.startswith("call ") or "[" in rhs or "*" in rhs or "&" in rhs:env[lhs]=OVER;continue
  value=_eval(rhs,env)
  if value is not None:env[lhs]=value
  elif any(env.get(x,UNDEF)==UNDEF for x in IDENT.findall(rhs)):env[lhs]=UNDEF
  else:env[lhs]=OVER
 return env
def sparse_conditional_constant_propagation(tac):
 blocks=build_basic_blocks(tac.splitlines());by={b.name:b for b in blocks};entries={};preds=defaultdict(set)
 for b in blocks:
  entries.setdefault(b.function_name,b.name)
  for s in b.successors:
   if s in by:preds[s].add(b.name)
 executable=set(entries.values());edges=set();ins={b.name:{} for b in blocks};outs={b.name:{} for b in blocks};changed=True;rounds=0
 while changed and rounds<max(8,len(blocks)*8):
  changed=False;rounds+=1
  for b in blocks:
   n=b.name
   if n not in executable:continue
   incoming=[outs[p] for p in preds[n] if (p,n) in edges];state={} if n in entries.values() else _meet(incoming)
   if state!=ins[n]:ins[n]=state;changed=True
   out=_transfer(b,state)
   if out!=outs[n]:outs[n]=out;changed=True
   succs=list(b.successors);term=b.instructions[-1].strip() if b.instructions else "";br=COND_BRANCH.match(term)
   if br:
    kind,cond,target=br.groups();v=_eval(cond,out)
    if v is not None:
     take=bool(v) if kind=="if" else not bool(v);succs=[target] if take else [s for s in succs if s!=target]
   for s in succs:
    if s in by and (n,s) not in edges:edges.add((n,s));executable.add(s);changed=True
 return {"executable_blocks":sorted(executable),"executable_edges":[list(e) for e in sorted(edges)],"block_facts":{b.name:{"in":ins[b.name],"out":outs[b.name]} for b in blocks if b.name in executable},"iterations":rounds,"converged":not changed,"precision":"bounded scalar TAC lattice; unsupported expressions become overdefined"}
def _canonical(rhs,env):
 text=rhs.strip();m=re.fullmatch(r"(\w+)\s*([+*|&^])\s*(\w+)",text)
 if m:
  a,op,b=m.groups();a=env.get(a,a);b=env.get(b,b)
  if op in {"+","*","|","&","^"}:a,b=sorted((str(a),str(b)))
  return (op,a,b)
 if re.fullmatch(r"[A-Za-z_]\w*|\d+",text):return ("value",env.get(text,text))
 return None
def memory_aware_gvn(tac):
 blocks=build_basic_blocks(tac.splitlines());all_items=[];reports={}
 for b in blocks:
  values={};names={};epoch=0;items=[]
  for line in b.instructions:
   line=line.strip();m=ASSIGN.match(line)
   if not m:
    if "call " in line or "[" in line or "*" in line or "&" in line:epoch+=1
    continue
   lhs,rhs=m.groups()
   if rhs.startswith("call ") or "[" in rhs or "*" in rhs or "&" in rhs:epoch+=1
   key=_canonical(rhs,names)
   if key is not None:
    scoped=(epoch,key)
    if scoped in values:items.append({"block":b.name,"instruction":line,"equivalent_to":values[scoped],"memory_epoch":epoch})
    else:values[scoped]=line
    names[lhs]=key
   else:names.pop(lhs,None)
   if lhs.startswith(("g_","global_")):epoch+=1
  reports[b.name]=items;all_items.extend(items)
 return {"redundant_computations":all_items,"count":len(all_items),"per_block":reports,"memory_model":"block-local epoch; calls and indirect-memory syntax invalidate value numbers","automatic_rewrites_applied":False}
def partial_redundancy_candidates(tac):
 blocks=build_basic_blocks(tac.splitlines());preds=defaultdict(set)
 for b in blocks:
  for s in b.successors:preds[s].add(b.name)
 sites=defaultdict(set)
 for b in blocks:
  for line in b.instructions:
   m=ASSIGN.match(line.strip())
   if m:
    key=_canonical(m.group(2),{})
    if key is not None:sites[key].add(b.name)
 out=[]
 for expr,where in sites.items():
  for b in blocks:
   ps=preds[b.name]
   if len(ps)>=2 and b.name not in where and len(where&ps)==1:
    out.append({"join_block":b.name,"expression_key":list(expr),"predecessor_blocks":sorted(ps),"anticipated_on_predecessor_subset":sorted(where&ps),"transformation_applied":False,"reason":"Edge splitting and dominance proof are required before insertion."})
 return out
def analyze_advanced_tac(tac):
 s=sparse_conditional_constant_propagation(tac);g=memory_aware_gvn(tac);p=partial_redundancy_candidates(tac)
 return {"ok":s["converged"],"sccp":s,"gvn":g,"pre_candidates":p,"cross_block_motion":{"candidates":[],"note":"Verified LICM path is exposed separately."},"source_modified":False}
def verify_cross_block_motion(tac,*,target_abi="lp64"):
 result=transform_licm(tac);candidate=result.get("transformed_tac",tac)
 if not isinstance(candidate,str):candidate=tac
 comparison=compare_tac(tac,candidate,target_abi=target_abi)
 return {"validated":comparison.passed,"changed":candidate!=tac,"original_tac":tac,"candidate_tac":candidate,"comparisons":comparison.comparisons,"cases":[{"args":list(c.args),"equal":c.equal,"reason":c.reason} for c in comparison.cases],"validation":"raw TAC vs LICM candidate using repository TAC VM","claim_scope":"Bounded TAC VM cases only; not a universal semantic-equivalence proof."}
