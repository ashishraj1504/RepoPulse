# RepoPulse

> **Take your codebase's pulse.** RepoPulse scans a real repository, measures its health with static analysis, and gives it a **RepoPulse Score** from 0 to 100. AI only explains the results.

AI coding tools make it easy to generate a lot of software quickly, and codebases can pick up oversized files, duplicated code, dependency clutter, and tangled structure along the way. RepoPulse measures that, turns it into a single score, and produces a prioritized optimization plan.

The core idea: **Measure first. Interpret second.** The analysis engine does the measuring. AI (Google Gemini) is an optional layer that explains what was measured.

---

## RepoPulse Score

A deterministic score from **0 to 100 — higher is healthier.** It is computed only from the findings the analyzer produces, never by an AI.

```text
raw_penalty = critical*15 + warning*3 + info*0.5
size_factor = max(total_lines / 500, 1)
penalty     = min(round(raw_penalty / size_factor), 100)
pulse_score = 100 - penalty
```

| Score | Status   |
|-------|----------|
| 85–100 | Healthy  |
| 60–84  | Stable   |
| 30–59  | At Risk  |
| 0–29   | Critical |

The size factor normalizes by codebase size so larger repositories aren't punished just for having more code. If there are no scannable files, no score is produced ("Not enough data").

### Scoring validation on open-source repositories

RepoPulse was validated against 7 open-source repositories spanning clean libraries and large/complex codebases (shallow clones at default branch HEAD):

| Repository | Files | Lines | Findings (`C / W / I`) | Score (`8 / 3 / 1`) | Score (`15 / 3 / 0.5`) |
|---|---:|---:|---|---:|---:|
| `psf/requests` | 39 | 12,077 | `7 / 44 / 65` | 90 (Healthy) | 89 (Healthy) |
| `pallets/click` | 91 | 30,484 | `17 / 137 / 119` | 89 (Healthy) | 88 (Healthy) |
| `celery/celery` | 463 | 135,554 | `78 / 802 / 363` | 87 (Healthy) | 86 (Healthy) |
| `pallets/flask` | 105 | 18,889 | `12 / 117 / 79` | 86 (Healthy) | 85 (Healthy) |
| `encode/httpx` | 62 | 17,817 | `13 / 165 / 57` | 82 (Stable) | 80 (Stable) |
| `expressjs/express` | 154 | 22,137 | `28 / 174 / 14` | 83 (Stable) | 79 (Stable) |
| `ytdl-org/youtube-dl` | 904 | 168,902 | `351 / 817 / 1371` | 80 (Stable) | 75 (Stable) |

**Observations from validation:**
- **Informational weight (`1` → `0.5`)**: In `psf/requests`, 65 `info` findings (mostly heuristic unused-import notes and parameter counts) produced `2.69` penalty points—more than all 7 `critical` findings combined (`2.32`). In `ytdl-org/youtube-dl`, 1,371 `info` findings added `4.06` penalty points. Lowering `info` to `0.5` keeps low-confidence heuristics from outweighing real structural/complexity issues.
- **Critical weight (`8` → `15`)**: Under `8 / 3 / 1`, `expressjs/express` (`0.63` criticals per 500 lines, `28` critical findings) scored higher (`83`) than `encode/httpx` (`82`, `0.36` criticals per 500 lines), and `ytdl-org/youtube-dl` (`1.04` criticals per 500 lines, `351` critical findings) scored `80`—only 2 points below `httpx`. Increasing `critical` from `8` to `15` establishes a `5:1` ratio over `warning`, ordering `httpx` (`80`) above `express` (`79`) and separating `youtube-dl` (`75`) cleanly from clean libraries (`85–89`).
- **Size normalization behavior**: Large multi-module repositories like `celery/celery` (`135,554` lines) score `86` despite `78` critical findings because their *density* of critical issues (`0.29` per 500 lines) matches smaller libraries like `requests` (`0.29`) and `click` (`0.28`), with hotspots concentrated in core modules rather than spread uniformly across all 463 files.

---

## Features

- **Local and GitHub scanning** — point at a folder, or paste a public GitHub URL (shallow, read-only clone).
- **Analysis** — oversized files/functions, nesting depth, branching complexity, long parameter lists, duplicated blocks, possibly-unused imports, and folder/file structure.
- **Dashboard** — Codebase Vitals, Diagnostic Findings, Codebase Explorer, Optimization Plan.
- **AI Overview and Ask RepoPulse** — natural-language explanations grounded strictly in the scan's real findings.
- **Benchmark** — precision/recall/F1 of the detector against manually labeled fixtures, computed live.

## How it works

```text
Local path / GitHub URL
          ↓
       Scanner
          ↓
 Complexity · Duplication · Dependencies · Structure
          ↓
   Structured findings
          ↓
   RepoPulse Score → Optimization Plan → Dashboard
          ↓
 AI Overview + Ask RepoPulse (optional, grounded in the findings)
```

## AI setup

AI Overview and Ask RepoPulse need a Google Gemini API key (`GEMINI_API_KEY`, get one at https://aistudio.google.com/apikey). Without it, scanning and scoring still work and the AI features report that they are unavailable.

Windows CMD:
```cmd
set GEMINI_API_KEY=your_api_key_here
```
macOS/Linux:
```bash
export GEMINI_API_KEY=your_api_key_here
```
Optional settings: `GEMINI_MODEL` (default `gemini-flash-latest`) to pick a specific model, and `ANTHROPIC_API_KEY` as a fallback provider if no Gemini key is set (`AI_PROVIDER=gemini|anthropic` forces one).

**Never commit your API key.**

## Run locally

```bash
pip install -r requirements.txt
python -m uvicorn api.main:app --reload --port 8000
```
Open http://127.0.0.1:8000. On macOS/Linux, `./run.sh` does the same inside a virtualenv. GitHub scanning needs `git` on your PATH.

## Tech stack

Python 3 · FastAPI · Uvicorn · Pydantic · httpx · vanilla HTML/CSS/JS. Python files are analyzed with the `ast` module; JavaScript, TypeScript, Java, C and C++ use brace/regex heuristics (labeled as heuristic in findings). Duplication uses line-window hashing. AI is the Google Gemini API (Anthropic optional).

## Project layout

```text
analyzer/   scanner, complexity, duplication, dependencies, structure,
            pulse_score, benchmark, fixtures/
api/        FastAPI app and AI service
frontend/   index.html, app.js, styles.css
```

## Design philosophy

The scanner says what it found; AI helps explain what it means. RepoPulse never fabricates scan results, metrics, or AI responses. When something is unavailable, it says so.

## Limitations

- GitHub scanning supports public repositories only.
- Scan results are in memory and lost on restart; GitHub clones are kept on disk while the server runs (the Codebase Explorer reads them) and deleted on startup.
- Python gets AST analysis; other languages use heuristics.
- Duplication detection is line-window hashing, not full clone detection.
- Thresholds (e.g. 400-line files, 60-line functions) are fixed rules, not learned.
- RepoPulse measures general maintainability; it can't tell AI-written code from human-written code.
- RepoPulse reports and explains problems; it doesn't rewrite your code.

## Roadmap

Score history and trend over time, README badge, CI/PR checks, private repos via GitHub OAuth, dead-code detection, broader language support.
