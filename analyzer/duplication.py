"""
duplication.py — lightweight duplicate-block detector.

Not an enterprise-grade clone detector: it slides a window of CHUNK_SIZE
normalized lines over every file, hashes each window, and finds windows that
recur elsewhere (in another file, or a non-overlapping spot in the same file).
Consecutive duplicated windows are then merged into a single duplicated BLOCK,
so one long clone is reported once instead of once per sliding window.

Each distinct file containing a duplicated block gets its own finding, so the
finding shows up next to every file that needs fixing.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field

from .pulse_score import IMPACT_BASE
from .scanner import ScannedFile

CHUNK_SIZE = 6          # consecutive meaningful lines per window
MIN_LINE_LENGTH = 4     # ignore near-empty lines when normalizing


def _normalize(line: str) -> str:
    return line.strip()


@dataclass
class DuplicateGroup:
    signature: str
    line_count: int
    occurrences: list[dict]  # [{file, start_line, end_line}]


@dataclass
class DuplicationResult:
    groups: list[DuplicateGroup] = field(default_factory=list)
    duplicate_line_total: int = 0
    findings: list[dict] = field(default_factory=list)


def _merge_runs(indices: list[int]) -> list[tuple[int, int]]:
    """Merge consecutive window indices into (first, last) runs."""
    runs: list[tuple[int, int]] = []
    start = prev = indices[0]
    for idx in indices[1:]:
        if idx == prev + 1:
            prev = idx
            continue
        runs.append((start, prev))
        start = prev = idx
    runs.append((start, prev))
    return runs


def analyze(files: list[ScannedFile]) -> DuplicationResult:
    chunk_index: dict[str, list[tuple[str, int]]] = defaultdict(list)
    meaningful_by_file: dict[str, list[tuple[int, str]]] = {}

    for file in files:
        meaningful = [
            (i, _normalize(line)) for i, line in enumerate(file.lines)
            if len(_normalize(line)) >= MIN_LINE_LENGTH
        ]
        meaningful_by_file[file.rel_path] = meaningful
        if len(meaningful) < CHUNK_SIZE:
            continue
        for start in range(len(meaningful) - CHUNK_SIZE + 1):
            text = "\n".join(l for _, l in meaningful[start:start + CHUNK_SIZE])
            digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
            chunk_index[digest].append((file.rel_path, start))

    # Windows that genuinely recur (ignoring overlapping hits inside one file).
    duplicated: dict[str, dict[int, str]] = defaultdict(dict)  # file -> {window_idx: digest}
    for digest, hits in chunk_index.items():
        if len(hits) < 2:
            continue
        kept: list[tuple[str, int]] = []
        last_idx: dict[str, int] = {}
        for file_path, idx in sorted(hits):
            if file_path in last_idx and idx < last_idx[file_path] + CHUNK_SIZE:
                continue
            last_idx[file_path] = idx
            kept.append((file_path, idx))
        if len(kept) < 2:
            continue
        for file_path, idx in kept:
            duplicated[file_path][idx] = digest

    # Merge consecutive windows into blocks, then group matching blocks.
    blocks_by_group: dict[str, list[dict]] = defaultdict(list)
    for file_path, windows in duplicated.items():
        meaningful = meaningful_by_file[file_path]
        for first, last in _merge_runs(sorted(windows)):
            line_count = last - first + CHUNK_SIZE
            blocks_by_group[windows[first][:10]].append({
                "file": file_path,
                "start_line": meaningful[first][0] + 1,
                "end_line": meaningful[last + CHUNK_SIZE - 1][0] + 1,
                "line_count": line_count,
            })

    result = DuplicationResult()
    for signature, blocks in sorted(blocks_by_group.items()):
        if len(blocks) < 2:
            continue
        blocks.sort(key=lambda b: (b["file"], b["start_line"]))
        line_count = max(b["line_count"] for b in blocks)
        result.groups.append(DuplicateGroup(
            signature=signature, line_count=line_count,
            occurrences=[{k: b[k] for k in ("file", "start_line", "end_line")} for b in blocks[:6]],
        ))
        result.duplicate_line_total += sum(b["line_count"] for b in blocks)

        files_involved = sorted({b["file"] for b in blocks})
        severity = "warning" if len(blocks) <= 3 else "critical"
        impact_score = IMPACT_BASE[severity] + min(line_count / 10.0, 3.0) * 8.0 + min(len(blocks), 6) * 4.0
        reported: set[str] = set()
        for block in blocks:
            if block["file"] in reported:
                continue
            reported.add(block["file"])
            others = [f for f in files_involved if f != block["file"]]
            where = (f"also in {', '.join(others[:3])}{'…' if len(others) > 3 else ''}"
                     if others else "repeated elsewhere in this file")
            result.findings.append({
                "title": f"Duplicated block ({line_count} lines, {len(blocks)} occurrences)",
                "category": "Duplication",
                "severity": severity,
                "file": block["file"],
                "line": block["start_line"],
                "explanation": (
                    f"A near-identical block of about {line_count} lines starts here "
                    f"(lines {block['start_line']}-{block['end_line']}) and appears "
                    f"{len(blocks)} times in total — {where}."
                ),
                "suggested_action": "Extract the shared logic into a single reusable function or module.",
                "impact_score": round(impact_score, 1),
            })

    return result
