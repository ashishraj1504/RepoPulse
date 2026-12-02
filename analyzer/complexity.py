"""
complexity.py — real complexity analysis.

Python files are analyzed with the `ast` module (exact function boundaries,
nesting depth, decision-point counting). Other supported languages
(JS/TS/Java/C/C++) are analyzed with brace-aware heuristics, which are
labeled as heuristic in their findings since they are not full parsers.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from .pulse_score import IMPACT_BASE, max_severity
from .scanner import ScannedFile

# Thresholds — deliberately explicit so they can be tuned and are documented.
MAX_FILE_LINES = 400
MAX_FUNCTION_LINES = 60
MAX_NESTING_DEPTH = 4
MAX_PARAMETERS = 5
MAX_CYCLOMATIC = 10

REASON_IMPACT_WEIGHT = {"critical": 25.0, "warning": 12.0, "info": 4.0}
NON_FUNCTION_KEYWORDS = frozenset({
    "if", "else", "for", "while", "switch", "catch",
    "try", "with", "return", "throw", "typeof", "sizeof",
})

DECISION_KEYWORDS = re.compile(
    r"\b(?:else\s+if|if|elif|for|while|case|catch|except)\b|(?<!\?)\?(?!\?|\.)\s*[^:]+:|&&|\|\|"
)
JS_EXTS = frozenset({".js", ".jsx", ".ts", ".tsx"})
CONTROL_BLOCK_PARENS = frozenset({"if", "for", "while", "switch", "catch"})
CONTROL_BLOCK_DIRECT = frozenset({"else", "do", "try", "finally"})
REGEX_PREFIX_WORDS = frozenset({
    "return", "case", "throw", "typeof", "void", "delete",
    "in", "instanceof", "new", "else", "yield", "await", "do",
})
FUNC_PATTERNS = [
    re.compile(r"function\s+(\w+)\s*\(([^)]*)\)"),                      # JS function decl
    re.compile(r"(?:const|let|var)\s+(\w+)\s*=\s*\(([^)]*)\)\s*=>"),    # JS/TS arrow
    re.compile(r"(?:public|private|protected|static|\s)*[\w<>\[\]]+\s+(\w+)\s*\(([^)]*)\)\s*\{"),  # Java/C/C++ method
]


@dataclass
class FunctionInfo:
    name: str
    file: str
    start_line: int
    end_line: int
    line_count: int
    param_count: int
    max_nesting: int
    cyclomatic: int
    is_heuristic: bool = False


@dataclass
class ComplexityResult:
    functions: list[FunctionInfo] = field(default_factory=list)
    oversized_files: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)


FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


def _iter_own_ast_nodes(node: ast.AST):
    """Yield descendants of `node` without descending into nested functions."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, FUNCTION_NODES):
            continue
        yield child
        stack.extend(ast.iter_child_nodes(child))


def _nested_function_lines(node: ast.AST, outer_start: int, outer_end: int) -> int:
    """Count lines occupied by direct nested functions inside `node`."""
    intervals: list[tuple[int, int]] = []
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, FUNCTION_NODES):
            c_start = min([child.lineno, *(d.lineno for d in getattr(child, "decorator_list", ()))])
            c_start = max(c_start, outer_start + 1)
            c_end = min(getattr(child, "end_lineno", child.lineno), outer_end)
            if c_end >= c_start:
                intervals.append((c_start, c_end))
            continue
        stack.extend(ast.iter_child_nodes(child))

    if not intervals:
        return 0
    intervals.sort()
    total = 0
    cur_s, cur_e = intervals[0]
    for s, e in intervals[1:]:
        if s <= cur_e + 1:
            cur_e = max(cur_e, e)
        else:
            total += cur_e - cur_s + 1
            cur_s, cur_e = s, e
    return total + (cur_e - cur_s + 1)


def _nesting_depth(node: ast.AST, depth: int = 0) -> int:
    nested_types = (ast.If, ast.For, ast.While, ast.Try, ast.With)
    max_child = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, FUNCTION_NODES):
            continue
        child_depth = depth + 1 if isinstance(child, nested_types) else depth
        max_child = max(max_child, _nesting_depth(child, child_depth))
    return max_child


def _cyclomatic_python(node: ast.AST) -> int:
    complexity = 1
    for child in _iter_own_ast_nodes(node):
        if isinstance(child, (ast.If, ast.For, ast.While, ast.Try, ast.ExceptHandler,
                               ast.With, ast.Assert, ast.BoolOp, ast.comprehension)):
            complexity += 1
    return complexity


def _analyze_python_file(file: ScannedFile) -> list[FunctionInfo]:
    source = "\n".join(file.lines)
    functions: list[FunctionInfo] = []
    try:
        tree = ast.parse(source, filename=file.rel_path)
    except SyntaxError:
        return functions

    for node in ast.walk(tree):
        if isinstance(node, FUNCTION_NODES):
            end_line = getattr(node, "end_lineno", node.lineno)
            raw_lines = end_line - node.lineno + 1
            line_count = max(raw_lines - _nested_function_lines(node, node.lineno, end_line), 1)
            args = node.args
            param_count = (
                len(args.args) + len(args.posonlyargs) + len(args.kwonlyargs)
                + (1 if args.vararg else 0) + (1 if args.kwarg else 0)
            )
            functions.append(FunctionInfo(
                name=node.name,
                file=file.rel_path,
                start_line=node.lineno,
                end_line=end_line,
                line_count=line_count,
                param_count=param_count,
                max_nesting=_nesting_depth(node),
                cyclomatic=_cyclomatic_python(node),
                is_heuristic=False,
            ))
    return functions


def _prev_non_ws_index(text: str, idx: int) -> int:
    while idx >= 0 and text[idx].isspace():
        idx -= 1
    return idx


def _word_ending_at(text: str, idx: int) -> str:
    end = idx + 1
    while idx >= 0 and (text[idx].isalnum() or text[idx] in "_$"):
        idx -= 1
    return text[idx + 1:end]


def _starts_js_regex(text: str, slash_idx: int) -> bool:
    prev = _prev_non_ws_index(text, slash_idx - 1)
    if prev < 0:
        return True
    ch = text[prev]
    if ch in "(=,[!&|?:;{+-*%^~<>":
        return True
    if ch.isalnum() or ch in "_$":
        return _word_ending_at(text, prev) in REGEX_PREFIX_WORDS
    return False


def _preprocess_generic_source(text: str, is_js: bool) -> str:
    """Replace comments, string literals, and JS regex bodies with spaces while
    preserving newlines and character offsets, and keeping `${...}` expressions."""
    out = list(text)
    n = len(text)
    i = 0
    # 0 = scanning template literal text, >0 = brace depth inside `${...}`.
    template_stack: list[int] = []

    def blank_at(pos: int) -> None:
        if out[pos] != "\n":
            out[pos] = " "

    while i < n:
        if template_stack and template_stack[-1] == 0:
            c = text[i]
            if c == "\\":
                blank_at(i)
                if i + 1 < n:
                    blank_at(i + 1)
                i += 2
                continue
            if c == "$" and i + 1 < n and text[i + 1] == "{":
                blank_at(i)
                blank_at(i + 1)
                template_stack[-1] = 1
                i += 2
                continue
            if c == "`":
                blank_at(i)
                template_stack.pop()
                i += 1
                continue
            blank_at(i)
            i += 1
            continue

        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if c == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                blank_at(i)
                i += 1
            continue

        if c == "/" and nxt == "*":
            blank_at(i)
            blank_at(i + 1)
            i += 2
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                blank_at(i)
                i += 1
            if i < n:
                blank_at(i)
                blank_at(i + 1)
                i += 2
            continue

        if c in ("'", '"'):
            quote = c
            blank_at(i)
            i += 1
            while i < n:
                if text[i] == "\\":
                    blank_at(i)
                    if i + 1 < n:
                        blank_at(i + 1)
                    i += 2
                    continue
                if text[i] == quote:
                    blank_at(i)
                    i += 1
                    break
                if text[i] == "\n":
                    i += 1
                    break
                blank_at(i)
                i += 1
            continue

        if is_js and c == "`":
            blank_at(i)
            template_stack.append(0)
            i += 1
            continue

        if is_js and c == "/" and _starts_js_regex(text, i):
            blank_at(i)
            j = i + 1
            in_class = False
            closed = False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    blank_at(j)
                    if j + 1 < n and text[j + 1] != "\n":
                        blank_at(j + 1)
                    j += 2
                    continue
                if text[j] == "[":
                    in_class = True
                elif text[j] == "]" and in_class:
                    in_class = False
                elif text[j] == "/" and not in_class:
                    blank_at(j)
                    j += 1
                    closed = True
                    break
                blank_at(j)
                j += 1
            if closed:
                i = j
                continue

        if template_stack:
            if c == "{":
                template_stack[-1] += 1
            elif c == "}":
                template_stack[-1] -= 1
                if template_stack[-1] == 0:
                    blank_at(i)

        i += 1

    return "".join(out)


def _is_control_block_open(text: str, min_idx: int, brace_idx: int) -> bool:
    """Return True if `{` at `brace_idx` opens a control-flow block rather than
    an object literal, destructuring pattern, or callback body."""
    prev = _prev_non_ws_index(text, brace_idx - 1)
    if prev <= min_idx:
        return False

    ch = text[prev]
    if ch.isalnum() or ch == "_":
        return _word_ending_at(text, prev) in CONTROL_BLOCK_DIRECT

    if ch == ")":
        paren_depth = 1
        j = prev - 1
        while j > min_idx and paren_depth > 0:
            if text[j] == ")":
                paren_depth += 1
            elif text[j] == "(":
                paren_depth -= 1
            j -= 1
        if paren_depth != 0:
            return False
        kw_idx = _prev_non_ws_index(text, j)
        if kw_idx <= min_idx or not (text[kw_idx].isalnum() or text[kw_idx] == "_"):
            return False
        word = _word_ending_at(text, kw_idx)
        if word == "await":
            prev_kw = _prev_non_ws_index(text, kw_idx - len(word))
            if prev_kw > min_idx and (text[prev_kw].isalnum() or text[prev_kw] == "_"):
                word = _word_ending_at(text, prev_kw)
        return word in CONTROL_BLOCK_PARENS

    return False


def _analyze_generic_file(file: ScannedFile) -> list[FunctionInfo]:
    """Heuristic, brace-based analysis for non-Python languages."""
    functions: list[FunctionInfo] = []
    raw_text = "\n".join(file.lines)
    text = _preprocess_generic_source(raw_text, is_js=file.ext in JS_EXTS)

    matches = []
    for pattern in FUNC_PATTERNS:
        matches.extend(pattern.finditer(text))
    matches.sort(key=lambda m: (m.start(1), m.start()))

    seen_braces: set[int] = set()
    for match in matches:
        name = match.group(1)
        if name in NON_FUNCTION_KEYWORDS:
            continue
        params_str = match.group(2) if match.lastindex and match.lastindex >= 2 else ""
        param_count = len([p for p in params_str.split(",") if p.strip()]) if params_str else 0

        brace_start = text.find("{", match.end() - 1)
        if brace_start == -1 or brace_start in seen_braces:
            continue
        seen_braces.add(brace_start)

        control_stack: list[bool] = [False]
        control_depth = 0
        max_control_depth = 0
        end_idx = brace_start
        for i in range(brace_start + 1, len(text)):
            c = text[i]
            if c == "{":
                is_ctrl = _is_control_block_open(text, brace_start, i)
                control_stack.append(is_ctrl)
                if is_ctrl:
                    control_depth += 1
                    max_control_depth = max(max_control_depth, control_depth)
            elif c == "}":
                was_ctrl = control_stack.pop()
                if was_ctrl:
                    control_depth -= 1
                if not control_stack:
                    end_idx = i
                    break

        body = text[brace_start:end_idx + 1]
        start_line = text.count("\n", 0, match.start(1)) + 1
        end_line = text.count("\n", 0, end_idx) + 1
        decision_count = len(DECISION_KEYWORDS.findall(body))

        functions.append(FunctionInfo(
            name=name,
            file=file.rel_path,
            start_line=start_line,
            end_line=end_line,
            line_count=max(end_line - start_line + 1, 1),
            param_count=param_count,
            max_nesting=min(max_control_depth, 8),
            cyclomatic=decision_count + 1,
            is_heuristic=True,
        ))
    return functions


def _collect_function_reasons(fn: FunctionInfo) -> list[dict]:
    """Return all threshold violations detected for a single function."""
    heuristic_note = " (heuristic analysis for this language)" if fn.is_heuristic else ""
    reasons: list[dict] = []

    if fn.line_count > MAX_FUNCTION_LINES:
        sev = "warning" if fn.line_count < MAX_FUNCTION_LINES * 2 else "critical"
        reasons.append({
            "issue": "Long function",
            "single_title": f"Long function: {fn.name}()",
            "severity": sev,
            "detail": f"{fn.line_count} lines long, above the {MAX_FUNCTION_LINES}-line guideline{heuristic_note}.",
            "single_explanation": (
                f"`{fn.name}` is {fn.line_count} lines long, above the "
                f"{MAX_FUNCTION_LINES}-line guideline{heuristic_note}."
            ),
            "suggested_action": "Extract smaller helper functions with clear responsibilities.",
            "ratio": fn.line_count / MAX_FUNCTION_LINES,
        })

    if fn.max_nesting > MAX_NESTING_DEPTH:
        reasons.append({
            "issue": "Deep nesting",
            "single_title": f"Deep nesting in {fn.name}()",
            "severity": "warning",
            "detail": f"Nesting depth of {fn.max_nesting}, above the guideline of {MAX_NESTING_DEPTH}{heuristic_note}.",
            "single_explanation": (
                f"`{fn.name}` reaches a nesting depth of {fn.max_nesting}, above "
                f"the guideline of {MAX_NESTING_DEPTH}{heuristic_note}."
            ),
            "suggested_action": "Use early returns or extract nested blocks into their own functions.",
            "ratio": fn.max_nesting / MAX_NESTING_DEPTH,
        })

    if fn.cyclomatic > MAX_CYCLOMATIC:
        reasons.append({
            "issue": "High branching complexity",
            "single_title": f"High branching complexity in {fn.name}()",
            "severity": "warning",
            "detail": (
                f"Estimated cyclomatic complexity of {fn.cyclomatic}, above the "
                f"guideline of {MAX_CYCLOMATIC}{heuristic_note}."
            ),
            "single_explanation": (
                f"`{fn.name}` has an estimated cyclomatic complexity of "
                f"{fn.cyclomatic}, above the guideline of {MAX_CYCLOMATIC}"
                f"{heuristic_note}."
            ),
            "suggested_action": "Simplify branching logic or split into smaller functions.",
            "ratio": fn.cyclomatic / MAX_CYCLOMATIC,
        })

    if fn.param_count > MAX_PARAMETERS:
        reasons.append({
            "issue": "Long parameter list",
            "single_title": f"Long parameter list in {fn.name}()",
            "severity": "info",
            "detail": f"Takes {fn.param_count} parameters, above the guideline of {MAX_PARAMETERS}.",
            "single_explanation": (
                f"`{fn.name}` takes {fn.param_count} parameters, above the "
                f"guideline of {MAX_PARAMETERS}."
            ),
            "suggested_action": "Group related parameters into a config object or dataclass.",
            "ratio": fn.param_count / MAX_PARAMETERS,
        })

    return reasons


def _build_function_finding(fn: FunctionInfo, reasons: list[dict]) -> dict:
    """Combine all complexity reasons for one function into a single finding."""
    severity = max_severity(r["severity"] for r in reasons)
    impact_score = IMPACT_BASE[severity] + sum(
        REASON_IMPACT_WEIGHT[r["severity"]] + min(max(r["ratio"] - 1.0, 0.0), 3.0) * 10.0
        for r in reasons
    )

    if len(reasons) == 1:
        title = reasons[0]["single_title"]
        explanation = reasons[0]["single_explanation"]
    else:
        title = f"Complex function: {fn.name}() ({len(reasons)} issues)"
        joined = "; ".join(f"{r['issue']} ({r['detail'].rstrip('.')})" for r in reasons)
        explanation = f"`{fn.name}` has {len(reasons)} complexity issues: {joined}."

    suggested_action = " ".join(dict.fromkeys(r["suggested_action"] for r in reasons))
    clean_reasons = [
        {
            "issue": r["issue"],
            "severity": r["severity"],
            "detail": r["detail"],
            "suggested_action": r["suggested_action"],
        }
        for r in reasons
    ]

    return {
        "title": title,
        "category": "Complexity",
        "severity": severity,
        "file": fn.file,
        "line": fn.start_line,
        "function": fn.name,
        "reasons": clean_reasons,
        "explanation": explanation,
        "suggested_action": suggested_action,
        "impact_score": round(impact_score, 1),
    }


def analyze(files: list[ScannedFile]) -> ComplexityResult:
    result = ComplexityResult()

    for file in files:
        if file.line_count > MAX_FILE_LINES:
            file_sev = "warning" if file.line_count < MAX_FILE_LINES * 2 else "critical"
            file_impact = IMPACT_BASE[file_sev] + min(max(file.line_count / MAX_FILE_LINES - 1.0, 0.0), 4.0) * 15.0
            result.oversized_files.append({
                "file": file.rel_path, "line_count": file.line_count,
            })
            result.findings.append({
                "title": f"Oversized file: {file.rel_path}",
                "category": "Complexity",
                "severity": file_sev,
                "file": file.rel_path,
                "line": None,
                "explanation": (
                    f"This file has {file.line_count} lines, above the "
                    f"{MAX_FILE_LINES}-line guideline. Large files are harder to "
                    f"navigate, review, and safely modify."
                ),
                "suggested_action": "Split this file into smaller, single-purpose modules.",
                "impact_score": round(file_impact, 1),
            })

        if file.ext == ".py":
            fns = _analyze_python_file(file)
        elif file.ext in {".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".h", ".cpp", ".hpp", ".cc"}:
            fns = _analyze_generic_file(file)
        else:
            fns = []

        result.functions.extend(fns)

        grouped_by_fn: dict[tuple[str, str, int], tuple[FunctionInfo, list[dict]]] = {}
        for fn in fns:
            reasons = _collect_function_reasons(fn)
            if not reasons:
                continue
            fn_key = (fn.file, fn.name, fn.start_line)
            if fn_key not in grouped_by_fn:
                grouped_by_fn[fn_key] = (fn, [])
            existing_issues = {r["issue"] for r in grouped_by_fn[fn_key][1]}
            for reason in reasons:
                if reason["issue"] not in existing_issues:
                    grouped_by_fn[fn_key][1].append(reason)
                    existing_issues.add(reason["issue"])

        for fn, reasons in grouped_by_fn.values():
            result.findings.append(_build_function_finding(fn, reasons))

    return result
