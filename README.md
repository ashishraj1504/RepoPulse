# RepoPulse

> **Take your codebase's pulse.** Scan any local folder or public GitHub repository, measure maintainability with deterministic static analysis, and get a transparent **0–100 RepoPulse Score**—with optional Google Gemini AI to explain what the numbers mean.

Modern AI coding assistants make it fast to generate software, but codebases can quietly accumulate oversized files, deeply nested functions, duplicated blocks, dependency clutter, and tangled folder structures. RepoPulse surfaces those issues clearly, ranks them by impact, estimates how much each fix improves your score, and lets you jump straight to the exact line of code.

**Core principle: Measure first. Interpret second.** Every metric, finding, and score is computed deterministically from your source code—never invented by an AI.

---

## Key Features

- **Local & Public GitHub Scanning** — Analyze any local directory or paste a public GitHub URL (read-only shallow clone; requires `git` on `PATH`). Automatically skips generated/unnecessary files such as `node_modules`, `.venv`, lockfiles (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, etc.), and minified assets (`*.min.js`, `*.min.css`).
- **Multi-Category Static Analysis**
  - **Complexity**: Oversized files, long functions, deep control-flow nesting, high cyclomatic branching, and long parameter lists. Multiple issues on the same function are grouped into a single finding with all reasons listed.
  - **Duplication**: Line-window hashing to detect near-identical blocks repeated across or within files.
  - **Dependencies**: Multi-line and single-line import extraction, possibly-unused import heuristics, and widely-used dependency detection.
  - **Structure**: Folder nesting depth, directory file concentration, and files defining too many functions.
- **Prioritized Optimization Plan** — Groups findings into **Critical**, **Recommended**, and **Cleanup** tiers ranked by impact, with deterministic **estimated score improvements** (e.g. `+4 points`) calculated directly from severity weights.
- **Interactive Codebase Explorer** — Browse the scanned repository tree, or click any finding to jump directly to the file and highlight the flagged line.
- **Grounded AI Interpretation (Optional)** — Powered by Google Gemini (with Anthropic fallback):
  - **Quick AI Summary** on the Optimization Plan page.
  - **AI Overview** narrative report (cached per scan).
  - **Ask RepoPulse** Q&A chat grounded strictly in the current scan's metrics and findings.
- **Live Evaluation Benchmark** — Measures detector **precision**, **recall**, and **F1** against 14 labeled benchmark cases (10 deliberate-issue cases + 4 clean code fixtures across Python and JavaScript).

---

## Architecture & Workflow

```text
Local Path / Public GitHub URL
              │
              ▼
       Scanner (analyzer/scanner.py)
              │
              ▼
  Complexity · Duplication · Dependencies · Structure
              │
              ▼
  Grouped & Impact-Ranked Findings ──► RepoPulse Score (0–100)
              │                                    │
              ▼                                    ▼
  Interactive Dashboard ◄────────── Optimization Plan (+Score Gain)
              │
              ▼
  Optional AI Layer (Quick Summary · Cached AI Overview · Ask RepoPulse)
```

---

## RepoPulse Score

A transparent, deterministic **0–100** health score (**higher is healthier**), calculated strictly from unique findings without double-counting overlapping function issues:

```text
raw_penalty = critical*15 + warning*3 + info*0.5
size_factor = max(total_lines / 500, 1)
penalty     = min(round(raw_penalty / size_factor), 100)
pulse_score = 100 - penalty
```

| Score | Status |
|---|---|
| `85–100` | **Healthy** |
| `60–84` | **Stable** |
| `30–59` | **At Risk** |
| `0–29` | **Critical** |

The `size_factor` normalizes penalties per 500 lines of code so larger repositories are evaluated by issue density rather than raw size. If no scannable source files are found, no score is produced (`"Not enough data"`).

### Validation on Open-Source Repositories

The scoring weights were validated against 7 well-known open-source repositories spanning compact libraries and large, complex codebases (shallow clones at default branch `HEAD`):

| Repository | Files | Lines | Findings (`C / W / I`) | Score (`8 / 3 / 1`) | Score (`15 / 3 / 0.5`) |
|---|---:|---:|---|---:|---:|
| `psf/requests` | 39 | 12,077 | `7 / 44 / 65` | 90 (Healthy) | **89 (Healthy)** |
| `pallets/click` | 91 | 30,484 | `17 / 137 / 119` | 89 (Healthy) | **88 (Healthy)** |
| `celery/celery` | 463 | 135,554 | `78 / 802 / 363` | 87 (Healthy) | **86 (Healthy)** |
| `pallets/flask` | 105 | 18,889 | `12 / 117 / 79` | 86 (Healthy) | **85 (Healthy)** |
| `encode/httpx` | 62 | 17,817 | `13 / 165 / 57` | 82 (Stable) | **80 (Stable)** |
| `expressjs/express` | 154 | 22,137 | `28 / 174 / 14` | 83 (Stable) | **79 (Stable)** |
| `ytdl-org/youtube-dl` | 904 | 168,902 | `351 / 817 / 1371` | 80 (Stable) | **75 (Stable)** |

**Key findings from validation:**
- **Reducing `info` weight (`1` → `0.5`)**: In `psf/requests`, 65 informational findings previously penalized the score (`2.69`) more than all 7 critical findings combined (`2.32`). Lowering `info` to `0.5` prevents low-confidence heuristics from outweighing real structural or complexity issues.
- **Raising `critical` weight (`8` → `15`)**: Establishing a `5:1` critical-to-warning ratio properly orders `encode/httpx` (`0.36` criticals/500 lines → `80`) above `expressjs/express` (`0.63` criticals/500 lines → `79`) and separates `ytdl-org/youtube-dl` (`351` criticals → `75`) from cleaner libraries (`85–89`).
- **Size normalization**: Large modular codebases such as `celery/celery` (`135,554` lines) maintain a Healthy score (`86`) because their critical density (`0.29` per 500 lines) matches smaller libraries like `requests` (`0.29`) and `click` (`0.28`), with complexity concentrated in specific core modules.

---

## Quick Start

### 1. Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure AI (Optional)

Scanning, scoring, Codebase Explorer, Optimization Plan, and the Evaluation benchmark all work without an API key. To enable **Quick AI Summary**, **AI Overview**, and **Ask RepoPulse**, get a key from [Google AI Studio](https://aistudio.google.com/apikey) and add it to `.env` in the repository root:

```env
GEMINI_API_KEY=your_api_key_here
```

Or export it in your shell:

```bash
# macOS / Linux
export GEMINI_API_KEY=your_api_key_here
```

```cmd
:: Windows CMD
set GEMINI_API_KEY=your_api_key_here
```

Optional environment variables:
- `GEMINI_MODEL` — defaults to `gemini-3-flash-preview` (with automatic fallback to `gemini-flash-lite-latest` and `gemini-flash-latest` on transient overload/timeouts when unset).
- `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` — optional fallback provider.
- `AI_PROVIDER=gemini|anthropic` — force a specific provider.

> **Security note:** Never commit `.env` or any API key. `.env` and `.env.*` are excluded in `.gitignore`.

### 3. Run the Application

```bash
python -m uvicorn api.main:app --reload --port 8000
```

Or on macOS/Linux (Git Bash):
```bash
./run.sh
```

Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in your browser.

---

## Testing & Evaluation

Run the unit test suite:

```bash
python -m unittest discover -s tests -v
```

- **Unit tests** (`tests/`): Covers scanner exclusions, Python nested-function boundaries, scoring weights & deduplication, benchmark precision/recall on clean + problematic fixtures, AI `.env` loading & fallback, and per-scan AI Overview caching (`18` tests).
- **Live benchmark**: Available in the UI under **Evaluation** or via `GET /api/benchmark` (`14` cases: `10` labeled issues + `4` clean code fixtures; `precision = 1.0`, `recall = 1.0`, `f1 = 1.0`).

---

## Tech Stack & Language Support

- **Backend**: Python 3, FastAPI, Uvicorn, Pydantic, httpx
- **Frontend**: Vanilla HTML, CSS, and JavaScript (no build step)
- **Static Analysis**:
  - **Python**: Exact `ast` module analysis (function boundaries excluding inner functions, nesting depth, cyclomatic complexity, multi-line & aliased imports).
  - **JavaScript, TypeScript, Java, C, C++**: Comment/string/template-aware brace and control-flow heuristics (explicitly labeled as heuristic in findings).
  - **HTML, CSS / SCSS**: Scanned for file counts, sizes, and duplication.
  - **Duplication**: Normalized line-window SHA-1 hashing (`CHUNK_SIZE = 6`).

---

## Project Structure

```text
RepoPulse/
├── analyzer/           # Core static analysis engine
│   ├── scanner.py      # Filesystem traversal & generated-file exclusions
│   ├── complexity.py   # AST (Python) & heuristic (JS/TS/Java/C/C++) complexity
│   ├── duplication.py  # Line-window duplicate block detector
│   ├── dependencies.py # Import extraction & unused/heavy dependency checks
│   ├── structure.py    # Directory depth, file concentration, function density
│   ├── pulse_score.py  # Deterministic 0–100 score & score-gain estimator
│   ├── main.py         # Pipeline orchestration, impact ranking, optimization plan
│   ├── benchmark.py    # Live precision/recall/F1 evaluation harness
│   └── fixtures/       # Labeled problematic and clean benchmark fixtures
├── api/
│   ├── main.py         # FastAPI endpoints, GitHub shallow clone, overview cache
│   └── ai_service.py   # Grounded Gemini/Anthropic integration & .env loader
├── frontend/
│   ├── index.html      # Single-page app entry point
│   ├── app.js          # Dashboard, Findings, Explorer, Optimization, AI, Evaluation
│   └── styles.css      # Editorial UI theme & responsive layout
├── tests/              # Unit test suite (unittest)
├── requirements.txt
└── run.sh
```

---

## Limitations

- GitHub scanning supports **public repositories only** (requires `git`).
- Scan results and AI overview caches live in memory and reset on server restart; cloned GitHub repositories are stored temporarily while running and cleaned up on startup.
- Python receives full AST analysis; JS/TS/Java/C/C++ use lightweight heuristics.
- Thresholds (e.g., 400-line files, 60-line functions, nesting depth 4, cyclomatic complexity 10) are fixed rules.
- RepoPulse measures general maintainability and reports/explains issues—it does not modify or rewrite your code.
