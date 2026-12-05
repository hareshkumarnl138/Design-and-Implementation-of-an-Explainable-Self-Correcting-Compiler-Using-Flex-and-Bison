import argparse,json
from pathlib import Path
from diagnosis.stage324_optimization import analyze_advanced_tac,memory_aware_gvn,sparse_conditional_constant_propagation
def run_campaign():
 t="function main:\nt1 = 2 + 3\nif t1 goto Lyes\ngoto Lno\nLyes:\nreturn 1\nLno:\nreturn 0\nend function main\n"
 r=sparse_conditional_constant_propagation(t);g="function main:\nt1 = a + b\nt2 = b + a\nreturn t2\nend function main\n";c="function main:\nt1 = a + b\nt3 = call mutate, 0\nt2 = b + a\nreturn t2\nend function main\n"
 checks={"sccp_converged":r["converged"],"infeasible_branch_pruned":"Lno" not in r["executable_blocks"],"feasible_branch_kept":"Lyes" in r["executable_blocks"],"gvn_detected_redundancy":memory_aware_gvn(g)["count"]==1,"call_invalidates_value_number":memory_aware_gvn(c)["count"]==0,"analysis_non_mutating":not analyze_advanced_tac(g)["source_modified"]}
 return {"stage":"3.24","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values())}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage324/stage324-report.json"));a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print("[{}] {}".format("PASS" if v else "FAIL",k))
 print("Summary: {}/{} checks passed".format(r["passed"],r["total"]));return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
