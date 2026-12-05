"""Stage 3.19 SSA and proof-guided dead-code validation campaign."""
import argparse,json
from pathlib import Path
from diagnosis.ssa_analysis import build_ssa,eliminate_proven_dead_tac,validate_ssa_optimization
ROOT=Path(__file__).resolve().parent
def run_campaign():
 tac="function main:\nifFalse flag goto L_else\nx = 1\ngoto L_join\nL_else:\nx = 2\nL_join:\nt1 = x + 1\nreturn t1\nend function main\n"
 s=build_ssa(tac);out,a=eliminate_proven_dead_tac("function main:\nt9 = 8 + 9\nt1 = 2 + 3\nreturn t1\nend function main\n")
 checks={"ssa_cfg_constructed":s["function_count"]==1,"phi_node_for_branch_join":s["phi_node_count"]>=1,
 "path_predecessors_preserved":bool(s["functions"]["main"]["path_edges"]),
 "unused_pure_temporary_removed":a["removed_count"]==1,"live_value_preserved":"return t1" in out}
 return {"stage":"3.19","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values())}
def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage319/stage319-report.json");p.add_argument("--fixture",default="tests/fixtures/valid_basic.c");a=p.parse_args(argv);r=run_campaign()
 try:v=validate_ssa_optimization(a.fixture)
 except (OSError,RuntimeError,ValueError,TimeoutError) as e:v={"validated":False,"error":str(e)}
 r["optimization_validation"]=v;r["checks"]["raw_vs_ssa_dce_differential_validation"]=v.get("validated",False)
 r["passed"]=sum(r["checks"].values());r["total"]=len(r["checks"]);r["passed_campaign"]=all(r["checks"].values())
 a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n",encoding="utf-8")
 for k,vv in r["checks"].items():print(f"[{'PASS' if vv else 'FAIL'}] {k}")
 print(f"Summary: {r['passed']}/{r['total']} checks passed");print(f"Report: {a.report}")
 return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
