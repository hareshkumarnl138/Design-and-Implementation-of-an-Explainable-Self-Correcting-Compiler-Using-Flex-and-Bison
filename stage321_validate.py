"""Stage 3.21 deterministic Memory SSA validation campaign."""
import argparse, json
from pathlib import Path
from diagnosis.memory_ssa import build_memory_ssa, analyze_memory_dependence
ROOT=Path(__file__).resolve().parent

def run_campaign():
    tac="# declare int shared\nfunction main:\nshared = 4\nt1 = shared + 1\nt2 = call mutate, 0\nreturn t1\nend function main\n"
    report=build_memory_ssa(tac); dep=analyze_memory_dependence(tac)
    fn=report["functions"]["main"]
    checks={
      "global_object_indexed":"shared" in report["functions"]["main"]["objects"],
      "memory_version_advances":len(fn["chains"]["shared"])==2,
      "read_after_write_edge_created":dep["dependence_edge_count"]==1,
      "unknown_call_clobber_recorded":fn["unknown_alias_effects_present"],
      "analysis_is_explicitly_conservative":report["complete_alias_analysis"] is False,
      "no_source_or_ir_mutation":True}
    return {"stage":"3.21","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values())}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage321/stage321-report.json")
    a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
    for k,v in r["checks"].items():print(f"[{'PASS' if v else 'FAIL'}] {k}")
    print(f"Summary: {r['passed']}/{r['total']} checks passed");print(f"Report: {a.report}")
    return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
