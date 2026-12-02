"""
main.py — orchestrates the real analysis pipeline:

    repository → scanner → complexity/duplication/dependencies/structure
               → structured findings → RepoPulse Score → optimization plan

Every module here is called against the actual scanned files. Nothing in
this file invents data; if a stage has nothing to report, it reports
nothing, and the API/UI are responsible for showing honest empty states.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import complexity, dependencies, duplication, structure, pulse_score
from .scanner import scan_repository

SUPPORTED_LANGUAGES = ["Python", "JavaScript", "TypeScript", "HTML", "CSS", "Java", "C", "C++"]

PRIORITY_BY_SEVERITY = {"critical": "Critical", "warning": "Recommended", "info": "Cleanup"}


def _rank_findings(findings: list[dict]) -> list[dict]:
    """Order findings by overall impact (severity tier, impact score, deterministic tie-breakers)."""
    return sorted(
        findings,
        key=lambda f: (
            pulse_score.SEVERITY_ORDER.get(f.get("severity"), 3),
            -float(f.get("impact_score", pulse_score.IMPACT_BASE.get(f.get("severity", "info"), 0.0))),
            f.get("file") or "",
            f.get("line") if f.get("line") is not None else 0,
            f.get("title") or "",
        ),
    )


def _assign_ids(findings: list[dict]) -> list[dict]:
    for i, finding in enumerate(findings):
        finding["id"] = f"F{i + 1:04d}"
        finding["status"] = "open"
        finding["priority"] = PRIORITY_BY_SEVERITY.get(finding.get("severity"), "Cleanup")
    return findings


def run_analysis(repo_path: str) -> dict:
    scan = scan_repository(repo_path)

    if not scan.valid:
        return {
            "scan_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "repository": {"path": repo_path, "valid": False, "error": scan.error},
            "metrics": None,
            "findings": [],
            "pulse_score": None,
            "optimization_plan": None,
            "file_tree": [],
        }

    if scan.total_files == 0:
        return {
            "scan_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "repository": {"path": scan.root, "valid": True, "error": scan.error},
            "metrics": {
                "total_files": 0, "total_lines": 0, "total_size_bytes": 0,
                "language_breakdown": {}, "max_depth": scan.max_depth,
            },
            "findings": [],
            "pulse_score": pulse_score.calculate([], 0, 0).__dict__,
            "optimization_plan": {"critical": [], "recommended": [], "cleanup": []},
            "file_tree": [],
        }

    complexity_result = complexity.analyze(scan.files)
    duplication_result = duplication.analyze(scan.files)
    dependency_result = dependencies.analyze(scan.files)
    structure_result = structure.analyze(scan.files, complexity_result.functions, scan.max_depth)

    all_findings = (
        complexity_result.findings
        + duplication_result.findings
        + dependency_result.findings
        + structure_result.findings
    )
    all_findings = _rank_findings(all_findings)
    all_findings = _assign_ids(all_findings)

    pulse = pulse_score.calculate(all_findings, scan.total_files, scan.total_lines)
    gains = pulse_score.estimate_score_gains(all_findings, scan.total_files, scan.total_lines)
    for finding, gain in zip(all_findings, gains):
        finding["estimated_score_gain"] = gain

    optimization_plan = {
        "critical": [f for f in all_findings if f["priority"] == "Critical"],
        "recommended": [f for f in all_findings if f["priority"] == "Recommended"],
        "cleanup": [f for f in all_findings if f["priority"] == "Cleanup"],
    }

    file_tree = _build_file_tree(scan.root, scan.files)

    return {
        "scan_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "repository": {
            "path": scan.root,
            "name": Path(scan.root).name or scan.root,
            "valid": True,
            "error": scan.error,
        },
        "metrics": {
            "total_files": scan.total_files,
            "total_lines": scan.total_lines,
            "total_size_bytes": scan.total_size_bytes,
            "language_breakdown": scan.language_breakdown,
            "max_depth": scan.max_depth,
            "function_count": len(complexity_result.functions),
            "oversized_file_count": len(complexity_result.oversized_files),
            "duplicate_group_count": len(duplication_result.groups),
            "duplicate_line_total": duplication_result.duplicate_line_total,
            "import_count": len(dependency_result.imports),
        },
        "findings": all_findings,
        "pulse_score": pulse.__dict__,
        "optimization_plan": optimization_plan,
        "file_tree": file_tree,
    }


def _build_file_tree(root: str, files) -> list[dict]:
    """Build a nested tree structure (list of nodes) from real scanned files."""
    tree: dict = {}
    for file in files:
        parts = file.rel_path.split("/")
        cursor = tree
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {"__type__": "dir", "__children__": {}})["__children__"]
        cursor[parts[-1]] = {
            "__type__": "file", "line_count": file.line_count,
            "size_bytes": file.size_bytes, "language": file.language,
            "path": file.rel_path,
        }

    def to_list(node: dict) -> list[dict]:
        items = []
        for name, value in sorted(node.items(), key=lambda kv: (kv[1].get("__type__") != "dir", kv[0])):
            if value.get("__type__") == "dir":
                items.append({
                    "name": name, "type": "directory",
                    "children": to_list(value["__children__"]),
                })
            else:
                items.append({
                    "name": name, "type": "file", "path": value["path"],
                    "line_count": value["line_count"], "size_bytes": value["size_bytes"],
                    "language": value["language"],
                })
        return items

    return to_list(tree)
