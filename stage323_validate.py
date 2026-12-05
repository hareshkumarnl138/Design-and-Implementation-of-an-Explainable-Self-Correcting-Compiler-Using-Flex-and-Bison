"""Stage 3.23 interprocedural Memory SSA and points-to validation."""
import argparse,json
from pathlib import Path
from diagnosis.interprocedural_memory import analyze_project_memory
ROOT=Path(__file__).resolve().parent

def run_campaign():
 files={"writer.c":"int shared; int writer(){ shared = 9; return 0; }",
        "reader.c":"int shared; int reader(){ return shared; }"}
 tac={"writer.c":"# declare int shared\nfunction writer:\nshared = 9\nreturn 0\nend function writer\n",
      "reader.c":"# declare int shared\nfunction reader:\nt1 = shared\nreturn t1\nend function reader\n",
      "main.c":"# declare int shared\nfunction main:\nt1 = &local\nt2 = call external, 0\nt3 = 4 + 5\nreturn t3\nend function main\n"}
 r=analyze_project_memory(files,tac)
 main=r["functions"]["main.c:main"]
 checks={
  "cross_function_global_write_propagated":"shared" in r["functions"]["writer.c:writer"]["transitive_effects"]["writes"],
  "cross_function_global_read_indexed":"shared" in r["functions"]["reader.c:reader"]["transitive_effects"]["reads"],
  "address_escape_points_to_recorded":"local" in r["interprocedural_points_to"]["escaped_objects"],
  "unknown_external_call_clobbers_global":any("shared" in e["writes"] for e in main["events"]),
  "unknown_memory_version_advances":main["unknown_memory_clobbers"]>0,
  "pure_scalar_motion_candidate_reported":any(c["instruction"]=="t3 = 4 + 5" for c in r["global_code_motion_candidates"]),
  "motion_is_advisory_only":all(not c["transformation_applied"] for c in r["global_code_motion_candidates"]),
  "fixed_point_converged":r["fixed_point_reached"]}
 return {"stage":"3.23","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"function_count":r["function_count"],"candidate_count":r["candidate_count"]}

def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage323/stage323-report.json");a=p.parse_args(argv)
 r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print(f"[{'PASS' if v else 'FAIL'}] {k}")
 print(f"Summary: {r['passed']}/{r['total']} checks passed");print(f"Report: {a.report}")
 return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
