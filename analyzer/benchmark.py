"""
benchmark.py — reproducible evaluation harness for RepoPulse's static
analysis engine.

RepoPulse is a deterministic static-analysis system, not a trained ML
classifier, so it is evaluated with precision / recall / F1 against
manually labeled ground truth rather than "model accuracy".

This module runs the REAL analyzer (analyzer.main.run_analysis) against
hand-written fixture files under fixtures/: both problematic fixtures with
deliberately introduced, manually labeled issues and clean fixtures that should
produce zero findings. It then compares the analyzer's actual findings to that
ground truth. Only the labels are manual — detection is entirely the live
engine; nothing here is mocked, random, or hardcoded as a "result".
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from . import main as analyzer_main

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@dataclass
class ExpectedFinding:
    fixture_id: str
    description: str
    category: str
    file: str | None   # relative path within fixtures/, or None for repo-level findings
    keyword: str        # substring expected in the finding's title (case-insensitive)


@dataclass
class CleanFixture:
    fixture_id: str
    file: str
    description: str


# ---------------------------------------------------------------------------
# Ground truth — manually labeled expected findings, one per known issue
# deliberately introduced into a fixture file, plus clean fixtures expected
# to produce zero findings. See fixtures/ for the source.
# ---------------------------------------------------------------------------
EXPECTED_FINDINGS: list[ExpectedFinding] = [
    ExpectedFinding("oversized_function", "Function far exceeding the line-count guideline",
                     "Complexity", "oversized_function.py", "long function"),
    ExpectedFinding("oversized_file", "File far exceeding the line-count guideline",
                     "Complexity", "oversized_file.py", "oversized file"),
    ExpectedFinding("deep_nesting", "Function nested well beyond the depth guideline",
                     "Complexity", "deep_nesting.py", "deep nesting"),
    ExpectedFinding("high_complexity", "Function with many independent branches",
                     "Complexity", "high_complexity.py", "high branching complexity"),
    ExpectedFinding("duplicate_block_a", "Duplicated block also present in duplicate_b.py",
                     "Duplication", "duplicate_a.py", "duplicated block"),
    ExpectedFinding("duplicate_block_b", "Duplicated block also present in duplicate_a.py",
                     "Duplication", "duplicate_b.py", "duplicated block"),
    ExpectedFinding("unused_import_os", "`os` imported but never referenced",
                     "Dependencies", "unused_import.py", "possibly unused import"),
    ExpectedFinding("unused_import_sys", "`sys` imported but never referenced",
                     "Dependencies", "unused_import.py", "possibly unused import"),
    ExpectedFinding("concentrated_functionality", "File defining far more functions than the guideline",
                     "Structure", "many_functions.py", "concentrated functionality"),
    ExpectedFinding("deep_folder_nesting", "Folder hierarchy nested beyond the depth guideline",
                     "Structure", None, "deeply nested project structure"),
]

CLEAN_FIXTURES: list[CleanFixture] = [
    CleanFixture("clean_module", "clean_module.py", "Clean Python module with small helpers and used imports"),
    CleanFixture("clean_imports", "clean_imports.py", "Clean Python module with multi-line and future imports"),
    CleanFixture("clean_nested", "clean_nested.py", "Clean Python module with small nested helper and shallow branches"),
    CleanFixture("clean_script", "clean_script.js", "Clean JS module with strings, regexes, objects, and else-if"),
]


@dataclass
class BenchmarkResult:
    available: bool
    label: str
    cases: int
    expected_count: int
    clean_count: int
    detected_count: int
    true_positives: int
    true_negatives: int
    false_positives: int
    false_negatives: int
    precision: float | None
    recall: float | None
    f1: float | None
    runtime_seconds: float
    matches: list[dict] = field(default_factory=list)
    clean_checks: list[dict] = field(default_factory=list)
    unmatched_expected: list[dict] = field(default_factory=list)
    unmatched_actual: list[dict] = field(default_factory=list)


def _matches(expected: ExpectedFinding, finding: dict) -> bool:
    if finding.get("category") != expected.category:
        return False
    if expected.file is not None and finding.get("file") != expected.file:
        return False
    if expected.file is None and finding.get("file") is not None:
        return False
    return expected.keyword.lower() in finding.get("title", "").lower()


def _evaluate_findings(
    actual_findings: list[dict],
    fixtures_dir: Path,
    runtime: float,
) -> dict:
    matched_actual_ids: set[str] = set()
    matches: list[dict] = []
    unmatched_expected: list[dict] = []

    for expected in EXPECTED_FINDINGS:
        match = next(
            (f for f in actual_findings if f["id"] not in matched_actual_ids and _matches(expected, f)),
            None,
        )
        if match:
            matched_actual_ids.add(match["id"])
            matches.append({
                "fixture_id": expected.fixture_id,
                "expected": expected.description,
                "detected_as": match["title"],
            })
        else:
            unmatched_expected.append({"fixture_id": expected.fixture_id, "expected": expected.description})

    unmatched_actual = [f for f in actual_findings if f["id"] not in matched_actual_ids]

    clean_checks: list[dict] = []
    true_negatives = 0
    for clean in CLEAN_FIXTURES:
        exists = (fixtures_dir / clean.file).is_file()
        unexpected = [f["title"] for f in actual_findings if f.get("file") == clean.file]
        passed = exists and len(unexpected) == 0
        if passed:
            true_negatives += 1
        clean_checks.append({
            "fixture_id": clean.fixture_id,
            "file": clean.file,
            "description": clean.description,
            "passed": passed,
            "unexpected_findings": unexpected,
        })

    tp = len(matches)
    fn = len(unmatched_expected)
    fp = len(unmatched_actual)

    if (tp + fp) == 0 or (tp + fn) == 0:
        precision = recall = f1 = None
        available, label = False, "Insufficient benchmark data"
    else:
        precision = tp / (tp + fp)
        recall = tp / (tp + fn)
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
        available, label = True, "Evaluated"

    return BenchmarkResult(
        available=available,
        label=label,
        cases=len(EXPECTED_FINDINGS) + len(CLEAN_FIXTURES),
        expected_count=len(EXPECTED_FINDINGS),
        clean_count=len(CLEAN_FIXTURES),
        detected_count=len(actual_findings),
        true_positives=tp,
        true_negatives=true_negatives,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 3) if precision is not None else None,
        recall=round(recall, 3) if recall is not None else None,
        f1=round(f1, 3) if f1 is not None else None,
        runtime_seconds=round(runtime, 4),
        matches=matches,
        clean_checks=clean_checks,
        unmatched_expected=unmatched_expected,
        unmatched_actual=[
            {"title": f["title"], "category": f["category"], "file": f.get("file")} for f in unmatched_actual
        ],
    ).__dict__


def run_benchmark() -> dict:
    if not FIXTURES_DIR.exists():
        return BenchmarkResult(
            available=False, label="Insufficient benchmark data",
            cases=0, expected_count=0, clean_count=0, detected_count=0,
            true_positives=0, true_negatives=0, false_positives=0, false_negatives=0,
            precision=None, recall=None, f1=None, runtime_seconds=0.0,
        ).__dict__

    start = time.time()
    result = analyzer_main.run_analysis(str(FIXTURES_DIR))
    runtime = time.time() - start

    actual_findings = result.get("findings", [])
    return _evaluate_findings(actual_findings, FIXTURES_DIR, runtime)
