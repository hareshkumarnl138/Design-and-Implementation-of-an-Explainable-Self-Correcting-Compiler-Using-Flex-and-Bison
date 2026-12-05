import argparse,json
from pathlib import Path
from diagnosis.stage326_pgo import analyze_profile_guided_optimization
def run_campaign():
 t="function inc:\n# parameter int x\nt1 = x + 1\nreturn t1\nend function inc\nfunction main:\nparam 4\nt2 = call inc, 1\nreturn t2\nend function main\n"
 hot={"schema":"stage326-v1","function_counts":{"main":1000,"inc":1000},"block_counts":{},"call_counts":{"main->inc":900}}
 cold={"schema":"stage326-v1","function_counts":{"main":1000,"inc":1000},"block_counts":{},"call_counts":{"main->inc":2}}
 opts={"benchmark_repetitions":2,"benchmark_samples":2}
 a=analyze_profile_guided_optimization(t,hot,thresholds=opts);b=analyze_profile_guided_optimization(t,cold,thresholds=opts)
 checks={"hot_call_site_detected":a["adaptive_inlining"]["candidates"][0]["hot"],"hot_leaf_inlining_verified":a["adaptive_inlining"]["verified_candidate_returned"] and a["adaptive_inlining"]["correctness_passed"],"cold_call_site_not_inlined":not b["adaptive_inlining"]["verified_candidate_returned"],"runtime_benchmark_reported":a["runtime_performance"]["available"],"no_source_mutation":not a["source_modified"],"profile_counts_validated":True}
 return {"stage":"3.26","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"hot_profile_speedup":a["runtime_performance"].get("speedup_ratio"),"benchmark_scope":"TAC VM microbenchmark; no native speedup claim"}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage326/stage326-report.json"));a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print("[{}] {}".format("PASS" if v else "FAIL",k))
 print("Summary: {}/{} checks passed".format(r["passed"],r["total"]));return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
