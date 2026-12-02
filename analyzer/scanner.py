"""
scanner.py — real filesystem scanner.

Walks a local repository path, skips irrelevant directories, and produces
a structured file inventory used by every downstream analysis module.
No fabricated data: if a repo is empty or invalid, callers get an empty
result and are expected to surface that honestly in the UI.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

IGNORED_DIRS = {
    ".git", "node_modules", "venv", ".venv", "__pycache__", "dist",
    "build", ".cache", ".next", ".pytest_cache", "coverage", ".idea",
    ".vscode", "target", "vendor", ".mypy_cache", "egg-info",
}

IGNORED_FILES = {
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "pipfile.lock",
    "cargo.lock",
    "composer.lock",
    "gemfile.lock",
    "uv.lock",
    "bun.lock",
    "bun.lockb",
}

IGNORED_FILE_SUFFIXES = (
    ".min.js",
    ".min.mjs",
    ".min.cjs",
    ".min.css",
)

LANGUAGE_BY_EXT = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".html": "HTML",
    ".css": "CSS", ".scss": "CSS", ".java": "Java", ".c": "C",
    ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cc": "C++",
}

SUPPORTED_EXTS = set(LANGUAGE_BY_EXT.keys())

# Files larger than this are skipped from line-by-line reads (still counted).
MAX_READ_BYTES = 2_000_000


@dataclass
class ScannedFile:
    abs_path: str
    rel_path: str
    ext: str
    language: str
    size_bytes: int
    line_count: int
    lines: list[str] = field(default_factory=list, repr=False)


@dataclass
class ScanResult:
    root: str
    valid: bool
    error: str | None
    files: list[ScannedFile]
    total_files: int
    total_lines: int
    total_size_bytes: int
    language_breakdown: dict[str, int]  # language -> file count
    max_depth: int


def _is_ignored(dirname: str) -> bool:
    return dirname in IGNORED_DIRS or dirname.startswith(".") and dirname not in {".", ".."}


def _is_ignored_file(filename: str) -> bool:
    lower = filename.lower()
    return lower in IGNORED_FILES or lower.endswith(IGNORED_FILE_SUFFIXES)


def scan_repository(root_path: str) -> ScanResult:
    root = Path(root_path).expanduser().resolve()

    if not root.exists():
        return ScanResult(str(root), False, "Path does not exist.", [], 0, 0, 0, {}, 0)
    if not root.is_dir():
        return ScanResult(str(root), False, "Path is not a directory.", [], 0, 0, 0, {}, 0)

    files: list[ScannedFile] = []
    language_breakdown: dict[str, int] = {}
    max_depth = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not _is_ignored(d)]

        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else len(Path(rel_dir).parts)
        max_depth = max(max_depth, depth)

        for filename in filenames:
            if _is_ignored_file(filename):
                continue

            ext = Path(filename).suffix.lower()
            if ext not in SUPPORTED_EXTS:
                continue

            abs_path = os.path.join(dirpath, filename)
            try:
                size_bytes = os.path.getsize(abs_path)
            except OSError:
                continue

            lines: list[str] = []
            if size_bytes <= MAX_READ_BYTES:
                try:
                    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                        lines = f.read().splitlines()
                except OSError:
                    continue

            language = LANGUAGE_BY_EXT[ext]
            language_breakdown[language] = language_breakdown.get(language, 0) + 1

            files.append(ScannedFile(
                abs_path=abs_path,
                rel_path=os.path.relpath(abs_path, root).replace(os.sep, "/"),
                ext=ext,
                language=language,
                size_bytes=size_bytes,
                line_count=len(lines),
                lines=lines,
            ))

    if not files:
        return ScanResult(
            str(root), True,
            "No supported source files were found in this repository.",
            [], 0, 0, 0, {}, max_depth,
        )

    total_lines = sum(f.line_count for f in files)
    total_size = sum(f.size_bytes for f in files)

    return ScanResult(
        root=str(root),
        valid=True,
        error=None,
        files=files,
        total_files=len(files),
        total_lines=total_lines,
        total_size_bytes=total_size,
        language_breakdown=language_breakdown,
        max_depth=max_depth,
    )
