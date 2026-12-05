import argparse,json,shutil,subprocess,tempfile
from pathlib import Path
from compiler.machine_backend import lower_tac_to_mir,allocate_registers,emit_x86_64,CodegenError
def run_campaign():
 t="function main:\nt1 = 40\nt2 = t1 + 2\nreturn t2\nend function main";f=lower_tac_to_mir(t);a=allocate_registers(f[0]);asm=emit_x86_64(f)
 c={"MIR lowering":bool(f),"linear-scan register allocation":bool(a.locations),"x86-64 instruction selection":"addl" in asm,"unsupported call rejection":False,"native executable returns 42":False}
 try:lower_tac_to_mir("function main:\nt1 = call f, 0\nreturn t1\nend function main")
 except CodegenError:c["unsupported call rejection"]=True
 compiler=shutil.which("gcc") or shutil.which("cc")
 if compiler:
  with tempfile.TemporaryDirectory() as d:
   s=Path(d)/"a.s";e=Path(d)/"a";s.write_text(asm);p=subprocess.run([compiler,str(s),"-o",str(e)],capture_output=True,text=True)
   if p.returncode==0:c["native executable returns 42"]=subprocess.run([str(e)]).returncode==42
 return {"stage":"3.28","checks":c,"passed":sum(c.values()),"total":len(c),"passed_campaign":all(c.values()),"target":"x86-64 System V, signed scalar integer TAC subset","limitations":["Function calls, global data, pointers, arrays, floating-point, unsigned semantics and complete ABI support are not implemented.","Register allocation is per function, with two caller-saved registers and stack spills.","Assembly is linked by GCC/Clang; full production-grade native backend remains future work."]}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage328/stage328-report.json"));x=p.parse_args(argv);r=run_campaign();x.report.parent.mkdir(parents=True,exist_ok=True);x.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print("[{}] {}".format("PASS" if v else "FAIL",k))
 print("Summary: {}/{} checks passed".format(r["passed"],r["total"]));return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
