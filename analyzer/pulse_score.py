"""
pulse_score.py — deterministic RepoPulse Score (0-100, higher = healthier).

The score is NOT a random or AI-generated number. It is computed purely from
the findings produced by the other analysis modules (complexity, duplication,
dependencies, structure), weighted by severity and normalized by codebase size
so larger repositories aren't unfairly punished for having more code.

Formula (also documented in the README):

    raw_penalty = critical*15 + warning*3 + info*0.5
    size_factor = max(total_lines / 500, 1)        # normalize per ~500 lines
    penalty     = min(round(raw_penalty / size_factor), 100)
    pulse_score = 100 - penalty

Status labels: >=85 Healthy, >=60 Stable, >=30 At Risk, otherwise Critical.
If there are no files or zero lines, no score is produced ("Not enough data").
"""
from __future__ import annotations

from dataclasses import dataclass

MIN_FILES_FOR_SCORE = 1
SEVERITY_WEIGHTS = {"critical": 15, "warning": 3, "info": 0.5}
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
IMPACT_BASE = {"critical": 1000.0, "warning": 100.0, "info": 10.0}


def max_severity(severities) -> str:
    """Return the highest-priority severity from an iterable of severity strings."""
    best = "info"
    for sev in severities:
        if SEVERITY_ORDER.get(sev, 3) < SEVERITY_ORDER.get(best, 3):
            best = sev
    return best


@dataclass
class PulseScoreResult:
    available: bool
    pulse_score: int | None
    penalty: int | None
    label: str
    breakdown: dict


def _label(score: int) -> str:
    if score >= 85:
        return "Healthy"
    if score >= 60:
        return "Stable"
    if score >= 30:
        return "At Risk"
    return "Critical"


def _function_key(finding: dict) -> tuple | None:
    """Return a deduplication key for function-level Complexity findings."""
    if finding.get("category") == "Complexity" and (
        finding.get("function") is not None or finding.get("line") is not None
    ):
        identifier = finding.get("line") if finding.get("line") is not None else finding.get("function")
        return (finding.get("file"), identifier)
    return None


def calculate(findings: list[dict], total_files: int, total_lines: int) -> PulseScoreResult:
    if total_files < MIN_FILES_FOR_SCORE or total_lines == 0:
        return PulseScoreResult(False, None, None, "Not enough data", {})

    # Deduplicate function-level complexity findings by function identity so the
    # same function is never penalized multiple times for related issues.
    function_severities: dict[tuple, str] = {}
    other_severities: list[str] = []

    for finding in findings:
        severity = finding.get("severity", "info")
        fn_key = _function_key(finding)
        if fn_key is not None:
            prev = function_severities.get(fn_key)
            function_severities[fn_key] = severity if prev is None else max_severity((prev, severity))
        else:
            other_severities.append(severity)

    counts = {"critical": 0, "warning": 0, "info": 0}
    for severity in [*function_severities.values(), *other_severities]:
        counts[severity] = counts.get(severity, 0) + 1

    raw_penalty = round(sum(counts[sev] * weight for sev, weight in SEVERITY_WEIGHTS.items()), 2)
    size_factor = max(total_lines / 500, 1)
    penalty = min(round(raw_penalty / size_factor), 100)
    score = 100 - penalty

    return PulseScoreResult(
        available=True,
        pulse_score=score,
        penalty=penalty,
        label=_label(score),
        breakdown={
            "critical_count": counts["critical"],
            "warning_count": counts["warning"],
            "info_count": counts["info"],
            "raw_penalty": raw_penalty,
            "size_factor": round(size_factor, 2),
        },
    )


def estimate_score_gains(findings: list[dict], total_files: int, total_lines: int) -> list[float]:
    """Estimate the RepoPulse Score improvement from fixing each finding, using
    the exact severity weights and size factor without double-counting overlaps."""
    if total_files < MIN_FILES_FOR_SCORE or total_lines == 0:
        return [0.0] * len(findings)

    size_factor = max(total_lines / 500, 1)

    # Credit at most one (highest-severity) finding per function identity.
    primary_fn_idx: dict[tuple, tuple[int, str]] = {}
    for i, finding in enumerate(findings):
        fn_key = _function_key(finding)
        if fn_key is None:
            continue
        sev = finding.get("severity", "info")
        prev = primary_fn_idx.get(fn_key)
        if prev is None or SEVERITY_ORDER.get(sev, 3) < SEVERITY_ORDER.get(prev[1], 3):
            primary_fn_idx[fn_key] = (i, sev)

    gains: list[float] = []
    for i, finding in enumerate(findings):
        fn_key = _function_key(finding)
        if fn_key is not None and primary_fn_idx[fn_key][0] != i:
            gains.append(0.0)
            continue
        weight = SEVERITY_WEIGHTS.get(finding.get("severity", "info"), SEVERITY_WEIGHTS["info"])
        gains.append(round(weight / size_factor, 2))
    return gains
