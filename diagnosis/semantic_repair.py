"""Control-flow-aware semantic repair candidates and regression contracts.

Only compiler-emitted definite-assignment warnings seed candidates. Candidate
edits are proposals: they require an explicit expected-output regression
contract before they can be marked verified. Initializing an uninitialized
object changes behaviour, so semantic equivalence is never inferred.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from compiler.native_validate import compare_native
from compiler.tac_optimizer import optimize_tac
from diagnosis.repair import ROOT, resolve_parser_path, validate_source
from diagnosis.semantic_hints import compiler_findings
from diagnosis.repair_context import visible_declarations


@dataclass(frozen=True)
class SemanticRepairCandidate:
    candidate_id: str
    rule: str
    variable: str
    declaration_line: int
    read_line: int
    type_name: str
    source: str
    explanation: str
    semantic_risk: str = "behaviour_change_requires_explicit_regression_contract"

    def to_dict(self) -> dict:
        return asdict(self)


def generate_semantic_candidates(source: str) -> list[SemanticRepairCandidate]:
    """Propose initializer candidates only for compiler-confirmed uninitialized reads."""
    validation = validate_source(source)
    if not validation["available"] or validation["valid"]:
        return []
    findings = [
        item for item in compiler_findings(source, validation["stderr"])
        if item.code == "SEM013" and item.severity == "warning"
    ]
    lines = source.splitlines(keepends=True)
    candidates: list[SemanticRepairCandidate] = []
    seen: set[tuple[str, int]] = set()
    for finding in findings:
        match = re.search(r"Variable '([^']+)' may be read before it is initialized", finding.message)
        if not match:
            continue
        name = match.group(1)
        visible = [
            item for item in visible_declarations(source, finding.line, finding.column)
            if item.name == name and item.type_name in {"int", "float", "double", "char"}
        ]
        if not visible:
            continue
        declaration = max(visible, key=lambda item: (item.scope_depth, item.line, item.column))
        key = (name, declaration.line)
        if key in seen or not (1 <= declaration.line <= len(lines)):
            continue
        seen.add(key)
        original_line = lines[declaration.line - 1]
        newline = "\n" if original_line.endswith("\n") else ""
        body = original_line[:-1] if newline else original_line
        pattern = re.compile(
            rf"^(\s*{re.escape(declaration.type_name)}\s+{re.escape(name)})(\s*)(;\s*(?://.*)?)$"
        )
        declaration_match = pattern.match(body)
        if not declaration_match:
            # Multi-declarator, initialized, pointer, or complex declarations
            # are intentionally left for manual review.
            continue
        initializer = "0.0" if declaration.type_name in {"float", "double"} else "0"
        changed = (
            declaration_match.group(1) + " = " + initializer
            + declaration_match.group(3)
        )
        changed_lines = list(lines)
        changed_lines[declaration.line - 1] = changed + newline
        candidate_source = "".join(changed_lines)
        import hashlib
        digest = hashlib.sha256(candidate_source.encode("utf-8")).hexdigest()[:12]
        candidates.append(SemanticRepairCandidate(
            candidate_id=f"SEM-INIT-{digest}",
            rule="SEM-FIX-INIT",
            variable=name,
            declaration_line=declaration.line,
            read_line=finding.line,
            type_name=declaration.type_name,
            source=candidate_source,
            explanation=(
                f"Control-flow analysis reports that '{name}' may reach a read "
                "without an assignment. Propose an explicit zero initializer at "
                f"its declaration; this changes the fallback value and needs review."
            ),
        ))
    return candidates


def _compile_tac(source: str, timeout: float = 10.0) -> str:
    parser = resolve_parser_path()
    if not parser.is_file():
        raise RuntimeError("Compiler executable not found; run make first.")
    result = subprocess.run(
        [str(parser.resolve()), "--tac", "-"], input=source, text=True,
        capture_output=True, cwd=ROOT, timeout=timeout, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "TAC generation failed.")
    return result.stdout


def verify_regression_contract(
    source: str,
    cases: list[dict[str, Any]],
    *,
    native_compiler: str = "cc",
    target_abi: str = "lp64",
) -> dict:
    """Verify a repaired source against caller-supplied expected stdout/exit cases.

    Each case contains args, expected_stdout and expected_exit_code. Native C,
    raw TAC, and optimized TAC must all match that explicit contract.
    """
    if not cases or len(cases) > 32:
        raise ValueError("Provide between 1 and 32 explicit regression cases.")
    normalized = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"Regression case {index + 1} must be an object.")
        args = case.get("args", [])
        stdout = case.get("expected_stdout")
        exit_code = case.get("expected_exit_code")
        if (not isinstance(args, list) or not isinstance(stdout, str)
                or not isinstance(exit_code, int) or isinstance(exit_code, bool)
                or not 0 <= exit_code <= 255):
            raise ValueError(
                f"Case {index + 1} requires args[], expected_stdout and "
                "expected_exit_code (0..255)."
            )
        normalized.append({
            "args": args, "expected_stdout": stdout,
            "expected_exit_code": exit_code,
        })

    with tempfile.TemporaryDirectory(prefix="stage314-regression-") as directory:
        source_path = Path(directory) / "candidate.c"
        source_path.write_text(source, encoding="utf-8")
        raw_tac = _compile_tac(str(source_path))
        optimized_tac, _blocks = optimize_tac(raw_tac, target_abi=target_abi)
        native = compare_native(
            source_path, raw_tac, optimized_tac,
            target_abi=target_abi,
            cases=[item["args"] for item in normalized],
            native_compiler=native_compiler,
        )
        results = []
        for expected, observed in zip(normalized, native.cases):
            native_ok = bool(
                observed.native
                and observed.native.stdout == expected["expected_stdout"]
                and observed.native.exit_code == expected["expected_exit_code"]
            )
            raw_ok = bool(
                observed.raw_vm
                and observed.raw_vm.stdout == expected["expected_stdout"]
                and (0 if observed.raw_vm.return_value is None
                     else int(observed.raw_vm.return_value) & 0xFF)
                    == expected["expected_exit_code"]
            )
            optimized_ok = bool(
                observed.optimized_vm
                and observed.optimized_vm.stdout == expected["expected_stdout"]
                and (0 if observed.optimized_vm.return_value is None
                     else int(observed.optimized_vm.return_value) & 0xFF)
                    == expected["expected_exit_code"]
            )
            results.append({
                "args": expected["args"],
                "expected_stdout": expected["expected_stdout"],
                "expected_exit_code": expected["expected_exit_code"],
                "native_matches_contract": native_ok,
                "raw_tac_matches_contract": raw_ok,
                "optimized_tac_matches_contract": optimized_ok,
                "native_raw_optimized_agree": (
                    observed.raw_matches_native and observed.optimized_matches_native
                ),
                "passed": native_ok and raw_ok and optimized_ok
                         and observed.raw_matches_native
                         and observed.optimized_matches_native,
                "detail": observed.reason,
            })
    passed = sum(item["passed"] for item in results)
    return {
        "verified": passed == len(results),
        "cases": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "semantic_equivalence_to_original_claimed": False,
        "contract_source": "caller_supplied_expected_outputs",
        "results": results,
    }


def rank_semantic_candidate(candidate: SemanticRepairCandidate,
                            regression: dict | None) -> dict:
    """Fail closed: semantic candidate is unverified without a passing contract."""
    validation = validate_source(candidate.source)
    compiler_ok = validation["available"] and validation["valid"]
    regression_ok = bool(regression and regression.get("verified"))
    return {
        **candidate.to_dict(),
        "compiler_validated": compiler_ok,
        "compiler_diagnostics": validation["stderr"],
        "regression_verified": regression_ok,
        "eligible": compiler_ok and regression_ok,
        "confidence_kind": "evidence_gated_not_probability",
        "selection_note": (
            "Candidate passed compiler validation and every explicit regression case."
            if compiler_ok and regression_ok else
            "Not eligible: compiler acceptance and a passing explicit regression "
            "contract are both required. Original source must be preserved."
        ),
    }
