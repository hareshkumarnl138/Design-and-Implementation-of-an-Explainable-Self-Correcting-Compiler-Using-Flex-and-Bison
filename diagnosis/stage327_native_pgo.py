"""Stage 3.27 native GCC/Clang profiling, optional hardware counters and cost-based tuning.

Native programs execute with the current user's permissions. Only benchmark trusted C.
"""
from __future__ import annotations
import json, os, shutil, statistics, subprocess, tempfile, time
from pathlib import Path

class NativeProfileError(RuntimeError):
    pass

def _tool(name):
    path=shutil.which(name)
    if not path: raise NativeProfileError(f"required tool not found: {name}")
    return path

def _run(cmd,*,cwd,timeout):
    try:
        p=subprocess.run([str(x) for x in cmd],cwd=str(cwd),text=True,capture_output=True,timeout=timeout,stdin=subprocess.DEVNULL,check=False)
    except subprocess.TimeoutExpired as exc:
        raise NativeProfileError(f"command exceeded {timeout:g}s: {' '.join(map(str,cmd))}") from exc
    if p.returncode:
        raise NativeProfileError(p.stderr.strip() or p.stdout.strip() or f"command failed: {' '.join(map(str,cmd))}")
    return p

def _compile(compiler,source,out,flags,profile_dir=None,timeout=30):
    cmd=[compiler,"-std=c11",*flags,str(source),"-o",str(out)]
    if profile_dir is not None: cmd.insert(2,f"-fprofile-generate={profile_dir}")
    _run(cmd,cwd=source.parent,timeout=timeout)
    return cmd

def _execute(exe,args,cwd,timeout):
    return _run([exe,*map(str,args)],cwd=cwd,timeout=timeout)

def collect_native_profile(source,*,args=None,native_compiler="gcc",timeout=10):
    """Build with GCC instrumentation, run the workload, and emit the native .gcda profile."""
    source=Path(source).resolve()
    if not source.is_file(): raise NativeProfileError(f"source file does not exist: {source}")
    compiler=_tool(native_compiler)
    with tempfile.TemporaryDirectory(prefix="compiler-pgo-") as tmp:
        root=Path(tmp);prof=root/"profile";prof.mkdir()
        exe=root/("profiled.exe" if os.name=="nt" else "profiled")
        compile_cmd=_compile(compiler,source,exe,["-O2"],prof,timeout)
        run=_execute(exe,args or [],source.parent,timeout)
        data=sorted(str(p.relative_to(prof)) for p in prof.rglob("*.gcda"))
        if not data: raise NativeProfileError("instrumented run produced no .gcda profile data")
        # GCC's profile-use compiler consumes the exact counters collected above.
        pgo=root/("pgo.exe" if os.name=="nt" else "pgo")
        pgo_cmd=[compiler,"-std=c11","-O2",f"-fprofile-use={prof}","-fprofile-correction",str(source),"-o",str(pgo)]
        _run(pgo_cmd,cwd=source.parent,timeout=timeout)
        return {"ok":True,"instrumentation":"GCC -fprofile-generate / -fprofile-use","profile_files":data,"profile_file_count":len(data),"compile_command":compile_cmd,"pgo_compile_command":pgo_cmd,"workload_stdout":run.stdout,"workload_exit_code":run.returncode,"profile_data_consumed":True,"note":"Compiler-generated gcda counters were consumed by a second optimized native build; function-level counts are compiler-private unless gcov tooling is separately used."}

def _perf_stat(exe,args,cwd,timeout):
    perf=shutil.which("perf")
    if not perf: return {"available":False,"reason":"perf executable is not installed"}
    events="cycles,instructions,branches,branch-misses,cache-references,cache-misses"
    try:
        p=subprocess.run([perf,"stat","-x,", "-e",events,str(exe),*map(str,args)],cwd=str(cwd),text=True,capture_output=True,timeout=timeout,stdin=subprocess.DEVNULL,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {"available":False,"reason":str(exc)}
    if p.returncode:
        return {"available":False,"reason":(p.stderr.strip() or p.stdout.strip() or f"perf exited {p.returncode}"),"permission_or_kernel_restrictions_possible":True}
    counters={}
    for line in p.stderr.splitlines():
        fields=line.split(",")
        if len(fields)>=3:
            try: counters[fields[2]]=float(fields[0])
            except ValueError: pass
    return {"available":bool(counters),"events":counters,"raw_stderr":p.stderr,"scope":"Linux perf stat; event availability and permissions depend on host"}

def benchmark_native_cost_model(source,*,args=None,native_compiler="gcc",optimizations=(0,1,2,3),repetitions=5,timeout=10,hardware_counters=True):
    """Compile optimization-level candidates, benchmark them, and rank by robust median runtime."""
    source=Path(source).resolve()
    if not source.is_file(): raise NativeProfileError(f"source file does not exist: {source}")
    if not isinstance(repetitions,int) or isinstance(repetitions,bool) or not 1<=repetitions<=100: raise ValueError("repetitions must be an integer from 1 to 100")
    if not optimizations or any(level not in (0,1,2,3) for level in optimizations): raise ValueError("optimization levels must be selected from 0, 1, 2, 3")
    compiler=_tool(native_compiler);rows=[]
    with tempfile.TemporaryDirectory(prefix="compiler-cost-model-") as tmp:
        root=Path(tmp)
        for level in dict.fromkeys(optimizations):
            exe=root/(f"candidate_O{level}.exe" if os.name=="nt" else f"candidate_O{level}")
            command=_compile(compiler,source,exe,[f"-O{level}"],timeout=timeout)
            # Warm-up, then measure full process wall time for the same deterministic workload.
            _execute(exe,args or [],source.parent,timeout)
            samples=[]
            for _ in range(repetitions):
                start=time.perf_counter();run=_execute(exe,args or [],source.parent,timeout)
                samples.append((time.perf_counter()-start)*1000)
            rows.append({"optimization_level":f"-O{level}","median_ms":statistics.median(samples),"samples_ms":samples,"compile_command":command,"last_exit_code":run.returncode,"last_stdout":run.stdout,"hardware_counters":_perf_stat(exe,args or [],source.parent,timeout) if hardware_counters else {"available":False,"reason":"disabled"}})
        winner=min(rows,key=lambda row:(row["median_ms"],int(row["optimization_level"][2:])))
    baseline=next((x for x in rows if x["optimization_level"]=="-O0"),None)
    speedup=(baseline["median_ms"]/winner["median_ms"]) if baseline and winner["median_ms"]>0 else None
    return {"ok":True,"cost_model":"measured median native process runtime; compilation time excluded","selected_candidate":winner["optimization_level"],"candidates":rows,"baseline_speedup_ratio":speedup,"decision":"benchmark-winner","workload_args":args or [],"repetitions":repetitions,"limitations":["Selection is workload- and machine-specific; repeat on representative inputs.","Very short programs are dominated by process startup and timer noise.","perf counters are optional and may be unavailable due to OS/kernel permissions.","This stage benchmarks compiler optimization levels; it does not yet emit custom machine instructions from TAC."]}

def stage327_report(source,*,args=None,native_compiler="gcc",repetitions=3,timeout=10):
    profile=collect_native_profile(source,args=args,native_compiler=native_compiler,timeout=timeout)
    cost=benchmark_native_cost_model(source,args=args,native_compiler=native_compiler,repetitions=repetitions,timeout=timeout)
    return {"stage":"3.27","native_profile":profile,"benchmark_cost_model":cost,"ok":profile["ok"] and cost["ok"]}
