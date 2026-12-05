"""Stage 3.18 deterministic slicing and optimization validation campaign."""
import argparse,json
from pathlib import Path
from diagnosis.program_slicing import analyze_program_slices,validate_optimization_semantics
ROOT=Path(__file__).resolve().parent
def run_campaign():
 files={"src/main.c":"""
int total=0;
int helper(int x){int doubled=x*2;return doubled;}
int main(void){int input=5;int unused=123;int result=helper(input);total=result;return total;}
"""}
 r=analyze_program_slices(files); main=r["functions"].get("src/main.c:main",{})
 checks={"project_slice_analysis_succeeded":r["ok"],"statement_nodes_created":len(main.get("statements",[]))>=4,
 "data_dependency_edges_created":r["data_dependency_edge_count"]>0,
 "interprocedural_call_edge_created":any(e["to_function"]=="src/main.c:helper" for e in r["interprocedural_dependency_edges"]),
 "backward_slice_contains_sink":bool(main.get("backward_slice")),
 "dead_code_findings_advisory":r["automatic_source_changes_applied"] is False}
 return {"stage":"3.18","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"limitations":r["limitations"]}
def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__); p.add_argument("--report",type=Path,default=ROOT/"artifacts/stage318/stage318-report.json")
 p.add_argument("--native-fixture",default="tests/fixtures/valid_basic.c"); a=p.parse_args(argv); r=run_campaign()
 try: v=validate_optimization_semantics(a.native_fixture)
 except (OSError,RuntimeError,ValueError,TimeoutError) as e: v={"validated":False,"error":str(e)}
 r["optimization_validation"]=v; r["checks"]["native_raw_optimized_differential_validation"]=v.get("validated",False)
 r["passed"]=sum(r["checks"].values()); r["total"]=len(r["checks"]); r["passed_campaign"]=all(r["checks"].values())
 a.report.parent.mkdir(parents=True,exist_ok=True); a.report.write_text(json.dumps(r,indent=2)+"\n",encoding="utf-8")
 for name,ok in r["checks"].items(): print(f"[{'PASS' if ok else 'FAIL'}] {name}")
 print(f"Summary: {r['passed']}/{r['total']} checks passed"); print(f"Report: {a.report}")
 return 0 if r["passed_campaign"] else 1
if __name__=="__main__": raise SystemExit(main())
