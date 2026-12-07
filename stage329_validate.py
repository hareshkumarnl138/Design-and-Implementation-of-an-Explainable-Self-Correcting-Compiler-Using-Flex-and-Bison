import argparse,json,os,shutil,subprocess,tempfile
from pathlib import Path
from compiler.machine_backend import lower_tac_to_mir,allocate_registers,emit_x86_64,CodegenError

def run_campaign():
    t="function add_one:\n# parameter int x\ny = x + 1\nreturn y\nend function add_one\nfunction twice:\n# parameter int x\nparam x\nt = call add_one, 1\nu = t + t\nreturn u\nend function twice\nfunction main:\nparam 20\nt = call twice, 1\nreturn t\nend function main"
    fs=lower_tac_to_mir(t);a=allocate_registers(fs[1]);asm=emit_x86_64(fs)
    checks={
        "MIR lowers multiple functions":len(fs)==3,
        "interference graph and graph colouring":bool(a.interference) and bool(a.locations),
        "spill slots avoid callee-save area":all(v>=36 for v in a.spills.values()),
        "System V call sequence and preserved registers":"call add_one" in asm and "pushq %r12" in asm,
        "unresolved function rejected":False,
        "native multi-function executable returns 42":False
    }
    try: lower_tac_to_mir("function main:\nt = call missing, 0\nreturn t\nend function main")
    except CodegenError: checks["unresolved function rejected"]=True
    compiler=shutil.which("gcc") or shutil.which("cc")
    skipped=[]
    if os.name == "nt":
        skipped.append("native executable link/run: x86-64 System V assembly requires a POSIX System V host")
    else:
        checks["native multi-function executable returns 42"]=False
    if compiler and os.name != "nt":
        with tempfile.TemporaryDirectory() as d:
            s=Path(d)/"out.s";e=Path(d)/"out";s.write_text(asm)
            p=subprocess.run([compiler,str(s),"-o",str(e)],capture_output=True,text=True)
            if p.returncode==0: checks["native multi-function executable returns 42"]=subprocess.run([str(e)]).returncode==42
    return {"stage":"3.29","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"skipped_checks":skipped,"target":"x86-64 System V, signed 32-bit scalar integer functions","limitations":["Graph construction uses conservative linear live intervals rather than full CFG liveness; it is educational graph colouring, not production register allocation.","Calls support at most six integer arguments, direct functions defined in the same TAC module, and integer return values.","Stack arguments, variadic calls, recursion-specific optimizations, floating point, pointers, arrays, globals, exceptions and complete C ABI semantics are unsupported.","Native assembly is assembled and linked by GCC/Clang; the backend does not emit object files directly."]}
def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage329/stage329-report.json"));x=p.parse_args(argv)
    r=run_campaign();x.report.parent.mkdir(parents=True,exist_ok=True);x.report.write_text(json.dumps(r,indent=2)+"\n")
    for k,v in r["checks"].items(): print("[{}] {}".format("PASS" if v else "FAIL",k))
    print("Summary: {}/{} checks passed".format(r["passed"],r["total"]))
    return 0 if r["passed_campaign"] else 1
if __name__=="__main__": raise SystemExit(main())
