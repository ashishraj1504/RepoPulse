"""
structure.py — folder/project structure analysis.

Looks at directory depth, files concentrated in single directories, and
files that define an unusually large number of functions (a proxy for
"doing too much in one place").
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .pulse_score import IMPACT_BASE
from .scanner import ScannedFile
from .complexity import FunctionInfo

MAX_REASONABLE_DEPTH = 6
MAX_FILES_PER_DIR = 20
MAX_FUNCTIONS_PER_FILE = 15


@dataclass
class StructureResult:
    directory_file_counts: dict[str, int] = field(default_factory=dict)
    max_depth: int = 0
    findings: list[dict] = field(default_factory=list)


def analyze(files: list[ScannedFile], functions: list[FunctionInfo], max_depth: int) -> StructureResult:
    result = StructureResult(max_depth=max_depth)

    dir_counts: dict[str, int] = defaultdict(int)
    for file in files:
        parts = file.rel_path.split("/")
        directory = "/".join(parts[:-1]) or "."
        dir_counts[directory] += 1
    result.directory_file_counts = dict(dir_counts)

    if max_depth > MAX_REASONABLE_DEPTH:
        depth_impact = IMPACT_BASE["warning"] + min(max(max_depth / MAX_REASONABLE_DEPTH - 1.0, 0.0), 3.0) * 12.0
        result.findings.append({
            "title": f"Deeply nested project structure ({max_depth} levels)",
            "category": "Structure",
            "severity": "warning",
            "file": None,
            "line": None,
            "explanation": (
                f"This repository nests folders {max_depth} levels deep, above the "
                f"guideline of {MAX_REASONABLE_DEPTH}. Deep nesting makes files harder to find."
            ),
            "suggested_action": "Flatten the folder hierarchy where possible.",
            "impact_score": round(depth_impact, 1),
        })

    for directory, count in dir_counts.items():
        if count > MAX_FILES_PER_DIR:
            dir_impact = IMPACT_BASE["info"] + min(max(count / MAX_FILES_PER_DIR - 1.0, 0.0), 3.0) * 6.0
            result.findings.append({
                "title": f"Directory with many files: {directory}",
                "category": "Structure",
                "severity": "info",
                "file": directory,
                "line": None,
                "explanation": (
                    f"`{directory}` contains {count} files, above the guideline of "
                    f"{MAX_FILES_PER_DIR}. This can indicate that responsibilities "
                    f"aren't well separated into sub-modules."
                ),
                "suggested_action": "Consider grouping related files into sub-folders.",
                "impact_score": round(dir_impact, 1),
            })

    functions_per_file: dict[str, int] = defaultdict(int)
    for fn in functions:
        functions_per_file[fn.file] += 1

    for file_path, count in functions_per_file.items():
        if count > MAX_FUNCTIONS_PER_FILE:
            fn_impact = IMPACT_BASE["warning"] + min(max(count / MAX_FUNCTIONS_PER_FILE - 1.0, 0.0), 3.0) * 12.0
            result.findings.append({
                "title": f"Concentrated functionality: {file_path}",
                "category": "Structure",
                "severity": "warning",
                "file": file_path,
                "line": None,
                "explanation": (
                    f"`{file_path}` defines {count} functions, above the guideline of "
                    f"{MAX_FUNCTIONS_PER_FILE}. A single file handling many responsibilities "
                    f"is harder to maintain."
                ),
                "suggested_action": "Split this file by responsibility into smaller modules.",
                "impact_score": round(fn_impact, 1),
            })

    return result
