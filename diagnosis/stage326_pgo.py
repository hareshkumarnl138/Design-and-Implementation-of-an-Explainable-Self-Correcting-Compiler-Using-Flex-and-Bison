"""Stage 3.26 profile-guided hot-path analysis and adaptively verified inlining."""
from __future__ import annotations
import statistics
import time
from compiler.tac_optimizer import build_basic_blocks
from compiler.tac_vm import compare_tac, execute_tac
from diagnosis.stage325_interprocedural import analyze_interprocedural_optimization, inline_leaf_calls

DEFAULTS={"hot_function_min":100,"hot_block_min":100,"hot_call_min":100,"benchmark_repetitions":25,"benchmark_samples":5}

def _counts(value,name):
    if not isinstance(value,dict): raise ValueError(f"{name} must be an object of non-negative integer counters")
    out={}
    for key,count in value.items():
        if not isinstance(key,str) or not key or isinstance(count,bool) or not isinstance(count,int) or count<0:
            raise ValueError(f"{name} entries must map non-empty names to non-negative integers")
        out[key]=count
    return out

def analyze_profile_guided_optimization(tac,profile,*,target_abi="lp64",thresholds=None):
    if not isinstance(profile,dict): raise ValueError("profile must be a JSON object")
    cfg=dict(DEFAULTS);cfg.update(thresholds or {})
    for key in ("hot_function_min","hot_block_min","hot_call_min","benchmark_repetitions","benchmark_samples"):
        v=cfg[key]
        if isinstance(v,bool) or not isinstance(v,int) or v<1 or v>10000:
            raise ValueError(f"{key} must be an integer between 1 and 10000")
    function_counts=_counts(profile.get("function_counts",{}),"function_counts")
    block_counts=_counts(profile.get("block_counts",{}),"block_counts")
    call_counts=_counts(profile.get("call_counts",{}),"call_counts")
    blocks=build_basic_blocks(tac.splitlines())
    known_functions={b.function_name for b in blocks}
    unknown=set(function_counts)-known_functions
    if unknown: raise ValueError("profile references unknown functions: "+", ".join(sorted(unknown)))
    known_blocks={b.name for b in blocks}
    for key in block_counts:
        if key not in known_blocks: raise ValueError(f"profile references unknown basic block: {key}")
    hot_functions=sorted(({"function":n,"executions":c} for n,c in function_counts.items() if c>=cfg["hot_function_min"]),key=lambda x:(-x["executions"],x["function"]))
    hot_blocks=sorted(({"block":n,"executions":c} for n,c in block_counts.items() if c>=cfg["hot_block_min"]),key=lambda x:(-x["executions"],x["block"]))
    ip=analyze_interprocedural_optimization(tac)
    inline_candidates=[]
    for fn in ip["function_inlining_candidates"]:
        key=fn["caller"]+"->"+fn["callee"]
        executions=call_counts.get(key,0)
        is_hot=executions>=cfg["hot_call_min"] and function_counts.get(fn["caller"],0)>=cfg["hot_function_min"]
        inline_candidates.append({**fn,"profile_key":key,"observed_calls":executions,"hot":is_hot,"adaptive_decision":"consider-inline" if fn["eligible"] and is_hot else ("reject-cold-site" if fn["eligible"] else "reject-ineligible-callee")})
    eligible_hot=[x for x in inline_candidates if x["eligible"] and x["hot"]]
    all_eligible=[x for x in inline_candidates if x["eligible"]]
    candidate=tac;inline_report={"changed":False,"verified":False,"inline_sites":[],"comparisons":0,"cases":[]}
    # Stage 3.25 currently rewrites all eligible leaf sites in one pass. Apply it
    # only when every eligible site is hot; never let a cold site be inlined by accident.
    if eligible_hot and len(eligible_hot)==len(all_eligible):
        inline_report=inline_leaf_calls(tac,target_abi=target_abi)
        if inline_report["verified"] and inline_report["changed"]:
            candidate=inline_report["candidate_tac"]
    comparison=compare_tac(tac,candidate,target_abi=target_abi)
    correctness_passed=comparison.passed
    if not correctness_passed: candidate=tac
    reps=cfg["benchmark_repetitions"];samples=cfg["benchmark_samples"]
    def measure(program):
        timings=[]
        for _ in range(samples):
            start=time.perf_counter()
            for _ in range(reps): execute_tac(program,target_abi=target_abi)
            timings.append((time.perf_counter()-start)*1000.0/reps)
        return timings
    try:
        baseline=measure(tac);optimized=measure(candidate)
        baseline_ms=statistics.median(baseline);candidate_ms=statistics.median(optimized)
        speedup=(baseline_ms/candidate_ms) if candidate_ms>0 else None
        benchmark={"available":True,"method":"median wall-clock time per TAC VM execution","repetitions_per_sample":reps,"samples":samples,"baseline_samples_ms":baseline,"candidate_samples_ms":optimized,"baseline_median_ms":baseline_ms,"candidate_median_ms":candidate_ms,"speedup_ratio":speedup,"faster_in_this_run":bool(speedup and speedup>1.0),"claim_scope":"Local TAC VM microbenchmark only; timings are noisy and do not predict native machine-code speed."}
    except Exception as exc:
        benchmark={"available":False,"reason":str(exc)}
    return {"ok":ip["fixed_point_reached"] and correctness_passed,"profile_schema":"stage326-v1","profile_summary":{"functions":len(function_counts),"blocks":len(block_counts),"call_sites":len(call_counts)},"thresholds":cfg,"hot_functions":hot_functions,"hot_blocks":hot_blocks,"adaptive_inlining":{"candidates":inline_candidates,"verified_candidate_returned":candidate!=tac,"verification":inline_report,"correctness_passed":correctness_passed},"runtime_performance":benchmark,"source_modified":False,"candidate_tac":candidate,"limitations":["Profile counters are supplied by the caller; this stage does not yet instrument native binaries to collect production profiles.","Function and block hotness are only as representative as the supplied workload.","Adaptive inlining is limited to Stage 3.25's supported pure straight-line scalar leaf functions.","Correctness is checked with bounded TAC VM comparisons, not a formal proof for all C programs.","Runtime measurements time the Python TAC VM, not native generated machine code; small differences may be measurement noise."]}

def make_profile(*,function_counts=None,block_counts=None,call_counts=None):
    """Create a profile object with the documented Stage 3.26 counter schema."""
    return {"schema":"stage326-v1","function_counts":function_counts or {},"block_counts":block_counts or {},"call_counts":call_counts or {}}
