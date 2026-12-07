"""Flask API and same-origin browser UI for diagnosis and validated repair."""
from pathlib import Path
import subprocess
import re
import sys

from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diagnosis.diagnose import diagnose
from diagnosis.repair import repair_source, validate_source
from diagnosis.repair_ranking import validate_and_rank_candidates
from diagnosis.repair_context import explain_repair
from diagnosis.semantic_repair import (
    generate_semantic_candidates, rank_semantic_candidate,
    verify_regression_contract,
)
from diagnosis.semantic_hints import compiler_findings
from diagnosis.project_analysis import analyze_project, analyze_and_repair_project
from diagnosis.interprocedural_analysis import (
    analyze_interprocedural_project, analyze_and_repair_interprocedural_project,
)
from diagnosis.whole_program_semantics import analyze_whole_program_semantics
from diagnosis.program_slicing import analyze_program_slices
from diagnosis.ssa_analysis import analyze_source_ssa
from diagnosis.advanced_optimization import analyze_advanced_project
from diagnosis.memory_ssa import build_memory_ssa, analyze_memory_dependence
from diagnosis.licm_transform import alias_classify, transform_licm
from diagnosis.interprocedural_memory import analyze_project_memory
from diagnosis.stage324_optimization import analyze_advanced_tac, verify_cross_block_motion
from diagnosis.stage325_interprocedural import analyze_interprocedural_optimization, inline_leaf_calls
from diagnosis.stage326_pgo import analyze_profile_guided_optimization

app = Flask(__name__)
MAX_SOURCE_CHARS = 100_000


def read_source():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, (jsonify({"error": "Expected a JSON object with a 'source' string."}), 400)
    source = payload.get("source")
    if not isinstance(source, str):
        return None, (jsonify({"error": "'source' must be a string."}), 400)
    if len(source) > MAX_SOURCE_CHARS:
        return None, (jsonify({"error": "Source exceeds 100000 characters."}), 413)
    return source, None


@app.get("/")
def index():
    return send_from_directory(ROOT / "frontend", "index.html")


@app.get("/api/health")
def health():
    compiler = validate_source("")
    return jsonify({
        "status": "ok",
        "service": "smartfix-compiler-api",
        "compiler_available": compiler["available"],
    })


def read_project_files():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        return None, (jsonify({"error": "Expected JSON with a 'files' object mapping relative .c paths to source strings."}), 400)
    files = payload["files"]
    if not files or len(files) > 32:
        return None, (jsonify({"error": "Provide between 1 and 32 project source files."}), 400)
    if any(not isinstance(value, str) for value in files.values()):
        return None, (jsonify({"error": "Every project file value must be a source string."}), 400)
    return files, None


@app.post("/api/project/analyze")
def api_project_analyze():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_project(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/repair")
def api_project_repair():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_and_repair_project(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/dataflow")
def api_project_dataflow():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_interprocedural_project(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/repair/interprocedural")
def api_project_interprocedural_repair():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_and_repair_interprocedural_project(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/semantics")
def api_project_semantics():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_whole_program_semantics(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/slicing")
def api_project_slicing():
    files, error = read_project_files()
    if error: return error
    try: result = analyze_program_slices(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.post("/api/project/ssa")
def api_project_ssa():
    files, error = read_project_files()
    if error: return error
    results = {}
    try:
        for path, source in sorted(files.items()):
            if path.lower().endswith(".c"):
                results[path] = analyze_source_ssa(source)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "files": results, "automatic_source_changes_applied": False})



@app.post("/api/project/optimization")
def api_project_optimization():
    files, error = read_project_files()
    if error:
        return error
    try:
        result = analyze_advanced_project(files)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)



@app.post("/api/project/memory-ssa")
def api_project_memory_ssa():
    files, error = read_project_files()
    if error: return error
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    results = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source,
                text=True, capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                results[path] = {"ok": False, "diagnostic": run.stderr.strip() or run.stdout.strip()}
            else:
                results[path] = {"ok": True, **analyze_memory_dependence(run.stdout)}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": all(v.get("ok", False) for v in results.values()),
                    "files": results, "automatic_source_changes_applied": False})


@app.post("/api/project/licm")
def api_project_licm():
    files, error = read_project_files()
    if error: return error
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    results = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source,
                text=True, capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                results[path] = {"ok": False, "diagnostic": run.stderr.strip() or run.stdout.strip()}
                continue
            transformed = transform_licm(run.stdout)
            results[path] = {"ok": True, **transformed}
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": all(v.get("ok", False) for v in results.values()),
                    "files": results, "source_files_modified": False,
                    "verification_note": "TAC transformation is returned for review; use differential validation before execution."})



@app.post("/api/project/interprocedural-memory")
def api_project_interprocedural_memory():
    files, error = read_project_files()
    if error: return error
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    tac_by_file = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source,
                text=True, capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                return jsonify({"ok": False, "path": path,
                    "diagnostic": run.stderr.strip() or run.stdout.strip()}), 400
            tac_by_file[path] = run.stdout
        result = analyze_project_memory(files, tac_by_file)
    except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({**result, "source_files_modified": False})



@app.post("/api/project/advanced-optimization")
def api_project_advanced_optimization():
    files, error = read_project_files()
    if error: return error
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    results = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source, text=True,
                capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                results[path] = {"ok": False, "diagnostic": run.stderr.strip() or run.stdout.strip()}
                continue
            report = analyze_advanced_tac(run.stdout)
            report["verified_motion"] = verify_cross_block_motion(run.stdout)
            results[path] = report
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": all(v.get("ok", False) for v in results.values()), "files": results, "source_files_modified": False})


@app.post("/api/project/interprocedural-optimization")
def api_project_interprocedural_optimization():
    files, error = read_project_files()
    if error: return error
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    tac_by_file = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source,
                text=True, capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                return jsonify({"ok": False, "path": path,
                    "diagnostic": run.stderr.strip() or run.stdout.strip()}), 400
            tac_by_file[path] = run.stdout
        joined = "\n".join(tac_by_file.values())
        report = analyze_interprocedural_optimization(joined)
        report["verified_inlining"] = inline_leaf_calls(joined)
    except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({**report, "source_files_modified": False})

@app.post("/api/project/profile-guided-optimization")
def api_project_profile_guided_optimization():
    files, error = read_project_files()
    if error: return error
    payload = request.get_json(silent=True) or {}
    profile = payload.get("profile")
    thresholds = payload.get("thresholds")
    if not isinstance(profile, dict):
        return jsonify({"error": "A 'profile' object is required (stage326-v1)."}), 400
    if thresholds is not None and not isinstance(thresholds, dict):
        return jsonify({"error": "'thresholds' must be a JSON object."}), 400
    from diagnosis.repair import resolve_parser_path
    parser = resolve_parser_path()
    tac_by_file = {}
    try:
        for path, source in sorted(files.items()):
            if not path.lower().endswith(".c"): continue
            run = subprocess.run([str(parser.resolve()), "--tac", "-"], input=source,
                text=True, capture_output=True, cwd=ROOT, timeout=10.0, check=False)
            if run.returncode:
                return jsonify({"ok": False, "path": path,
                    "diagnostic": run.stderr.strip() or run.stdout.strip()}), 400
            tac_by_file[path] = run.stdout
        if not tac_by_file:
            return jsonify({"error": "At least one .c source file is required."}), 400
        joined = "\\n".join(tac_by_file.values())
        result = analyze_profile_guided_optimization(joined, profile, thresholds=thresholds)
    except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({**result, "source_files_modified": False})

@app.post("/api/diagnose")
def api_diagnose():
    source, error = read_source()
    if error:
        return error
    compiler_result = validate_source(source)
    findings = [item.to_dict() for item in diagnose(source)]
    if compiler_result["available"]:
        findings.extend(item.to_dict() for item in compiler_findings(source, compiler_result["stderr"]))
    return jsonify({
        "ok": compiler_result["valid"] if compiler_result["available"] else
              not any(item["severity"] == "error" for item in findings),
        "count": len(findings),
        "findings": findings,
        "compiler_validation": compiler_result,
    })


@app.post("/api/repair/confirm")
def api_confirm_semantic_repair():
    """Apply a user-selected spelling candidate only after compiler validation."""
    source, error = read_source()
    if error:
        return error
    payload = request.get_json(silent=True) or {}
    line = payload.get("line")
    column = payload.get("column")
    identifier = payload.get("identifier")
    replacement = payload.get("replacement")
    if (not isinstance(line, int) or not isinstance(column, int)
            or not isinstance(identifier, str) or not isinstance(replacement, str)):
        return jsonify({"error": "line, column, identifier and replacement are required."}), 400

    initial = validate_source(source)
    if not initial["available"]:
        return jsonify({"changed": False, "source": source, "note": initial["stderr"]}), 503
    semantic = compiler_findings(source, initial["stderr"])
    finding = next((item for item in semantic
                    if item.code == "SEM002" and item.line == line
                    and item.column == column
                    and item.message == f"Undeclared identifier '{identifier}'."), None)
    if finding is None or replacement not in finding.candidates:
        return jsonify({"error": "The selected candidate is not valid for this diagnostic."}), 400

    source_lines = source.splitlines(keepends=True)
    if line < 1 or line > len(source_lines):
        return jsonify({"error": "Diagnostic line is outside the source."}), 400
    line_text = source_lines[line - 1]
    start = column - 1
    token = re.compile(r"[A-Za-z_]\w*").match(line_text, start)
    if token is None or token.group(0) != identifier:
        return jsonify({"error": "The identifier no longer matches the diagnostic location."}), 409
    source_lines[line - 1] = line_text[:start] + replacement + line_text[token.end():]
    candidate = "".join(source_lines)
    validation = validate_source(candidate)
    if not validation["available"] or not validation["valid"]:
        return jsonify({
            "changed": False, "source": source, "validation": validation,
            "note": "The selected correction did not pass compiler validation. Original source preserved."
        })
    return jsonify({
        "changed": True, "source": candidate, "validation": validation,
        "note": f"Replaced '{identifier}' with '{replacement}'. The selected correction passed compiler validation."
    })


@app.post("/api/repair/ranked")
def api_ranked_repair():
    """Return explainable ranked repair candidates without silently editing source."""
    source, error = read_source()
    if error:
        return error
    result = validate_and_rank_candidates(source)
    return jsonify({
        "source": source,
        **result,
        "note": result["selection_note"] + " Review the recommended source before applying it.",
    })


@app.post("/api/repair/explain")
def api_repair_explain():
    """Return ranked candidates with human-readable diffs and safety caveats."""
    source, error = read_source()
    if error:
        return error
    result = validate_and_rank_candidates(source)
    explanations = []
    for candidate in result["candidates"]:
        explanations.append({
            "candidate_id": candidate["candidate_id"],
            **explain_repair(
                source,
                candidate["source"],
                rule=candidate["rule"],
                explanation=candidate["explanation"],
                compiler_validated=candidate["compiler_validated"],
                tac_generated=candidate["tac_generated"],
                confidence_score=candidate["confidence_score"],
            ),
        })
    return jsonify({
        "source": source,
        "safe_to_apply": result["safe_to_apply"],
        "recommended_source": result["recommended_source"],
        "selection_note": result["selection_note"],
        "candidate_explanations": explanations,
        "audit_note": (
            "The original source is never overwritten by this endpoint. "
            "Semantic preservation is not claimed solely from compiler acceptance."
        ),
    })


@app.post("/api/repair/semantic")
def api_semantic_repair():
    """Generate control-flow-aware semantic candidates and verify explicit regressions."""
    source, error = read_source()
    if error:
        return error
    payload = request.get_json(silent=True) or {}
    cases = payload.get("regression_cases")
    if not isinstance(cases, list) or not cases:
        return jsonify({
            "error": "regression_cases is required. Supply explicit args, expected_stdout and expected_exit_code for each case.",
            "source_preserved": True,
        }), 400
    candidates = generate_semantic_candidates(source)
    results = []
    for candidate in candidates:
        try:
            regression = verify_regression_contract(
                candidate.source, cases,
                native_compiler=payload.get("native_compiler", "cc"),
                target_abi=payload.get("target_abi", "lp64"),
            )
            ranked = rank_semantic_candidate(candidate, regression)
            results.append({
                **ranked,
                "regression": regression,
            })
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            results.append({
                **candidate.to_dict(),
                "compiler_validated": False,
                "regression_verified": False,
                "eligible": False,
                "verification_error": str(exc),
                "selection_note": "Verification failed; original source preserved.",
            })
    selected = next((item for item in results if item.get("eligible")), None)
    return jsonify({
        "source": source,
        "candidate_count": len(results),
        "eligible_count": sum(bool(item.get("eligible")) for item in results),
        "safe_to_apply": selected is not None,
        "recommended_source": selected["source"] if selected else source,
        "selected_candidate_id": selected["candidate_id"] if selected else None,
        "candidates": results,
        "semantic_equivalence_to_original_claimed": False,
        "note": (
            "Semantic initializer repairs alter behaviour on paths that previously "
            "read an indeterminate value. Only an explicit passing regression "
            "contract makes a candidate eligible; inspect and approve the diff."
        ),
    })


@app.post("/api/repair")
def api_repair():
    source, error = read_source()
    if error:
        return error

    candidate, repairs = repair_source(source)
    validation = validate_source(candidate)
    diagnostic_codes = re.findall(r"error\\[([A-Z]+\\d+)\\]", validation.get("stderr", ""))
    semantic_only_failure = (
        validation["available"]
        and not validation["valid"]
        and bool(diagnostic_codes)
        and all(code in {"SEM001", "SEM002"} for code in diagnostic_codes)
    )
    # Apply syntax-level edits when parsing succeeds and only semantic
    # diagnostics remain. Never guess or silently rename an identifier.
    accepted = (
        candidate != source and bool(repairs) and validation["available"]
        and (validation["valid"] or semantic_only_failure)
    )
    corrected = candidate if accepted else source
    findings = [item.to_dict() for item in diagnose(corrected)]
    if validation["available"]:
        findings.extend(item.to_dict() for item in compiler_findings(corrected, validation["stderr"]))

    if accepted and validation["valid"]:
        note = "The proposed repair passed lexical, syntax, and initial semantic validation."
    elif accepted:
        note = (
            "Syntax repairs were applied and accepted by the parser. "
            "Semantic errors remain; review the diagnostics below. "
            "No undeclared identifier was guessed or renamed."
        )
    elif candidate != source:
        note = (
            "The proposed edit was rejected because the compiler did not validate it. "
            "The original source was preserved."
        )
    elif not validation["available"]:
        note = "Compiler validation is unavailable. No automatic edit was applied."
    else:
        semantic_errors = [item for item in findings if item["code"] in {"SEM001", "SEM002"}]
        duplicate_error = next((item for item in semantic_errors if item["code"] == "SEM001"), None)
        undeclared_error = next((item for item in semantic_errors if item["code"] == "SEM002"), None)
        if duplicate_error:
            note = "A duplicate declaration was detected. " + duplicate_error["suggestion"]
        elif undeclared_error:
            note = (
                "An undeclared identifier remains. "
                + undeclared_error["suggestion"]
                + " The original source was preserved."
            )
        else:
            note = "No safe supported repair was generated. The source was checked by the compiler."

    semantic_choices = []
    for item in findings:
        if item["code"] == "SEM002" and item.get("candidates"):
            match = re.search(r"Undeclared identifier '([^']+)'", item["message"])
            if match:
                semantic_choices.append({
                    "line": item["line"],
                    "column": item["column"],
                    "identifier": match.group(1),
                    "candidates": list(item["candidates"]),
                })

    return jsonify({
        "source": corrected,
        "changed": accepted,
        "repairs": [item.to_dict() for item in repairs],
        "proposed_source": candidate,
        "candidate_rejected": candidate != source and not accepted,
        "findings_after_repair": findings,
        "semantic_choices": semantic_choices,
        "validation": validation,
        "note": note + " Review all changes before using the code.",
    })


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
