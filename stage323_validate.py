"""Stage 3.23 interprocedural Memory SSA and points-to validation."""
import argparse, json
from pathlib import Path
from diagnosis.interprocedural_memory import analyze_project_memory
ROOT = Path(__file__).resolve().parent

def run_campaign():
    files = {"writer.c":"int shared; int writer(){ shared = 9; return 0; }",
             "reader.c":"int shared; int reader(){ return shared; }"}
    tac = {
        "writer.c": "# declare int shared\nfunction writer:\nshared = 9\nreturn 0\nend function writer\n",
        "reader.c": "# declare int shared\nfunction reader:\nt1 = shared\nreturn t1\nend function reader\n",
        "main.c": "# declare int shared\nfunction main:\nt1 = &local\nt2 = call external, 0\nreturn t2\nend function main\n",
        "pure.c": "function pure:\nt3 = 4 + 5\nreturn t3\nend function pure\n"}
    result = analyze_project_memory(files, tac)
    main = result["functions"]["main.c:main"]
    checks = {
        "cross_function_global_write_propagated": "shared" in result["functions"]["writer.c:writer"]["transitive_effects"]["writes"],
        "cross_function_global_read_indexed": "shared" in result["functions"]["reader.c:reader"]["transitive_effects"]["reads"],
        "address_escape_points_to_recorded": "local" in result["interprocedural_points_to"]["escaped_objects"],
        "unknown_external_call_clobbers_global": any("shared" in e["writes"] for e in main["events"]),
        "unknown_memory_version_advances": main["unknown_memory_clobbers"] > 0,
        "pure_scalar_motion_candidate_reported": any(x["instruction"] == "t3 = 4 + 5" and x["function"] == "pure.c:pure" for x in result["global_code_motion_candidates"]),
        "points_to_alias_set_resolved": main["points_to"]["pointer_targets"].get("t1") == ["local"],
        "motion_is_advisory_only": all(not x["transformation_applied"] for x in result["global_code_motion_candidates"]),
        "fixed_point_converged": result["fixed_point_reached"]}
    return {"stage":"3.23","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"function_count":result["function_count"],"candidate_count":result["candidate_count"]}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report",type=Path,default=ROOT/"artifacts/stage323/stage323-report.json")
    args=parser.parse_args(argv)
    result=run_campaign()
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(result,indent=2)+"\n")
    for key,passed in result["checks"].items(): print("[{}] {}".format("PASS" if passed else "FAIL",key))
    print("Summary: {}/{} checks passed".format(result["passed"],result["total"]))
    print("Report: {}".format(args.report))
    return 0 if result["passed_campaign"] else 1
if __name__=="__main__": raise SystemExit(main())
