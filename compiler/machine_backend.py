"""Stage 3.28 bounded x86-64 System V MIR, linear-scan allocation and native assembly."""
from __future__ import annotations
import argparse,re
from dataclasses import dataclass,field
from pathlib import Path
FUNC=re.compile(r"^function\s+([A-Za-z_]\w*):$")
PARAM=re.compile(r"^#\s*parameter\s+(.+?)\s+([A-Za-z_]\w*)$")
ASSIGN=re.compile(r"^([A-Za-z_]\w*)\s*=\s*(.+)$")
BIN=re.compile(r"^([A-Za-z_]\w*|-?\d+)\s*(\+|-|\*|/|%|&|\||\^|<<|>>)\s*([A-Za-z_]\w*|-?\d+)$")
BRANCH=re.compile(r"^(if|ifFalse)\s+(.+?)\s+goto\s+(L\w*)$")
GOTO=re.compile(r"^goto\s+(L\w*)$")
LABEL=re.compile(r"^(L\w*):$")
REGS=("r10","r11")
ARG_REGS=("edi","esi","edx","ecx","r8d","r9d")
@dataclass
class MIR:
 op:str;dst:str|None=None;left:str|None=None;right:str|None=None;label:str|None=None
@dataclass
class MachineFunction:
 name:str;params:list[str]=field(default_factory=list);instructions:list[MIR]=field(default_factory=list)
@dataclass
class Allocation:
 locations:dict[str,str];spills:dict[str,int];frame_size:int;intervals:dict[str,tuple[int,int]]
class CodegenError(ValueError):pass

def lower_tac_to_mir(tac):
 functions=[];cur=None
 for raw in tac.splitlines():
  line=raw.strip()
  if not line:continue
  fm=FUNC.match(line)
  if fm:cur=MachineFunction(fm.group(1));functions.append(cur);continue
  if line.startswith("end function"):cur=None;continue
  if cur is None or line.startswith("#"): 
   if cur is not None:
    pm=PARAM.match(line)
    if pm:
     typ,name=pm.groups()
     if "*" in typ or "[" in typ or not re.search(r"\b(int|char|short|long|bool|_Bool)\b",typ):raise CodegenError(f"unsupported parameter type: {typ}")
     cur.params.append(name)
   continue
  if len(cur.params)>6:raise CodegenError("at most six integer parameters are supported")
  m=LABEL.match(line)
  if m:cur.instructions.append(MIR("label",label=m.group(1)));continue
  m=GOTO.match(line)
  if m:cur.instructions.append(MIR("jump",label=m.group(1)));continue
  m=BRANCH.match(line)
  if m:
   k,c,l=m.groups()
   if not re.fullmatch(r"[A-Za-z_]\w*|-?\d+",c):raise CodegenError(f"unsupported branch condition: {c}")
   cur.instructions.append(MIR("branch_false" if k=="ifFalse" else "branch_true",left=c,label=l));continue
  if line.startswith("param ") or "call " in line:raise CodegenError("calls are not yet supported by native MIR lowering")
  if line.startswith("return"):
   v=line[6:].strip()
   if v and not re.fullmatch(r"[A-Za-z_]\w*|-?\d+",v):raise CodegenError(f"unsupported return expression: {v}")
   cur.instructions.append(MIR("return",left=v or None));continue
  m=ASSIGN.match(line)
  if m:
   dst,expr=m.groups()
   if "[" in expr or "&" in expr or "[" in dst:raise CodegenError("pointer, array and memory TAC are unsupported")
   b=BIN.match(expr)
   if b:
    a,op,c=b.groups();cur.instructions.append(MIR({"+":"add","-":"sub","*":"mul","/":"div","%":"mod","&":"and","|":"or","^":"xor","<<":"shl",">>":"shr"}[op],dst,a,c));continue
   if re.fullmatch(r"[A-Za-z_]\w*|-?\d+",expr):cur.instructions.append(MIR("mov",dst,expr));continue
   raise CodegenError(f"unsupported assignment expression: {expr}")
  raise CodegenError(f"unsupported TAC instruction: {line}")
 if not functions:raise CodegenError("TAC contains no functions")
 for fn in functions:
  labels={i.label for i in fn.instructions if i.op=="label"}
  if not any(i.op=="return" for i in fn.instructions):raise CodegenError(f"{fn.name} requires return")
  for i in fn.instructions:
   if i.op in ("jump","branch_true","branch_false") and i.label not in labels:raise CodegenError(f"unknown label {i.label}")
 return functions

def allocate_registers(fn):
 intervals={}
 for p,n in enumerate(fn.params):intervals[n]=[0,0]
 for p,i in enumerate(fn.instructions):
  for n in (i.left,i.right,i.dst):
   if n and not re.fullmatch(r"-?\d+",n):
    intervals.setdefault(n,[p,p]);intervals[n][1]=p
 active=[];free=list(REGS);loc={};spills={}
 for start,end,name in sorted((v[0],v[1],n) for n,v in intervals.items()):
  keep=[]
  for old_end,old_name,reg in active:
   if old_end<start:free.append(reg)
   else:keep.append((old_end,old_name,reg))
  active=keep;free.sort(key=REGS.index)
  if free:
   reg=free.pop(0);loc[name]=reg;active.append((end,name,reg));active.sort()
  else:spills[name]=(len(spills)+1)*4
 frame=((len(spills)*4+15)//16)*16
 return Allocation(loc,spills,frame,{n:tuple(v) for n,v in intervals.items()})

def emit_x86_64(functions):
 out=[".text"]
 r32={"r10":"r10d","r11":"r11d"}
 for fn in functions:
  a=allocate_registers(fn);out += [f".globl {fn.name}",f".type {fn.name}, @function",f"{fn.name}:","    pushq %rbp","    movq %rsp, %rbp"]
  if a.frame_size:out.append(f"    subq ${a.frame_size}, %rsp")
  def load(v,reg="%eax"):
   if re.fullmatch(r"-?\d+",v):out.append(f"    movl ${v}, {reg}")
   elif v in a.locations:out.append(f"    movl %{r32[a.locations[v]]}, {reg}")
   elif v in a.spills:out.append(f"    movl -{a.spills[v]}(%rbp), {reg}")
   else:raise CodegenError(f"unknown virtual register {v}")
  def store(v,reg="%eax"):
   if v in a.locations:out.append(f"    movl {reg}, %{r32[a.locations[v]]}")
   else:out.append(f"    movl {reg}, -{a.spills[v]}(%rbp)")
  for j,p in enumerate(fn.params):
   src="%"+ARG_REGS[j]
   if p in a.locations:out.append(f"    movl {src}, %{r32[a.locations[p]]}")
   else:out.append(f"    movl {src}, %eax");store(p)
  for i in fn.instructions:
   if i.op=="label":out.append(f".{fn.name}_{i.label}:")
   elif i.op=="jump":out.append(f"    jmp .{fn.name}_{i.label}")
   elif i.op in ("branch_true","branch_false"):
    load(i.left);out.extend(["    testl %eax, %eax",f"    {'jne' if i.op=='branch_true' else 'je'} .{fn.name}_{i.label}"])
   elif i.op=="mov":load(i.left);store(i.dst)
   elif i.op in ("add","sub","mul","and","or","xor","shl","shr"):
    load(i.left)
    if re.fullmatch(r"-?\d+",i.right):rhs="$"+i.right
    elif i.right in a.locations:rhs="%"+r32[a.locations[i.right]]
    else:out.append(f"    movl -{a.spills[i.right]}(%rbp), %r11d");rhs="%r11d"
    op={"add":"addl","sub":"subl","mul":"imull","and":"andl","or":"orl","xor":"xorl","shl":"sall","shr":"sarl"}[i.op]
    out.append(f"    {op} {rhs}, %eax");store(i.dst)
   elif i.op in ("div","mod"):
    load(i.left)
    if re.fullmatch(r"-?\d+",i.right):out.append(f"    movl ${i.right}, %r11d")
    elif i.right in a.locations:out.append(f"    movl %{r32[a.locations[i.right]]}, %r11d")
    else:out.append(f"    movl -{a.spills[i.right]}(%rbp), %r11d")
    out.extend(["    cltd","    idivl %r11d"]);store(i.dst,"%eax" if i.op=="div" else "%edx")
   elif i.op=="return":
    if i.left:load(i.left)
    out.extend(["    leave","    ret"])
  out.append(f".size {fn.name}, .-{fn.name}")
 out.append('.section .note.GNU-stack,"",@progbits')
 return "\n".join(out)+"\n"

def compile_tac_to_native(tac,assembly_path):
 functions=lower_tac_to_mir(tac);asm=emit_x86_64(functions);Path(assembly_path).write_text(asm,encoding="utf-8")
 return {"assembly_path":str(assembly_path),"assembly":asm,"functions":len(functions),"mir_functions":[{"name":f.name,"parameters":f.params,"instructions":[i.__dict__ for i in f.instructions]} for f in functions]}

def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("tac");p.add_argument("-o","--output",required=True);x=p.parse_args(argv);compile_tac_to_native(Path(x.tac).read_text(),x.output);print("Generated x86-64 assembly:",x.output);return 0
if __name__=="__main__":raise SystemExit(main())
