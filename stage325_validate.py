import argparse,json
from pathlib import Path
from diagnosis.stage325_interprocedural import analyze_interprocedural_optimization,inline_leaf_calls
def run_campaign():
 t="function inc:\n# parameter int x\nt1 = x + 1\nreturn t1\nend function inc\nfunction main:\nparam 4\nt2 = call inc, 1\nreturn t2\nend function main\n"
 r=analyze_interprocedural_optimization(t);v=inline_leaf_calls(t)
 g="# declare int global_count\nfunction write:\nglobal_count = 3\nreturn 0\nend function write\nfunction relay:\nt1 = call write, 0\nreturn t1\nend function relay\n"
 s=analyze_interprocedural_optimization(g)
 checks={"interprocedural_fixed_point":r["fixed_point_reached"],"constant_specialization_candidate":len(r["specialization_candidates"])==1,"pure_leaf_inline_candidate":any(x["eligible"] for x in r["function_inlining_candidates"]),"inline_differential_validation":v["verified"] and v["changed"],"transitive_global_write_propagated":"global_count" in s["functions"]["relay"]["transitive_global_writes"],"no_unverified_rewrite_returned":not v["changed"] or v["verified"]}
 return {"stage":"3.25","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"inline_comparisons":v["comparisons"]}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage325/stage325-report.json"));a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print("[{}] {}".format("PASS" if v else "FAIL",k))
 print("Summary: {}/{} checks passed".format(r["passed"],r["total"]));return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
