"""Stage 3.29 graph-coloured x86-64 System V backend with calls and multi-function linking."""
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
ALLOC_REGS=("r12","r13","r14","r15")
ARG_REGS=("edi","esi","edx","ecx","r8d","r9d")
R32={"r12":"r12d","r13":"r13d","r14":"r14d","r15":"r15d"}

@dataclass
class MIR:
    op:str
    dst:str|None=None
    left:str|None=None
    right:str|None=None
    label:str|None=None
    args:list[str]=field(default_factory=list)
@dataclass
class MachineFunction:
    name:str
    params:list[str]=field(default_factory=list)
    instructions:list[MIR]=field(default_factory=list)
@dataclass
class Allocation:
    locations:dict[str,str]
    spills:dict[str,int]
    frame_size:int
    intervals:dict[str,tuple[int,int]]
    interference:dict[str,set[str]]=field(default_factory=dict)
    spill_bytes:int=0
class CodegenError(ValueError): pass

def lower_tac_to_mir(tac):
    functions=[];cur=None;pending=[]
    for raw in tac.splitlines():
        line=raw.strip()
        if not line: continue
        fm=FUNC.match(line)
        if fm:
            if cur is not None: raise CodegenError("nested function definition")
            cur=MachineFunction(fm.group(1));functions.append(cur);pending=[];continue
        if line.startswith("end function"):
            if pending: raise CodegenError("dangling param sequence before function end")
            cur=None;continue
        if cur is None: continue
        if line.startswith("#"):
            pm=PARAM.match(line)
            if pm:
                typ,name=pm.groups()
                if "*" in typ or "[" in typ or not re.search(r"\b(int|char|short|long|bool|_Bool)\b",typ):
                    raise CodegenError(f"unsupported parameter type: {typ}")
                cur.params.append(name)
            continue
        if len(cur.params)>6: raise CodegenError("at most six integer parameters are supported")
        if line.startswith("param "):
            value=line[6:].strip()
            if not re.fullmatch(r"[A-Za-z_]\w*|-?\d+",value): raise CodegenError(f"unsupported call argument: {value}")
            pending.append(value);continue
        m=LABEL.match(line)
        if m: cur.instructions.append(MIR("label",label=m.group(1)));continue
        m=GOTO.match(line)
        if m: cur.instructions.append(MIR("jump",label=m.group(1)));continue
        m=BRANCH.match(line)
        if m:
            k,c,l=m.groups()
            if not re.fullmatch(r"[A-Za-z_]\w*|-?\d+",c): raise CodegenError(f"unsupported branch condition: {c}")
            cur.instructions.append(MIR("branch_false" if k=="ifFalse" else "branch_true",left=c,label=l));continue
        m=ASSIGN.match(line)
        if m and "call " in m.group(2):
            dst,expr=m.groups();cm=re.fullmatch(r"call\s+([A-Za-z_]\w*)\s*,\s*(\d+)",expr)
            if not cm: raise CodegenError(f"unsupported call expression: {expr}")
            target,count=cm.groups();count=int(count)
            if count!=len(pending): raise CodegenError(f"call {target} expects {count} pending arguments, got {len(pending)}")
            if count>6: raise CodegenError("native calls support at most six integer arguments")
            cur.instructions.append(MIR("call",dst,target,str(count),args=pending));pending=[];continue
        if line.startswith("call "):
            cm=re.fullmatch(r"call\s+([A-Za-z_]\w*)\s*,\s*(\d+)",line)
            if not cm: raise CodegenError(f"unsupported call: {line}")
            target,count=cm.groups();count=int(count)
            if count!=len(pending) or count>6: raise CodegenError("call argument count mismatch or more than six arguments")
            cur.instructions.append(MIR("call",None,target,str(count),args=pending));pending=[];continue
        if line.startswith("return"):
            v=line[6:].strip()
            if v and not re.fullmatch(r"[A-Za-z_]\w*|-?\d+",v): raise CodegenError(f"unsupported return expression: {v}")
            cur.instructions.append(MIR("return",left=v or None));continue
        m=ASSIGN.match(line)
        if m:
            dst,expr=m.groups()
            if "[" in expr or "&" in expr or "[" in dst: raise CodegenError("pointer, array and memory TAC are unsupported")
            b=BIN.match(expr)
            if b:
                a,op,c=b.groups();ops={"+":"add","-":"sub","*":"mul","/":"div","%":"mod","&":"and","|":"or","^":"xor","<<":"shl",">>":"shr"}
                cur.instructions.append(MIR(ops[op],dst,a,c));continue
            if re.fullmatch(r"[A-Za-z_]\w*|-?\d+",expr): cur.instructions.append(MIR("mov",dst,expr));continue
            raise CodegenError(f"unsupported assignment expression: {expr}")
        raise CodegenError(f"unsupported TAC instruction: {line}")
    if pending: raise CodegenError("dangling param sequence")
    if not functions: raise CodegenError("TAC contains no functions")
    names={f.name for f in functions}
    if len(names)!=len(functions): raise CodegenError("duplicate function definition")
    signatures={f.name:len(f.params) for f in functions}
    for fn in functions:
        labels={i.label for i in fn.instructions if i.op=="label"}
        if not any(i.op=="return" for i in fn.instructions): raise CodegenError(f"{fn.name} requires return")
        for i in fn.instructions:
            if i.op in ("jump","branch_true","branch_false") and i.label not in labels: raise CodegenError(f"unknown label {i.label}")
            if i.op=="call" and i.left not in names: raise CodegenError(f"unresolved native function: {i.left}")
            if i.op=="call" and int(i.right)!=signatures[i.left]: raise CodegenError(f"call to {i.left} expects {signatures[i.left]} arguments")
    return functions

def allocate_registers(fn):
    intervals={}
    for n in fn.params: intervals[n]=[0,0]
    for pos,ins in enumerate(fn.instructions):
        for n in [ins.left,ins.right,ins.dst,*ins.args]:
            if n and not re.fullmatch(r"-?\d+",n):
                intervals.setdefault(n,[pos,pos]);intervals[n][1]=pos
    graph={n:set() for n in intervals};names=list(intervals)
    for ix,a in enumerate(names):
        for b in names[ix+1:]:
            x,y=intervals[a],intervals[b]
            if x[0]<=y[1] and y[0]<=x[1]: graph[a].add(b);graph[b].add(a)
    remaining=set(graph);stack=[]
    while remaining:
        low=next((n for n in sorted(remaining) if sum(v in remaining for v in graph[n])<len(ALLOC_REGS)),None)
        if low is None: low=max(remaining,key=lambda n:(sum(v in remaining for v in graph[n]),n))
        stack.append(low);remaining.remove(low)
    loc={};spilled=set()
    while stack:
        n=stack.pop();used={loc[v] for v in graph[n] if v in loc}
        reg=next((r for r in ALLOC_REGS if r not in used),None)
        if reg: loc[n]=reg
        else: spilled.add(n)
    spills={n:36+(i*4) for i,n in enumerate(sorted(spilled))}
    frame=((len(spills)*4+15)//16)*16
    return Allocation(loc,spills,frame,{n:tuple(v) for n,v in intervals.items()},graph,len(spills)*4)

def emit_x86_64(functions):
    out=[".text"]
    for fn in functions:
        a=allocate_registers(fn)
        out += [f".globl {fn.name}",f".type {fn.name}, @function",f"{fn.name}:","    pushq %rbp","    movq %rsp, %rbp","    pushq %r12","    pushq %r13","    pushq %r14","    pushq %r15"]
        if a.frame_size: out.append(f"    subq ${a.frame_size}, %rsp")
        def load(v,reg="%eax"):
            if re.fullmatch(r"-?\d+",v): out.append(f"    movl ${v}, {reg}")
            elif v in a.locations: out.append(f"    movl %{R32[a.locations[v]]}, {reg}")
            elif v in a.spills: out.append(f"    movl -{a.spills[v]}(%rbp), {reg}")
            else: raise CodegenError(f"unknown virtual register {v}")
        def store(v,reg="%eax"):
            if v in a.locations: out.append(f"    movl {reg}, %{R32[a.locations[v]]}")
            elif v in a.spills: out.append(f"    movl {reg}, -{a.spills[v]}(%rbp)")
            else: raise CodegenError(f"unknown destination {v}")
        for j,p in enumerate(fn.params):
            src="%"+ARG_REGS[j]
            if p in a.locations: out.append(f"    movl {src}, %{R32[a.locations[p]]}")
            else: out.append(f"    movl {src}, %eax");store(p)
        for ins in fn.instructions:
            if ins.op=="label": out.append(f".{fn.name}_{ins.label}:")
            elif ins.op=="jump": out.append(f"    jmp .{fn.name}_{ins.label}")
            elif ins.op in ("branch_true","branch_false"):
                load(ins.left);out.extend(["    testl %eax, %eax",f"    {'jne' if ins.op=='branch_true' else 'je'} .{fn.name}_{ins.label}"])
            elif ins.op=="mov": load(ins.left);store(ins.dst)
            elif ins.op in ("add","sub","mul","and","or","xor","shl","shr"):
                load(ins.left)
                if re.fullmatch(r"-?\d+",ins.right): rhs="$"+ins.right
                elif ins.right in a.locations: rhs="%"+R32[a.locations[ins.right]]
                else: out.append(f"    movl -{a.spills[ins.right]}(%rbp), %r11d");rhs="%r11d"
                op={"add":"addl","sub":"subl","mul":"imull","and":"andl","or":"orl","xor":"xorl","shl":"sall","shr":"sarl"}[ins.op]
                out.append(f"    {op} {rhs}, %eax");store(ins.dst)
            elif ins.op in ("div","mod"):
                load(ins.left)
                if re.fullmatch(r"-?\d+",ins.right): out.append(f"    movl ${ins.right}, %r11d")
                elif ins.right in a.locations: out.append(f"    movl %{R32[a.locations[ins.right]]}, %r11d")
                else: out.append(f"    movl -{a.spills[ins.right]}(%rbp), %r11d")
                out.extend(["    cltd","    idivl %r11d"]);store(ins.dst,"%eax" if ins.op=="div" else "%edx")
            elif ins.op=="call":
                for j,arg in enumerate(ins.args): load(arg,"%"+ARG_REGS[j])
                out.append(f"    call {ins.left}")
                if ins.dst: store(ins.dst)
            elif ins.op=="return":
                if ins.left: load(ins.left)
                if a.frame_size: out.append(f"    addq ${a.frame_size}, %rsp")
                out.extend(["    popq %r15","    popq %r14","    popq %r13","    popq %r12","    leave","    ret"])
        out.append(f".size {fn.name}, .-{fn.name}")
    out.append('.section .note.GNU-stack,"",@progbits')
    return "\n".join(out)+"\n"

def compile_tac_to_native(tac,assembly_path):
    functions=lower_tac_to_mir(tac);asm=emit_x86_64(functions);Path(assembly_path).write_text(asm,encoding="utf-8")
    return {"assembly_path":str(assembly_path),"assembly":asm,"functions":len(functions),"mir_functions":[{"name":f.name,"parameters":f.params,"instructions":[i.__dict__ for i in f.instructions]} for f in functions]}
def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument("tac");p.add_argument("-o","--output",required=True);x=p.parse_args(argv)
    compile_tac_to_native(Path(x.tac).read_text(),x.output);print("Generated x86-64 assembly:",x.output);return 0
if __name__=="__main__": raise SystemExit(main())
