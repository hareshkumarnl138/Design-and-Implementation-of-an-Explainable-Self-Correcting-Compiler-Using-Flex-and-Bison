import argparse,json,shutil,tempfile
from pathlib import Path
from diagnosis.stage327_native_pgo import collect_native_profile,benchmark_native_cost_model
def run_campaign():
 compiler="gcc" if shutil.which("gcc") else ("cc" if shutil.which("cc") else None)
 if not compiler:return {"stage":"3.27","checks":{"native_compiler_available":False},"passed":0,"total":1,"passed_campaign":False}
 with tempfile.TemporaryDirectory(prefix="stage327-") as tmp:
  source=Path(tmp)/"profile_fixture.c"
  source.write_text('#include <stdio.h>\nstatic int calc(int n){int s=0;for(int i=0;i<n;i++)s+=i;return s;}\nint main(void){printf("%d\\n",calc(2000));return 0;}\n')
  p=collect_native_profile(source,native_compiler=compiler)
  b=benchmark_native_cost_model(source,native_compiler=compiler,optimizations=(0,2),repetitions=2,hardware_counters=True)
  checks={"native_profile_generated":p["profile_file_count"]>0,"profile_consumed_by_pgo_build":p["profile_data_consumed"],"native_optimization_candidates_benchmarked":len(b["candidates"])==2,"cost_model_selected_candidate":b["selected_candidate"] in ("-O0","-O2"),"hardware_counter_status_reported":all("hardware_counters" in x for x in b["candidates"])}
  return {"stage":"3.27","checks":checks,"passed":sum(checks.values()),"total":len(checks),"passed_campaign":all(checks.values()),"selected_candidate":b["selected_candidate"],"perf_available":any(x["hardware_counters"]["available"] for x in b["candidates"])}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("--report",type=Path,default=Path("artifacts/stage327/stage327-report.json"));a=p.parse_args(argv);r=run_campaign();a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(r,indent=2)+"\n")
 for k,v in r["checks"].items():print("[{}] {}".format("PASS" if v else "FAIL",k))
 print("Summary: {}/{} checks passed".format(r["passed"],r["total"]));return 0 if r["passed_campaign"] else 1
if __name__=="__main__":raise SystemExit(main())
