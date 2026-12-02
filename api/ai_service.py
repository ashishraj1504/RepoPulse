"""
ai_service.py — AI explanation layer, kept behind a small interface so a
different provider/model could be swapped in later.

AI runs strictly AFTER static analysis: it is only ever given structured
findings that the analyzer already computed, and is used to explain and
prioritize them in plain English — never to invent metrics.

If no AI API key is set (GEMINI_API_KEY), every function returns an honest
"AI analysis unavailable" response. No AI text is ever hardcoded.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

# --- Providers -------------------------------------------------------------
# Gemini is the default. Set GEMINI_API_KEY (or GOOGLE_API_KEY). Anthropic is kept
# as an optional fallback (ANTHROPIC_API_KEY). Force one with AI_PROVIDER=gemini|anthropic.
DEFAULT_GEMINI_MODEL = "gemini-3-flash-preview"
GEMINI_FALLBACK_MODELS = ("gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-flash-latest")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-6"
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL)
PROJECT_ROOT = Path(__file__).resolve().parent.parent

SCORE_NOTE = (
    "RepoPulse Score is 0-100 where HIGHER IS HEALTHIER "
    "(Healthy >= 85, Stable >= 60, At Risk >= 30, Critical < 30). "
    "A low score means a less healthy codebase."
)

ERROR_MESSAGES = {
    "missing_key": "AI summary unavailable — configure GEMINI_API_KEY to enable AI interpretation.",
    "timeout": "AI summary unavailable — the request to the AI provider timed out. Try again.",
    "rate_limited": "AI summary unavailable — the AI provider's rate limit or quota was reached. Try again shortly.",
    "overloaded": "AI summary unavailable — the AI model is temporarily overloaded. Try again shortly.",
    "auth_error": "AI summary unavailable — the AI provider rejected the API key. Check GEMINI_API_KEY.",
    "api_error": "AI summary unavailable — the AI provider request failed.",
    "empty_findings": "No findings were reported for this scan, so there is nothing for AI to summarize.",
}


def _parse_env_line(line: str) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped[7:].strip()
    if "=" not in stripped:
        return None
    key, raw_val = stripped.split("=", 1)
    key = key.strip()
    if not key:
        return None
    val = raw_val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        val = val[1:-1]
    elif " #" in val:
        val = val.split(" #", 1)[0].rstrip()
    return key, val.strip()


def _load_env_file(env_path: Path) -> None:
    try:
        if not env_path.is_file():
            return
        content = env_path.read_text(encoding="utf-8-sig")
    except OSError:
        return
    for line in content.splitlines():
        parsed = _parse_env_line(line)
        if parsed is None:
            continue
        key, val = parsed
        if val and not (os.environ.get(key) or "").strip():
            os.environ[key] = val


def _ensure_env_loaded() -> None:
    """Load `.env` from the repository root (or cwd) without overriding env vars."""
    candidates = [PROJECT_ROOT / ".env", Path.cwd() / ".env"]
    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            continue
        seen.add(resolved)
        _load_env_file(path)


_ensure_env_loaded()


def _clean_env(name: str) -> str | None:
    val = (os.environ.get(name) or "").strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        val = val[1:-1].strip()
    return val or None


def _gemini_key() -> str | None:
    key = _clean_env("GEMINI_API_KEY") or _clean_env("GOOGLE_API_KEY")
    if key is None:
        _ensure_env_loaded()
        key = _clean_env("GEMINI_API_KEY") or _clean_env("GOOGLE_API_KEY")
    return key


def _gemini_model() -> str:
    model = _clean_env("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    if model.startswith("models/"):
        model = model[len("models/"):]
    return model or DEFAULT_GEMINI_MODEL


def _anthropic_key() -> str | None:
    key = _clean_env("ANTHROPIC_API_KEY")
    if key is None:
        _ensure_env_loaded()
        key = _clean_env("ANTHROPIC_API_KEY")
    return key


def _anthropic_model() -> str:
    return _clean_env("ANTHROPIC_MODEL") or DEFAULT_ANTHROPIC_MODEL


def _provider() -> str | None:
    _ensure_env_loaded()
    forced = (_clean_env("AI_PROVIDER") or "").lower()
    if forced == "gemini":
        return "gemini" if _gemini_key() else None
    if forced == "anthropic":
        return "anthropic" if _anthropic_key() else None
    if _gemini_key():
        return "gemini"
    if _anthropic_key():
        return "anthropic"
    return None


def get_ai_status() -> dict:
    provider = _provider()
    if provider is None:
        return {"available": False, "message": ERROR_MESSAGES["missing_key"], "provider": None}
    if provider == "gemini":
        return {"available": True, "message": f"AI provider connected ({_gemini_model()})", "provider": "Google Gemini"}
    return {"available": True, "message": "AI provider connected", "provider": "Anthropic"}


def _http_error_code(exc: httpx.HTTPStatusError) -> str:
    status = exc.response.status_code
    if status == 429:
        return "rate_limited"
    if status == 503:
        return "overloaded"
    if status in (400, 401, 403):
        # Gemini returns 400 for an invalid key ("API key not valid"); treat key problems as auth errors.
        body = exc.response.text.lower()
        if status in (401, 403) or "api key" in body or "api_key" in body:
            return "auth_error"
    return "api_error"


def _gemini_models_to_try() -> list[str]:
    explicit = _clean_env("GEMINI_MODEL")
    if explicit:
        return [_gemini_model()]
    return list(GEMINI_FALLBACK_MODELS)


def _call_gemini(system: str | None, messages: list[dict], max_tokens: int) -> tuple[str | None, str | None]:
    contents = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in messages
    ]
    # Budget extra room: Gemini 3.x models can spend part of the output budget on internal thinking.
    body: dict = {"contents": contents, "generationConfig": {"maxOutputTokens": max(max_tokens * 4, 4096)}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}

    api_key = _gemini_key() or ""
    last_error = "api_error"
    for model in _gemini_models_to_try():
        try:
            response = httpx.post(
                GEMINI_URL.format(model=model),
                headers={"x-goog-api-key": api_key, "content-type": "application/json"},
                json=body,
                timeout=45.0,
            )
            response.raise_for_status()
            data = response.json()
            candidates = data.get("candidates") or []
            parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if text:
                return text, None
            last_error = "api_error"
        except httpx.TimeoutException:
            last_error = "timeout"
        except httpx.HTTPStatusError as exc:
            last_error = _http_error_code(exc)
            if last_error == "auth_error":
                return None, last_error
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            last_error = "api_error"
    return None, last_error


def _call_anthropic(system: str | None, messages: list[dict], max_tokens: int) -> tuple[str | None, str | None]:
    body: dict = {"model": _anthropic_model(), "max_tokens": max_tokens, "messages": messages}
    if system:
        body["system"] = system
    try:
        response = httpx.post(
            ANTHROPIC_API_URL,
            headers={
                "x-api-key": _anthropic_key() or "",
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=body,
            timeout=25.0,
        )
        response.raise_for_status()
        data = response.json()
        text = "\n".join(b["text"] for b in data.get("content", []) if b.get("type") == "text")
        return (text, None) if text else (None, "api_error")
    except httpx.TimeoutException:
        return None, "timeout"
    except httpx.HTTPStatusError as exc:
        return None, _http_error_code(exc)
    except (httpx.HTTPError, KeyError, ValueError):
        return None, "api_error"


def _call_llm(messages: list[dict], max_tokens: int = 1024, system: str | None = None) -> tuple[str | None, str | None]:
    """Returns (text, error). error is None on success, else one of the ERROR_MESSAGES keys."""
    provider = _provider()
    if provider == "gemini":
        return _call_gemini(system, messages, max_tokens)
    if provider == "anthropic":
        return _call_anthropic(system, messages, max_tokens)
    return None, "missing_key"


_SEVERITY_ORDER = {"critical": 0, "high": 1, "warning": 2, "info": 3}
_SEVERITY_FALLBACK_IMPACT = {"critical": 1000.0, "high": 500.0, "warning": 100.0, "info": 10.0}
_PRIORITY_CATEGORIES = ("Structure", "Duplication")


def _finding_sort_key(finding: dict) -> tuple:
    sev = str(finding.get("severity", "info")).lower()
    sev_rank = _SEVERITY_ORDER.get(sev, 3)
    impact = finding.get("impact_score")
    if impact is None:
        impact = _SEVERITY_FALLBACK_IMPACT.get(sev, 10.0) + len(finding.get("reasons") or ()) * 10.0
    return (
        sev_rank,
        -float(impact),
        finding.get("file") or "",
        finding.get("line") if finding.get("line") is not None else 0,
        finding.get("title") or "",
    )


def _select_findings(findings: list[dict], limit: int) -> list[dict]:
    """Select up to `limit` findings ordered by severity and impact, ensuring
    important Structure and Duplication findings are not crowded out."""
    if limit <= 0 or not findings:
        return []

    ranked = sorted(findings, key=_finding_sort_key)
    if len(ranked) <= limit:
        return ranked

    selected: list[dict] = []
    selected_ids: set[int] = set()

    def _add(item: dict) -> bool:
        obj_id = id(item)
        if obj_id in selected_ids or len(selected) >= limit:
            return False
        selected_ids.add(obj_id)
        selected.append(item)
        return True

    # 1. Give highest priority to critical and high-severity findings.
    for f in ranked:
        if str(f.get("severity", "info")).lower() in ("critical", "high"):
            _add(f)
            if len(selected) >= limit:
                return selected

    # 2. Ensure important Structure and Duplication findings aren't cut off
    #    by a large volume of Complexity findings in large repositories.
    cat_quota = max(3, min(8, limit // 10))
    cat_buckets: dict[str, list[dict]] = {c: [] for c in _PRIORITY_CATEGORIES}
    cat_existing: dict[str, int] = {
        c: sum(1 for f in selected if f.get("category") == c)
        for c in _PRIORITY_CATEGORIES
    }
    for f in ranked:
        cat = f.get("category")
        if cat in cat_buckets and id(f) not in selected_ids:
            needed = cat_quota - cat_existing[cat]
            if len(cat_buckets[cat]) < needed:
                cat_buckets[cat].append(f)

    # Round-robin across priority categories so neither crowds out the other.
    for i in range(cat_quota):
        for cat in _PRIORITY_CATEGORIES:
            if i < len(cat_buckets[cat]):
                _add(cat_buckets[cat][i])
                if len(selected) >= limit:
                    selected.sort(key=_finding_sort_key)
                    return selected

    # 3. Fill remaining capacity with the highest-impact findings overall.
    for f in ranked:
        if len(selected) >= limit:
            break
        _add(f)

    selected.sort(key=_finding_sort_key)
    return selected


def _condense_findings(findings: list[dict], limit: int = 60) -> list[dict]:
    condensed = []
    for f in _select_findings(findings, limit):
        item = {
            "title": f["title"], "category": f["category"], "severity": f["severity"],
            "file": f.get("file"), "reason": f.get("explanation"),
            "suggested_action": f.get("suggested_action"),
        }
        if f.get("reasons"):
            item["reasons"] = [f"{r['issue']}: {r['detail']}" for r in f["reasons"]]
        condensed.append(item)
    return condensed


def _unavailable(key: str, error: str | None = None, **extra) -> dict:
    return {"available": False, "message": ERROR_MESSAGES.get(error or key, ERROR_MESSAGES["api_error"]), **extra}


def explain_findings(scan_result: dict) -> dict:
    """Short four-part summary of the ALREADY-COMPUTED findings."""
    findings = scan_result.get("findings", [])
    if not findings:
        return _unavailable("empty_findings", summary=None)
    if not get_ai_status()["available"]:
        return _unavailable("missing_key", summary=None)

    metrics = scan_result.get("metrics", {}) or {}
    pulse = scan_result.get("pulse_score", {}) or {}
    severity_counts = {"critical": 0, "warning": 0, "info": 0}
    for f in findings:
        sev = f.get("severity", "info")
        severity_counts[sev] = severity_counts.get(sev, 0) + 1

    prompt = (
        "You are RepoPulse, a codebase health assistant. You are given the ACTUAL "
        "structured output of a real static-analysis scan — real metrics and real findings. "
        "Do not invent, assume, or add any metric, file, or issue that is not present below. "
        "Summarize and interpret only this data.\n\n"
        f"{SCORE_NOTE}\n\n"
        f"Repository metrics:\n{json.dumps(metrics, indent=2)}\n\n"
        f"RepoPulse Score: {json.dumps(pulse, indent=2)}\n\n"
        f"Total findings: {len(findings)} "
        f"(critical: {severity_counts['critical']}, warning: {severity_counts['warning']}, info: {severity_counts['info']})\n\n"
        f"Findings (title, category, severity, file, reason, suggested action):\n"
        f"{json.dumps(_condense_findings(findings, 60), indent=2)}\n\n"
        "Write a response with exactly these four parts, in developer-friendly language:\n"
        "1. A 2-4 sentence overall codebase health summary.\n"
        "2. The most important patterns you see across the findings.\n"
        "3. The top 3 priorities to address first, referencing specific findings/files given above.\n"
        "4. A short closing explanation of why these priorities matter for maintainability.\n"
    )

    summary, error = _call_llm([{"role": "user", "content": prompt}])
    if error:
        return _unavailable("api_error", error, summary=None)
    return {"available": True, "message": None, "summary": summary}


def generate_overview(scan_result: dict) -> dict:
    """Broader narrative report, still built strictly from real metrics and findings."""
    findings = scan_result.get("findings", [])
    if not findings:
        return _unavailable("empty_findings", overview=None)
    if not get_ai_status()["available"]:
        return _unavailable("missing_key", overview=None)

    metrics = scan_result.get("metrics", {}) or {}
    pulse = scan_result.get("pulse_score", {}) or {}
    repo = scan_result.get("repository", {}) or {}

    by_category: dict[str, int] = {}
    for f in findings:
        by_category[f["category"]] = by_category.get(f["category"], 0) + 1

    prompt = (
        "You are RepoPulse, a codebase health assistant. You are given the ACTUAL "
        "structured output of a real static-analysis scan of a repository. Do not invent, "
        "assume, or add any metric, file, or issue not present in this data.\n\n"
        f"{SCORE_NOTE}\n\n"
        f"Repository: {repo.get('name', 'unknown')}\n"
        f"Metrics: {json.dumps(metrics, indent=2)}\n"
        f"RepoPulse Score: {json.dumps(pulse, indent=2)}\n"
        f"Findings by category: {json.dumps(by_category, indent=2)}\n"
        f"All findings:\n{json.dumps(_condense_findings(findings, 80), indent=2)}\n\n"
        "Write a codebase health overview with these sections, using plain markdown headings "
        "(##) and plain developer-friendly language:\n"
        "## Overall Health — 3-5 sentences on the codebase's current state.\n"
        "## Key Patterns — the most important cross-cutting patterns across categories "
        "(e.g. is complexity concentrated in a few files, is duplication systemic, etc).\n"
        "## Risk Areas — which categories/files carry the most risk and why, grounded in the data given.\n"
        "## Top Priorities — the 3 most important actions to take first, referencing specific "
        "findings and files from the data above.\n"
    )

    overview, error = _call_llm([{"role": "user", "content": prompt}])
    if error:
        return _unavailable("api_error", error, overview=None)
    return {"available": True, "message": None, "overview": overview}


CHAT_SYSTEM_PREFIX = (
    "You are RepoPulse's assistant, answering questions about ONE specific repository scan. "
    "You may only discuss the metrics, findings, RepoPulse Score, and file structure given below — this "
    "is the complete, real output of a static-analysis engine. Never invent a file, finding, metric, "
    "or score that isn't in this data. If asked something the data can't answer, say so honestly "
    "rather than guessing. If asked something unrelated to this codebase, briefly redirect to what "
    "you can help with. Keep answers concise and developer-friendly.\n\n"
    + SCORE_NOTE + "\n\n"
)


def _merge_same_role(messages: list[dict]) -> list[dict]:
    """The Messages API requires alternating roles; merge adjacent same-role turns."""
    merged: list[dict] = []
    for m in messages:
        if not m["content"]:
            continue
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n\n" + m["content"]
        else:
            merged.append({"role": m["role"], "content": m["content"]})
    return merged


def chat_reply(scan_result: dict, message: str, history: list[dict]) -> dict:
    """
    Grounded Q&A about one scan. The full scan context is re-sent on every call
    (the API has no server-side memory), followed by prior turns and the new question.
    """
    if not get_ai_status()["available"]:
        return _unavailable("missing_key", reply=None)

    metrics = scan_result.get("metrics", {}) or {}
    pulse = scan_result.get("pulse_score", {}) or {}
    repo = scan_result.get("repository", {}) or {}
    findings = scan_result.get("findings", [])

    system = (
        CHAT_SYSTEM_PREFIX
        + f"Repository: {repo.get('name', 'unknown')}\n"
        + f"Metrics: {json.dumps(metrics, indent=2)}\n"
        + f"RepoPulse Score: {json.dumps(pulse, indent=2)}\n"
        + f"Findings ({len(findings)} total):\n{json.dumps(_condense_findings(findings, 80), indent=2)}\n"
    )

    messages = []
    for turn in history[-20:]:
        role = "user" if turn.get("role") == "user" else "assistant"
        messages.append({"role": role, "content": turn.get("content", "")})
    messages.append({"role": "user", "content": message})

    messages = _merge_same_role(messages)
    while messages and messages[0]["role"] != "user":   # conversations must start with a user turn
        messages.pop(0)

    reply, error = _call_llm(messages, max_tokens=700, system=system)
    if error:
        return _unavailable("api_error", error, reply=None)
    return {"available": True, "message": None, "reply": reply}
