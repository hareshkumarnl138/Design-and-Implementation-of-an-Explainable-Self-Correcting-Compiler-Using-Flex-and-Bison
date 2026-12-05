"""Stage 3.20 interprocedural SSA, memory dependence and LICM campaign."""
import argparse,json
from pathlib import Path
from diagnosis.advanced_optimization import analyze_tac_loops
ROOT=Path(__file__).resolve().parent

def run_campaign():
    loop="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
    call="function main:\nL_head:\nt1 = call work, 0\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
    a=analyze_tac_loops(loop);b=analyze_tac_loops(call)
    checks={"natural_loop_detected":a["loop_count"]>=1,
      "pure_loop_invariant_candidate_found":a["licm_candidate_count"]>=1,
      "call_containing_loop_rejected":b["licm_candidate_count"]==0,
      "no_automatic_code_motion":a["transformations_applied"] is False,
      "proof_obligations_recorded":bool(a["functions"]["main"][0]["licm_candidates"][0]["proof_obligations"])}
    return {"stage":"3.20","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values())}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage320/stage320-report.json")
    a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
    for k,v in r["checks"].items():print(f"[{'PASS' if v else 'FAIL'}] {k}")
    print(f"Summary: {r['passed']}/{r['total']} checks passed");print(f"Report: {a.report}")
    return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
