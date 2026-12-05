"""Explainable multi-candidate repair generation, ranking and validation.

Confidence values are heuristic decision scores, not calibrated probabilities.
A candidate is eligible only after real compiler validation and TAC generation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import re
import subprocess
from pathlib import Path

from .repair import repair_source, resolve_parser_path, validate_source
from .repair_context import context_candidate_names, visible_declarations
from .semantic_hints import compiler_findings

ROOT = Path(__file__).resolve().parents[1]
CONFIDENCE_THRESHOLD = 0.78
MINIMUM_RANKING_MARGIN = 0.08
MAX_CANDIDATES = 24


@dataclass(frozen=True)
class RepairCandidate:
    candidate_id: str
    rule: str
    source: str
    explanation: str
    edit_cost: int
    diagnostic_evidence: float
    rule_reliability: float

    def to_dict(self) -> dict:
        return asdict(self)


def _edit_cost(before: str, after: str) -> int:
    """Levenshtein distance used as a transparent edit-size penalty."""
    previous = list(range(len(after) + 1))
    for i, left in enumerate(before, 1):
        current = [i]
        for j, right in enumerate(after, 1):
            current.append(min(
                current[-1] + 1, previous[j] + 1,
                previous[j - 1] + (left != right),
            ))
        previous = current
    return previous[-1]


def _make_candidate(original: str, candidate: str, rule: str,
                    explanation: str, evidence: float,
                    reliability: float) -> RepairCandidate | None:
    if candidate == original:
        return None
    return RepairCandidate(
        candidate_id=f"{rule.lower()}-{hashlib.sha256(candidate.encode('utf-8')).hexdigest()[:10]}",
        rule=rule, source=candidate, explanation=explanation,
        edit_cost=_edit_cost(original, candidate),
        diagnostic_evidence=evidence, rule_reliability=reliability,
    )


def generate_repair_candidates(source: str, limit: int = MAX_CANDIDATES
                               ) -> list[RepairCandidate]:
    """Generate conservative syntax and semantic alternatives from real findings."""
    if not isinstance(source, str):
        raise TypeError("source must be a string")
    if not 1 <= limit <= MAX_CANDIDATES:
        raise ValueError(f"limit must be between 1 and {MAX_CANDIDATES}")

    candidates: list[RepairCandidate] = []
    seen: set[str] = set()

    def add(candidate: RepairCandidate | None) -> None:
        if candidate and candidate.source not in seen and len(candidates) < limit:
            seen.add(candidate.source)
            candidates.append(candidate)

    # Existing rule engine supplies aggregate and individual syntax edits.
    # Its legacy FIX003 spelling heuristic is global; reject that proposal when
    # the suggested declaration is not visible at the compiler diagnostic site.
    aggregate, repairs = repair_source(source)
    for repair in repairs:
        if repair.rule != "FIX003":
            continue
        initial_check = validate_source(source)
        semantic_findings = compiler_findings(source, initial_check.get("stderr", ""))
        matching = next((
            item for item in semantic_findings
            if item.code == "SEM002" and item.line == repair.line
        ), None)
        visible_names = (
            context_candidate_names(source, matching.line, matching.column, repair.before)
            if matching else []
        )
        if repair.after not in visible_names:
            aggregate, repairs = source, []
            break
    if repairs and aggregate != source:
        rules = "+".join(dict.fromkeys(item.rule for item in repairs))
        add(_make_candidate(
            source, aggregate, rules,
            "Apply all non-overlapping conservative edits proposed by the existing repair engine.",
            1.0, 0.92,
        ))
        lines = source.splitlines(keepends=True)
        for repair in repairs:
            if len(candidates) >= limit:
                break
            if repair.rule in {"FIX001", "FIX003"} and 1 <= repair.line <= len(lines):
                line = lines[repair.line - 1]
                newline = "\n" if line.endswith("\n") else ""
                body = line[:-1] if newline else line
                if repair.rule == "FIX001" and body == repair.before:
                    lines_copy = list(lines)
                    lines_copy[repair.line - 1] = repair.after + newline
                    add(_make_candidate(
                        source, "".join(lines_copy), repair.rule,
                        repair.explanation, 0.98, 0.90,
                    ))
            elif repair.rule == "FIX002":
                add(_make_candidate(
                    source, aggregate, repair.rule, repair.explanation, 0.98, 0.88
                ))

    # For undeclared identifiers, expose each equally close compiler-derived
    # suggestion as an explicit candidate rather than choosing arbitrarily.
    initial = validate_source(source)
    if initial["available"] and not initial["valid"]:
        findings = compiler_findings(source, initial["stderr"])
        lines = source.splitlines(keepends=True)
        for finding in findings:
            if finding.code != "SEM002" or not finding.candidates:
                continue
            if not (1 <= finding.line <= len(lines)):
                continue
            line = lines[finding.line - 1]
            start = finding.column - 1
            token = re.match(r"[A-Za-z_]\w*", line[start:]) if start >= 0 else None
            unknown_match = re.search(
                r"Undeclared identifier '([^']+)'", finding.message
            )
            if not token or not unknown_match or token.group(0) != unknown_match.group(1):
                continue
            old_name = token.group(0)
            scoped_candidates = context_candidate_names(
                source, finding.line, finding.column, old_name
            )
            for replacement in scoped_candidates:
                if len(candidates) >= limit:
                    break
                changed_line = (
                    line[:start] + replacement + line[start + len(old_name):]
                )
                changed_lines = list(lines)
                changed_lines[finding.line - 1] = changed_line
                add(_make_candidate(
                    source, "".join(changed_lines), "FIX003",
                    f"Replace undeclared identifier '{old_name}' with visible in-scope declaration '{replacement}'.",
                    1.0, 0.84,
                ))
    return candidates


def repair_context_summary(source: str, line: int, column: int) -> list[dict]:
    """Expose declarations visible at a diagnostic location for explanations."""
    return [item.to_dict() for item in visible_declarations(source, line, column)]


def _tac_check(source: str, timeout: float = 5.0) -> dict:
    parser = resolve_parser_path()
    if not parser.is_file():
        return {"available": False, "valid": False,
                "detail": "Compiler executable not found. Run 'make' first."}
    try:
        result = subprocess.run(
            [str(parser.resolve()), "--tac", "-"], input=source, text=True,
            capture_output=True, cwd=ROOT, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        return {"available": True, "valid": False, "detail": "TAC generation timed out."}
    except OSError as exc:
        return {"available": False, "valid": False, "detail": str(exc)}
    return {
        "available": True, "valid": result.returncode == 0,
        "output": result.stdout,
        "detail": result.stderr.strip(),
    }


def validate_and_rank_candidates(source: str, limit: int = MAX_CANDIDATES) -> dict:
    """Compiler-validate candidates, score them, and conservatively select one."""
    generated = generate_repair_candidates(source, limit)
    ranked = []
    for candidate in generated:
        validation = validate_source(candidate.source)
        tac = _tac_check(candidate.source) if validation["available"] and validation["valid"] else {
            "available": validation["available"], "valid": False,
            "detail": "Skipped because compiler validation failed.",
        }
        compiler_ok = validation["available"] and validation["valid"]
        tac_ok = tac["available"] and tac["valid"]
        # Transparent heuristic score; validation gates remain mandatory.
        edit_similarity = 1.0 / (1.0 + candidate.edit_cost / max(1, len(source)))
        score = (
            0.28 * candidate.diagnostic_evidence
            + 0.20 * candidate.rule_reliability
            + 0.12 * edit_similarity
            + 0.25 * float(compiler_ok)
            + 0.15 * float(tac_ok)
        )
        eligible = compiler_ok and tac_ok
        ranked.append({
            "candidate_id": candidate.candidate_id,
            "rule": candidate.rule,
            "explanation": candidate.explanation,
            "edit_cost": candidate.edit_cost,
            "confidence_score": round(score, 4),
            "confidence_kind": "heuristic_score_not_probability",
            "compiler_validated": compiler_ok,
            "tac_generated": tac_ok,
            "eligible": eligible,
            "rejection_reason": (
                None if eligible else
                validation["stderr"] if not compiler_ok else tac["detail"]
            ),
            "source": candidate.source,
            "validation": validation,
        })
    ranked.sort(key=lambda item: (
        not item["eligible"], -item["confidence_score"], item["edit_cost"],
        item["candidate_id"],
    ))
    eligible = [item for item in ranked if item["eligible"]]
    selected = eligible[0] if eligible else None
    runner_up = eligible[1] if len(eligible) > 1 else None
    margin = (
        selected["confidence_score"] - runner_up["confidence_score"]
        if selected and runner_up else (1.0 if selected else 0.0)
    )
    safe_to_apply = bool(
        selected
        and selected["confidence_score"] >= CONFIDENCE_THRESHOLD
        and margin >= MINIMUM_RANKING_MARGIN
    )
    return {
        "candidate_count": len(ranked),
        "eligible_count": len(eligible),
        "selected_candidate_id": selected["candidate_id"] if selected else None,
        "recommended_source": selected["source"] if safe_to_apply else source,
        "safe_to_apply": safe_to_apply,
        "confidence_threshold": CONFIDENCE_THRESHOLD,
        "minimum_ranking_margin": MINIMUM_RANKING_MARGIN,
        "ranking_margin": round(margin, 4),
        "selection_note": (
            "Top candidate passed compiler and TAC validation and cleared both "
            "confidence and ranking-margin thresholds."
            if safe_to_apply else
            "No repair was selected automatically: no eligible candidate or "
            "confidence/ranking separation was insufficient. Original source preserved."
        ),
        "candidates": ranked,
    }
