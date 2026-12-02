"""
dependencies.py — import/dependency analysis.

Extracts imports for Python, JS/TS, and Java via regex (not a full
resolver), counts how often each module is imported project-wide, and
flags names that are imported but never referenced again in the same
file. This is a heuristic and is labeled as such in findings text.
"""
from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass, field

from .pulse_score import IMPACT_BASE
from .scanner import ScannedFile

PY_FROM_PAREN_IMPORT = re.compile(
    r"^[ \t]*from[ \t]+([\.\w]+)[ \t]+import[ \t]+\(([^)]*)\)",
    re.MULTILINE,
)
PY_FROM_LINE_IMPORT = re.compile(
    r"^[ \t]*from[ \t]+([\.\w]+)[ \t]+import[ \t]+([^\n(#\\]+)",
    re.MULTILINE,
)
PY_SIMPLE_IMPORT = re.compile(
    r"^[ \t]*import[ \t]+([^\n#\\]+)",
    re.MULTILINE,
)
JS_IMPORT = re.compile(r"import\s+(?:\{([^}]+)\}|(\w+))?\s*(?:,\s*\{([^}]+)\})?\s*from\s+['\"]([^'\"]+)['\"]")
JS_REQUIRE = re.compile(r"require\(\s*['\"]([^'\"]+)['\"]\s*\)")
STDLIB = getattr(sys, "stdlib_module_names", frozenset())

JAVA_IMPORT = re.compile(r"^\s*import\s+([\w\.]+)\s*;", re.MULTILINE)


@dataclass
class ImportInfo:
    module: str
    file: str
    imported_names: list[str]
    line: int | None = None


@dataclass
class DependencyResult:
    imports: list[ImportInfo] = field(default_factory=list)
    module_usage_count: dict[str, int] = field(default_factory=dict)
    findings: list[dict] = field(default_factory=list)


def _strip_py_comments(text: str) -> str:
    return re.sub(r"#[^\n]*", "", text)


def _parse_py_import_items(raw: str, is_from: bool) -> list[str]:
    names: list[str] = []
    for part in _strip_py_comments(raw).split(","):
        item = part.strip()
        if not item or item == "*":
            continue
        if " as " in item:
            _, alias = item.rsplit(" as ", 1)
            bound = alias.strip()
        else:
            bound = item if is_from else item.split(".")[0].strip()
        if bound and bound.isidentifier():
            names.append(bound)
    return names


def _extract_python_regex(file: ScannedFile) -> tuple[list[ImportInfo], str]:
    """Fallback Python import extractor for files with syntax errors."""
    text = "\n".join(file.lines)
    # Join explicit backslash continuations before line-based matching.
    joined = re.sub(r"\\\r?\n", " ", text)
    results: list[ImportInfo] = []
    spans: list[tuple[int, int]] = []

    for match in PY_FROM_PAREN_IMPORT.finditer(joined):
        mod, raw_names = match.group(1), match.group(2)
        names = _parse_py_import_items(raw_names, is_from=True)
        results.append(ImportInfo(module=mod, file=file.rel_path, imported_names=names))
        spans.append(match.span())

    stripped_parens = _mask_spans(joined, spans)

    for match in PY_FROM_LINE_IMPORT.finditer(stripped_parens):
        mod, raw_names = match.group(1), match.group(2)
        names = _parse_py_import_items(raw_names, is_from=True)
        results.append(ImportInfo(module=mod, file=file.rel_path, imported_names=names))
        spans.append(match.span())

    for match in PY_SIMPLE_IMPORT.finditer(_mask_spans(joined, spans)):
        raw_items = _strip_py_comments(match.group(1))
        for part in raw_items.split(","):
            item = part.strip()
            if not item:
                continue
            mod = item.split(" as ")[0].strip()
            names = _parse_py_import_items(item, is_from=False)
            results.append(ImportInfo(module=mod, file=file.rel_path, imported_names=names))
        spans.append(match.span())

    return results, _mask_spans(joined, spans)


def _mask_spans(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _extract_python_ast(tree: ast.AST, rel_path: str) -> list[ImportInfo]:
    results: list[ImportInfo] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                names = [bound] if bound and bound.isidentifier() else []
                results.append(ImportInfo(
                    module=alias.name,
                    file=rel_path,
                    imported_names=names,
                    line=node.lineno,
                ))
        elif isinstance(node, ast.ImportFrom):
            mod = ("." * node.level) + (node.module or "")
            if not mod:
                continue
            names: list[str] = []
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                if bound and bound.isidentifier():
                    names.append(bound)
            results.append(ImportInfo(
                module=mod,
                file=rel_path,
                imported_names=names,
                line=node.lineno,
            ))
    return results


def _collect_annotation_names(node: ast.AST | None, used: set[str]) -> None:
    if node is None:
        return
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            used.update(re.findall(r"\b[A-Za-z_]\w*\b", child.value))


def _python_used_names(tree: ast.AST) -> set[str]:
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
            used.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _collect_annotation_names(node.returns, used)
            for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                _collect_annotation_names(arg.annotation, used)
            _collect_annotation_names(node.args.vararg.annotation if node.args.vararg else None, used)
            _collect_annotation_names(node.args.kwarg.annotation if node.args.kwarg else None, used)
        elif isinstance(node, ast.AnnAssign):
            _collect_annotation_names(node.annotation, used)
        elif isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                for item in ast.walk(node.value):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        used.add(item.value)
        elif isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__all__":
                for item in ast.walk(node.value):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        used.add(item.value)
    return used


def _extract_python(file: ScannedFile) -> list[ImportInfo]:
    source = "\n".join(file.lines)
    try:
        tree = ast.parse(source, filename=file.rel_path)
    except SyntaxError:
        imports, _ = _extract_python_regex(file)
        return imports
    return _extract_python_ast(tree, file.rel_path)


def _extract_js(file: ScannedFile) -> list[ImportInfo]:
    text = "\n".join(file.lines)
    results = []
    for named, default, named2, module in JS_IMPORT.findall(text):
        names = []
        if default:
            names.append(default)
        for group in (named, named2):
            if group:
                names.extend(n.strip().split(" as ")[0].strip() for n in group.split(",") if n.strip())
        results.append(ImportInfo(module=module, file=file.rel_path, imported_names=names or [module]))
    for module in JS_REQUIRE.findall(text):
        results.append(ImportInfo(module=module, file=file.rel_path, imported_names=[module]))
    return results


def _extract_java(file: ScannedFile) -> list[ImportInfo]:
    text = "\n".join(file.lines)
    results = []
    for module in JAVA_IMPORT.findall(text):
        short_name = module.split(".")[-1]
        results.append(ImportInfo(module=module, file=file.rel_path, imported_names=[short_name]))
    return results


def _unused_import_finding(imp: ImportInfo, name: str) -> dict:
    return {
        "title": f"Possibly unused import: {name}",
        "category": "Dependencies",
        "severity": "info",
        "file": imp.file,
        "line": imp.line,
        "explanation": (
            f"`{name}` (from `{imp.module}`) is imported but no further "
            f"reference to it was found in this file. This is a heuristic — "
            f"dynamic or re-exported usage may not be detected."
        ),
        "suggested_action": "Confirm the import is unused, then remove it.",
        "impact_score": IMPACT_BASE["info"],
    }


def _analyze_python_file(file: ScannedFile) -> tuple[list[ImportInfo], list[dict]]:
    source = "\n".join(file.lines)
    try:
        tree = ast.parse(source, filename=file.rel_path)
    except SyntaxError:
        imports, code_without_imports = _extract_python_regex(file)
        findings: list[dict] = []
        for imp in imports:
            if imp.module == "__future__":
                continue
            for name in imp.imported_names:
                if not re.search(rf"\b{re.escape(name)}\b", code_without_imports):
                    findings.append(_unused_import_finding(imp, name))
        return imports, findings

    imports = _extract_python_ast(tree, file.rel_path)
    used_names = _python_used_names(tree)
    findings = []
    for imp in imports:
        if imp.module == "__future__":
            continue
        for name in imp.imported_names:
            if name not in used_names:
                findings.append(_unused_import_finding(imp, name))
    return imports, findings


def analyze(files: list[ScannedFile]) -> DependencyResult:
    result = DependencyResult()

    for file in files:
        if file.ext == ".py":
            imports, py_findings = _analyze_python_file(file)
            result.imports.extend(imports)
            result.findings.extend(py_findings)
            continue

        if file.ext in {".js", ".jsx", ".ts", ".tsx"}:
            imports = _extract_js(file)
        elif file.ext == ".java":
            imports = _extract_java(file)
        else:
            imports = []

        result.imports.extend(imports)

        code_without_import_lines = "\n".join(
            line for line in file.lines
            if not (JS_IMPORT.search(line) or JAVA_IMPORT.match(line))
        )

        for imp in imports:
            for name in imp.imported_names:
                clean_name = name.strip().split(".")[0]
                if not clean_name or not clean_name.isidentifier():
                    continue
                usage_pattern = re.compile(rf"\b{re.escape(clean_name)}\b")
                if not usage_pattern.search(code_without_import_lines):
                    result.findings.append(_unused_import_finding(imp, clean_name))

    for imp in result.imports:
        result.module_usage_count[imp.module] = result.module_usage_count.get(imp.module, 0) + 1

    # Standard-library modules (os, sys, ...) are expected to be widely used; don't flag them.
    stdlib_modules = {
        imp.module for imp in result.imports
        if imp.file.endswith(".py") and imp.module.split(".")[0] in STDLIB
    }

    heavy_modules = {
        m: c for m, c in result.module_usage_count.items()
        if c >= 6 and m not in stdlib_modules
    }
    for module, count in heavy_modules.items():
        impact_score = IMPACT_BASE["info"] + min(count / 6.0, 3.0) * 4.0
        result.findings.append({
            "title": f"Widely used dependency: {module}",
            "category": "Dependencies",
            "severity": "info",
            "file": None,
            "line": None,
            "explanation": f"`{module}` is imported in {count} files. Confirm it is still needed at this scale.",
            "suggested_action": "Review whether this dependency's footprint matches its actual value.",
            "impact_score": round(impact_score, 1),
        })

    return result
