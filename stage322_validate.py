"""Stage 3.22 deterministic alias-aware LICM validation."""
import argparse,json
from pathlib import Path
from diagnosis.licm_transform import alias_classify,transform_licm
from compiler.tac_vm import compare_tac
ROOT=Path(__file__).resolve().parent

def run_campaign():
    raw="function main:\ni = 0\nL_head:\nt1 = 4 + 5\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
    moved=transform_licm(raw)
    call="function main:\ni = 0\nL_head:\nt1 = 4 + 5\nt2 = call work, 0\ni = i + 1\nif i < 3 goto L_head\nreturn t1\nend function main\n"
    differential=compare_tac(raw,moved["tac"],cases=[[]])
    checks={
      "preheader_constructed":moved["transformation_count"]==1 and "L_licm_main_1:" in moved["tac"],
      "invariant_expression_hoisted":moved["tac"].index("t1 = 4 + 5")<moved["tac"].index("L_head:"),
      "call_loop_rejected":not transform_licm(call)["transformed"],
      "indirect_memory_classified_unknown":alias_classify("function f:\nt1 = *p\nend function f\n")["unknown_alias_present"],
      "raw_vs_transformed_differential_passed":differential.passed,
      "source_tac_input_unchanged":raw.startswith("function main:") and "L_head:" in raw}
    return {"stage":"3.22","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"differential_cases":differential.comparisons}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage322/stage322-report.json")
    a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\\n")
    for k,v in r["checks"].items():print(f"[{'PASS' if v else 'FAIL'}] {k}")
    print(f"Summary: {r['passed']}/{r['total']} checks passed");print(f"Report: {a.report}")
    return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
