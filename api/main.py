"""
api/main.py — RepoPulse backend.

Exposes the real analysis pipeline over HTTP and serves the frontend.
Scan results are kept in an in-memory store (fine for a single-user
demo; documented as a limitation in the README). GitHub clones are kept on disk
while the server runs so the Codebase Explorer can read them, and are deleted on startup.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analyzer.main import run_analysis, SUPPORTED_LANGUAGES  # noqa: E402
from analyzer.benchmark import run_benchmark  # noqa: E402
from api.ai_service import get_ai_status, explain_findings, generate_overview, chat_reply  # noqa: E402

CLONE_ROOT = Path(tempfile.gettempdir()) / "repopulse_clones"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Scan results live in memory only, so clones from a previous run are orphaned: remove them.
    shutil.rmtree(CLONE_ROOT, ignore_errors=True)
    yield


app = FastAPI(title="RepoPulse API", lifespan=lifespan)

# The frontend is served from this same origin; only allow localhost origins so an
# arbitrary website can't drive a locally-running scanner.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["*"],
    allow_headers=["*"],
)

# scan_id -> full analysis result (in-memory; see README for limitations)
SCANS: dict[str, dict] = {}
OVERVIEW_CACHE: dict[str, dict] = {}
LATEST_SCAN_ID: str | None = None

GITHUB_URL_RE = re.compile(r"^https://github\.com/([\w.\-]+)/([\w.\-]+?)(?:\.git)?/?$")


class ScanRequest(BaseModel):
    path: str


class GitHubScanRequest(BaseModel):
    url: str


@app.get("/api/status")
def status():
    return {
        "ai": get_ai_status(),
        "github": (
            {"connected": True, "message": "GitHub scanning available (public repositories, read-only clone)"}
            if shutil.which("git")
            else {"connected": False, "message": "GitHub scanning unavailable — git is not installed or not on PATH."}
        ),
        "supported_languages": SUPPORTED_LANGUAGES,
        "local_scanning": {"available": True},
    }


@app.post("/api/scan")
def create_scan(req: ScanRequest):
    global LATEST_SCAN_ID
    if not req.path or not req.path.strip():
        raise HTTPException(status_code=400, detail="A repository path is required.")

    result = run_analysis(req.path.strip())
    SCANS[result["scan_id"]] = result
    LATEST_SCAN_ID = result["scan_id"]
    return result


@app.post("/api/scan/github")
def create_scan_from_github(req: GitHubScanRequest):
    """
    Clones a public GitHub repository (shallow, read-only) into a local temp
    directory and runs the exact same real analyzer against it. Nothing about
    the analysis differs from a local scan — only how the code got to disk.
    """
    global LATEST_SCAN_ID
    url = (req.url or "").strip()
    match = GITHUB_URL_RE.match(url)
    if not match:
        raise HTTPException(
            status_code=400,
            detail="That doesn't look like a GitHub repository URL. Expected format: https://github.com/owner/repo",
        )

    owner, repo = match.group(1), match.group(2)
    CLONE_ROOT.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=f"{owner}__{repo}__", dir=str(CLONE_ROOT)))

    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", f"https://github.com/{owner}/{repo}.git", str(dest)],
            capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        shutil.rmtree(dest, ignore_errors=True)
        raise HTTPException(status_code=504, detail="Cloning timed out after 60 seconds. The repository may be too large.")
    except FileNotFoundError:
        shutil.rmtree(dest, ignore_errors=True)
        raise HTTPException(status_code=500, detail="git is not installed or not on PATH, so GitHub scanning is unavailable.")

    if proc.returncode != 0:
        stderr = proc.stderr.strip()
        if "Authentication" in stderr or "could not read Username" in stderr or "repository not found" in stderr.lower():
            detail = "Unable to clone this repository. It may be private, or the URL may be incorrect."
        else:
            detail = f"git clone failed: {stderr[-300:] if stderr else 'unknown error'}"
        shutil.rmtree(dest, ignore_errors=True)
        raise HTTPException(status_code=400, detail=detail)

    result = run_analysis(str(dest))
    result["repository"]["source"] = "github"
    result["repository"]["url"] = f"https://github.com/{owner}/{repo}"
    result["repository"]["name"] = repo
    SCANS[result["scan_id"]] = result
    LATEST_SCAN_ID = result["scan_id"]
    return result


@app.get("/api/scan/latest")
def latest_scan():
    if LATEST_SCAN_ID is None:
        raise HTTPException(status_code=404, detail="No scan has been run yet.")
    return SCANS[LATEST_SCAN_ID]


@app.get("/api/scan/{scan_id}")
def get_scan(scan_id: str):
    result = SCANS.get(scan_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return result


@app.get("/api/scan/{scan_id}/file")
def get_file_content(scan_id: str, path: str):
    """Return the real source of one scanned file, for the Codebase Explorer."""
    result = SCANS.get(scan_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Scan not found.")

    root = Path(result["repository"]["path"]).resolve()
    target = (root / path).resolve()

    # Prevent path traversal outside the scanned repository.
    if not target.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Invalid file path.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found in this scan.")

    try:
        content = target.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        raise HTTPException(status_code=500, detail="Unable to read file.")

    max_chars = 40_000
    truncated = len(content) > max_chars
    return {
        "path": path,
        "content": content[:max_chars],
        "truncated": truncated,
    }


@app.get("/api/benchmark")
def benchmark():
    """
    Runs the real analysis engine against labeled fixture files (analyzer/fixtures/)
    and returns precision/recall/F1 against manually-labeled ground truth. Computed
    live on every call — never cached or hardcoded.
    """
    return run_benchmark()


class AIRequest(BaseModel):
    scan_id: str


@app.post("/api/ai/explain")
def ai_explain(req: AIRequest):
    result = SCANS.get(req.scan_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return explain_findings(result)


def _get_cached_overview(scan_id: str) -> dict | None:
    try:
        cached = OVERVIEW_CACHE.get(scan_id)
        if isinstance(cached, dict) and cached.get("available") is True and cached.get("overview"):
            return dict(cached)
    except Exception:
        return None
    return None


def _set_cached_overview(scan_id: str, overview: dict) -> None:
    try:
        if isinstance(overview, dict) and overview.get("available") is True and overview.get("overview"):
            OVERVIEW_CACHE[scan_id] = dict(overview)
    except Exception:
        pass


@app.post("/api/ai/overview")
def ai_overview(req: AIRequest):
    result = SCANS.get(req.scan_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    cached = _get_cached_overview(req.scan_id)
    if cached is not None:
        return cached
    overview = generate_overview(result)
    _set_cached_overview(req.scan_id, overview)
    return overview


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    scan_id: str
    message: str
    history: list[ChatMessage] = []


@app.post("/api/ai/chat")
def ai_chat(req: ChatRequest):
    result = SCANS.get(req.scan_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Scan not found.")
    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="Message is required.")
    history = [{"role": m.role, "content": m.content} for m in req.history]
    return chat_reply(result, req.message.strip(), history)


# Serve the frontend as static files, mounted last so /api routes take priority.
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
