from __future__ import annotations

from collections import Counter
from pathlib import (
    Path,
    PurePosixPath,
)


def summarize_extensions(paths: list[str]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for raw in paths:
        suffix = PurePosixPath(Path(raw).as_posix()).suffix.lower()
        counts[suffix or "<none>"] += 1
    return dict(counts)
