"""Deterministic static analysis.

Everything here is rule-based and reproducible: the debugger, the agents and the
health score all consume these findings. No finding is invented by an LLM; in
LLM mode the model may only add narrative on top of these results.

Each issue can carry a mechanical ``fix`` (new file content + rationale), which
is what powers the approve/reject diff workflow. Rules without a safe mechanical
fix return guidance instead of a fabricated patch.
"""
from __future__ import annotations

import ast
import builtins
import difflib
import json
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from ..security import detect_language

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
SEVERITY_WEIGHT = {"critical": 14, "high": 7, "medium": 3, "low": 1, "info": 0}

PY_SAFE_BUILTINS = set(dir(builtins))
PYTEST_FILE = re.compile(r"(^|/)tests?/.*\.py$|(^|/)test_.*\.py$|_test\.py$")

SECRET_RE = re.compile(
    r"""(?i)\b([a-z_]*(?:api[_-]?key|secret|token|password|passwd|private[_-]?key)[a-z_]*)\s*[:=]\s*['"]([^'"\s]{8,})['"]"""
)
TODO_RE = re.compile(r"(?://|#|/\*)\s*(TODO|FIXME|XXX|HACK)\b[:\s]*(.*)", re.I)
PY_SQL_FORMAT_RE = re.compile(
    r"""(?is)(execute|executemany)\s*\(\s*f?['"].*\b(select|insert|update|delete)\b.*(?:\{|\+\s*[a-z_])"""
)


@dataclass
class Issue:
    file_path: str
    line: int
    column: int
    severity: str
    category: str
    rule: str
    title: str
    message: str
    root_cause: str
    suggestion: str
    confidence: float = 0.8
    fix: dict[str, Any] | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "line": self.line,
            "column": self.column,
            "severity": self.severity,
            "category": self.category,
            "rule": self.rule,
            "title": self.title,
            "message": self.message,
            "root_cause": self.root_cause,
            "suggestion": self.suggestion,
            "confidence": self.confidence,
        }


def unified_diff(path: str, before: str, after: str) -> str:
    diff = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=3,
    )
    return "".join(diff)


def _line_ending(content: str) -> str:
    return "\r\n" if "\r\n" in content else "\n"


def _with_line(content: str, lineno: int, transform) -> str | None:
    lines = content.splitlines(keepends=True)
    index = lineno - 1
    if index < 0 or index >= len(lines):
        return None
    newline = _line_ending(content)
    had_newline = lines[index].endswith(("\n", "\r"))
    replacement = transform(lines[index].rstrip("\r\n"))
    if replacement is None or replacement == lines[index].rstrip("\r\n"):
        return None
    lines[index] = replacement + (newline if had_newline else "")
    updated = "".join(lines)
    return updated if updated != content else None


def _remove_line(content: str, lineno: int) -> str | None:
    lines = content.splitlines(keepends=True)
    index = lineno - 1
    if index < 0 or index >= len(lines):
        return None
    del lines[index]
    updated = "".join(lines)
    return updated if updated != content else None


def _patch(issue: Issue, path: str, before: str, after: str | None, rationale: str) -> None:
    if after is None or after == before:
        return
    issue.fix = {
        "kind": "patch",
        "file_path": path,
        "content": after,
        "diff": unified_diff(path, before, after),
        "rationale": rationale,
    }


def _create(issue: Issue, path: str, content: str, rationale: str) -> None:
    issue.fix = {
        "kind": "create",
        "file_path": path,
        "content": content,
        "diff": "".join(
            difflib.unified_diff([], content.splitlines(keepends=True), fromfile="/dev/null", tofile=f"b/{path}")
        ),
        "rationale": rationale,
    }


# ───────────────────────────── Python ─────────────────────────────


def _analyse_python(path: str, content: str, files: dict[str, str], issues: list[Issue]) -> None:
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        lineno = exc.lineno or 1
        message = exc.msg or "invalid syntax"
        root = (
            f"The Python parser stopped at line {lineno} while building the module AST. "
            f"Reported cause: {message}."
        )
        issue = Issue(
            file_path=path,
            line=lineno,
            column=exc.offset or 1,
            severity="critical",
            category="syntax",
            rule="py/syntax",
            title="Syntax error blocks execution",
            message=message,
            root_cause=root,
            suggestion="Fix the reported token before this file can be imported or tested.",
            confidence=0.99,
        )
        if "expected ':'" in message:
            def add_colon(line: str) -> str:
                stripped = line.rstrip()
                if stripped.endswith((":", ",", "\\")):
                    return line
                return stripped + ":"

            before = content
            after = _with_line(content, lineno, add_colon)
            _patch(issue, path, before, after, "Append the missing block colon reported by the parser.")
            if after:
                issue.suggestion = "Append ':' to end the block header, then re-parse the module."
        issues.append(issue)
        return

    lines = content.splitlines()

    # Unused imports
    imported: dict[str, tuple[int, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                segment = ast.get_source_segment(content, node) or ""
                imported[local] = (node.lineno, segment)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                segment = ast.get_source_segment(content, node) or ""
                imported[local] = (node.lineno, segment)
    used_names = {
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    for name, (lineno, segment) in imported.items():
        if name == "__future__" or name in used_names:
            continue
        single = re.fullmatch(r"(?:import\s+\w+(?:\s+as\s+\w+)?|from\s+[\w.]+\s+import\s+\w+)\s*", segment)
        issue = Issue(
            file_path=path,
            line=lineno,
            column=1,
            severity="low",
            category="quality",
            rule="py/unused-import",
            title=f"Unused import '{name}'",
            message=f"'{name}' is imported but never referenced in this module.",
            root_cause=(
                f"The name '{name}' appears only in the import statement. Unused imports increase "
                "import time, mask missing dependencies and confuse ownership of module structure."
            ),
            suggestion=f"Remove the unused import of '{name}', or use it.",
            confidence=0.9,
        )
        if single:
            _patch(issue, path, content, _remove_line(content, lineno), f"Remove the unused '{name}' import line.")
        issues.append(issue)

    # Comparisons to None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        for op, comparator in zip(node.ops, node.comparators):
            if not (isinstance(comparator, ast.Constant) and comparator.value is None):
                continue
            if not isinstance(op, (ast.Eq, ast.NotEq)):
                continue
            operator = "==" if isinstance(op, ast.Eq) else "!="
            better = "is" if isinstance(op, ast.Eq) else "is not"
            line = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
            issue = Issue(
                file_path=path,
                line=node.lineno,
                column=node.col_offset + 1,
                severity="medium",
                category="logic",
                rule="py/compare-none",
                title=f"Identity comparison uses '{operator} None'",
                message=f"'{operator}' against None compares by value, not identity.",
                root_cause=(
                    f"At line {node.lineno}, the expression compares against None with '{operator}'. "
                    "Custom __eq__ implementations or objects with overloaded equality can return a "
                    "truthy value for a value comparison, so None checks can silently be wrong."
                ),
                suggestion=f"Use `{better} None`, which is the canonical identity check.",
                confidence=0.97,
            )

            def fix_none(source: str, operator: str = operator, better: str = better) -> str | None:
                pattern = re.escape(operator) + r"\s*None"
                if not re.search(pattern, source):
                    return None
                return re.sub(pattern, better + " None", source, count=1)

            if re.search(re.escape(operator) + r"\s*None", line):
                _patch(issue, path, content, _with_line(content, node.lineno, fix_none),
                       f"Replace '{operator} None' with '{better} None' at the reported location.")
            issues.append(issue)

    # Optional-returning lookups that raise KeyError on a missing key.
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name not in {"get", "find", "lookup", "fetch"}:
            continue
        annotation = ast.get_source_segment(content, node.returns) if node.returns else ""
        if not annotation or "None" not in annotation:
            continue
        for statement in ast.walk(node):
            if not isinstance(statement, ast.Return) or not isinstance(statement.value, ast.Subscript):
                continue
            mapping = statement.value.value
            if not isinstance(mapping, (ast.Attribute, ast.Name)):
                continue
            target = ast.get_source_segment(content, mapping) or ""
            key = ast.get_source_segment(content, statement.value.slice) or ""
            if not target or not key or statement.lineno != statement.end_lineno:
                continue
            issue = Issue(
                file_path=path,
                line=statement.lineno,
                column=statement.col_offset + 1,
                severity="high",
                category="logic",
                rule="py/keyerror-lookup",
                title="Lookup can raise KeyError instead of returning None",
                message=f"`{node.name}()` is declared optional but raises KeyError for an unknown key.",
                root_cause=(
                    f"`{node.name}()` is annotated as returning None when nothing matches, yet the body "
                    f"returns `{target}[{key}]` directly. A missing key raises KeyError, so every caller "
                    "that checks for None is unreachable and the failure escapes as an exception."
                ),
                suggestion=f"Return `{target}.get({key})` so a missing key yields None.",
                confidence=0.92,
            )

            def fix_keyerror(source: str, target: str = target, key: str = key) -> str | None:
                pattern = re.compile(r"return\s+" + re.escape(target) + r"\[" + re.escape(key) + r"\]\s*$")
                if not pattern.search(source):
                    return None
                return pattern.sub(f"return {target}.get({key})", source, count=1)

            _patch(
                issue,
                path,
                content,
                _with_line(content, statement.lineno, fix_keyerror),
                f"Return `{target}.get({key})` so a missing key yields None instead of KeyError.",
            )
            if issue.fix:
                issues.append(issue)

    # Bare except / mutable defaults / dangerous calls / long functions
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issue = Issue(
                file_path=path,
                line=node.lineno,
                column=node.col_offset + 1,
                severity="medium",
                category="logic",
                rule="py/bare-except",
                title="Bare except hides all failures",
                message="`except:` catches BaseException, including KeyboardInterrupt and SystemExit.",
                root_cause=(
                    "A bare except handler swallows every failure, so genuine defects become invisible "
                    "at runtime and the process cannot be interrupted cleanly."
                ),
                suggestion="Catch `Exception` explicitly and log the failure context.",
                confidence=0.95,
            )

            def fix_except(source: str) -> str | None:
                return re.sub(r"(\bexcept\s*):", r"\1 Exception:", source, count=1)

            _patch(issue, path, content, _with_line(content, node.lineno, fix_except),
                   "Narrow the handler to Exception so interrupts still propagate.")
            issues.append(issue)

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = [d for d in node.args.defaults if d is not None]
            defaults += [d for d in node.args.kw_defaults if d is not None]
            for default in defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(default, ast.Call) and isinstance(default.func, ast.Name)
                    and default.func.id in {"list", "dict", "set"}
                ):
                    issues.append(
                        Issue(
                            file_path=path,
                            line=default.lineno,
                            column=default.col_offset + 1,
                            severity="medium",
                            category="logic",
                            rule="py/mutable-default",
                            title="Mutable default argument is shared between calls",
                            message=f"`{node.name}` defaults to a mutable container that persists across calls.",
                            root_cause=(
                                "Default arguments are evaluated once, when the function object is created. "
                                "Mutations therefore leak between invocations."
                            ),
                            suggestion="Default to None and create the container inside the function body.",
                            confidence=0.93,
                        )
                    )
            body_lines = (node.end_lineno or node.lineno) - node.lineno
            if body_lines > 45:
                issues.append(
                    Issue(
                        file_path=path,
                        line=node.lineno,
                        column=1,
                        severity="info",
                        category="quality",
                        rule="py/long-function",
                        title=f"Long function '{node.name}' ({body_lines} lines)",
                        message="Large functions are harder to test and review.",
                        root_cause="The function mixes several responsibilities in a single scope.",
                        suggestion="Extract cohesive steps into named helpers with their own tests.",
                        confidence=0.6,
                    )
                )
            if len(node.args.args) > 6:
                issues.append(
                    Issue(
                        file_path=path,
                        line=node.lineno,
                        column=1,
                        severity="info",
                        category="quality",
                        rule="py/too-many-args",
                        title=f"'{node.name}' takes {len(node.args.args)} positional arguments",
                        message="Wide parameter lists usually signal a missing data structure.",
                        root_cause="Callers must remember positional order for many independent values.",
                        suggestion="Group related parameters into a dataclass or TypedDict.",
                        confidence=0.6,
                    )
                )

        if isinstance(node, ast.Call):
            name = _call_name(node.func)
            if name in {"eval", "exec", "compile", "__import__"}:
                issues.append(
                    Issue(
                        file_path=path,
                        line=node.lineno,
                        column=node.col_offset + 1,
                        severity="high",
                        category="security",
                        rule="py/dynamic-exec",
                        title=f"Dangerous dynamic execution via `{name}()`",
                        message=f"`{name}` evaluates untrusted input as code.",
                        root_cause=(
                            f"`{name}` executes arbitrary Python. Even when the current input is trusted, "
                            "the call site becomes an injection sink for any future data path."
                        ),
                        suggestion="Replace with an explicit mapping of allowed operations or `ast.literal_eval` for data.",
                        confidence=0.92,
                    )
                )
            if name in {"os.system", "subprocess.call", "subprocess.run", "subprocess.Popen"} and any(
                keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                for keyword in node.keywords
            ):
                issues.append(
                    Issue(
                        file_path=path,
                        line=node.lineno,
                        column=node.col_offset + 1,
                        severity="high",
                        category="security",
                        rule="py/shell-injection",
                        title="Shell invocation with shell=True",
                        message="Command strings passed to a shell can execute injected arguments.",
                        root_cause="The process is started with shell interpretation enabled, so user data can become shell syntax.",
                        suggestion="Pass an argument list and keep shell=False.",
                        confidence=0.9,
                    )
                )

    # Hardcoded secrets
    for index, line in enumerate(lines, start=1):
        match = SECRET_RE.search(line)
        if not match:
            continue
        key = match.group(1)
        issue = Issue(
            file_path=path,
            line=index,
            column=match.start(2) + 1,
            severity="critical",
            category="security",
            rule="py/hardcoded-secret",
            title=f"Hardcoded credential in `{key}`",
            message="A literal secret is committed into the source tree.",
            root_cause=(
                f"'{key}' is assigned a literal value at line {index}. Source code is copied, cached and "
                "exported as a ZIP, so the secret must be treated as compromised."
            ),
            suggestion=f"Read `{key.upper()}` from the environment and rotate the exposed value.",
            confidence=0.95,
        )
        if "import os" in content:
            def scrub(source: str, key: str = key) -> str | None:
                pattern = re.compile(
                    rf"""(?i)(\b{re.escape(key)}\s*[:=]\s*)['"][^'"\s]{{8,}}['"]"""
                )
                if not pattern.search(source):
                    return None
                return pattern.sub(lambda m: f'{m.group(1)}os.environ.get("{key.upper()}", "")', source, count=1)

            _patch(issue, path, content, _with_line(content, index, scrub),
                   "Load the credential from the environment instead of embedding it.")
            issue.suggestion = f"Replace the literal with `os.environ.get(\"{key.upper()}\", \"\")` and rotate it."
        issues.append(issue)

    # String-formatted SQL
    for match in PY_SQL_FORMAT_RE.finditer(content):
        line = content[: match.start()].count("\n") + 1
        issues.append(
            Issue(
                file_path=path,
                line=line,
                column=1,
                severity="high",
                category="security",
                rule="py/sql-concatenation",
                title="SQL statement built by interpolation",
                message="Query text is assembled with an f-string or concatenation.",
                root_cause="Interpolated values become part of the SQL grammar, which enables injection.",
                suggestion="Use bound parameters: `cursor.execute(sql, (value,))`.",
                confidence=0.85,
            )
        )

    # TODO markers
    for index, line in enumerate(lines, start=1):
        marker = TODO_RE.search(line)
        if marker and marker.group(1).upper() in {"FIXME", "XXX"}:
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=1,
                    severity="info",
                    category="quality",
                    rule="py/unresolved-marker",
                    title=f"Unresolved {marker.group(1).upper()} marker",
                    message=(marker.group(2) or "A known defect is annotated in place.").strip(),
                    root_cause="The author flagged this location as incomplete, so it is a known risk.",
                    suggestion="Resolve the marker or convert it into a tracked task.",
                    confidence=0.7,
                )
            )


def _call_name(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


# ───────────────────────────── JavaScript ─────────────────────────────

JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:(?P<clause>[^'"]*?)\s+from\s+)?|require\s*\(\s*|import\s*\(\s*)['"](?P<spec>\.{1,2}/[^'"]+)['"]""",
    re.M,
)
JS_RESOLVE_SUFFIXES = ("", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", "/index.js", "/index.ts", "/index.tsx")


def _strip_js_noise(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    source = re.sub(r"(?m)//.*$", "", source)
    source = re.sub(r"`(?:\\.|[^`\\])*`", "``", source)
    source = re.sub(r"'(?:\\.|[^'\\])*'", "''", source)
    source = re.sub(r'"(?:\\.|[^"\\])*"', '""', source)
    return source


def _brace_balance(source: str) -> int:
    clean = _strip_js_noise(source)
    return clean.count("{") - clean.count("}")


def _js_stub_for(spec_path: str, clause: str) -> str:
    named = re.findall(r"\{([^}]*)\}", clause or "")
    names = []
    for group in named:
        for entry in group.split(","):
            name = entry.strip().split(" as ")[-1].strip()
            if name:
                names.append(name)
    body = ['// Stub module created by NEXUS OS to resolve a missing import.', ""]
    if clause and "default" in clause:
        body.append("export default {};")
    if names:
        for name in names:
            body.append(f"export const {name} = null;")
    if not body[2:]:
        body.append("export default {};")
    body.append("")
    return "\n".join(body)


def _analyse_javascript(path: str, content: str, files: dict[str, str], issues: list[Issue]) -> None:
    lines = content.splitlines()
    balance = _brace_balance(content)
    if balance != 0:
        issues.append(
            Issue(
                file_path=path,
                line=len(lines),
                column=1,
                severity="critical",
                category="syntax",
                rule="js/unbalanced-braces",
                title="Unbalanced braces",
                message=f"{abs(balance)} unmatched '{'{' if balance > 0 else '}'}' character(s) detected.",
                root_cause=(
                    "Braces are opened and closed across the file without balancing. Parsing stops at the "
                    "first construct that cannot be closed, so the module will fail to load."
                ),
                suggestion="Re-indent the file and confirm every block and object literal is closed.",
                confidence=0.8,
            )
        )

    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("//"):
            continue

        if re.search(r"(?<![=!<>])==(?!=)", line) and "=>" not in line:
            issue = Issue(
                file_path=path,
                line=index,
                column=line.index("==") + 1,
                severity="medium",
                category="logic",
                rule="js/loose-equality",
                title="Loose equality comparison",
                message="`==` performs type coercion before comparing.",
                root_cause=(
                    "JavaScript's abstract equality coerces operands ('0' == false, '' == 0). "
                    "Values that look different can compare equal, producing branch conditions that "
                    "do not match the author's intent."
                ),
                suggestion="Use strict equality (`===` / `!==`).",
                confidence=0.9,
            )

            def tighten(source: str) -> str | None:
                updated = re.sub(r"(?<![=!<>])==(?!=)", "===", source, count=1)
                return updated if updated != source else None

            _patch(issue, path, content, _with_line(content, index, tighten),
                   "Replace the coercing comparison with strict equality.")
            issues.append(issue)

        if re.search(r"\bdebugger\b", line):
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=line.index("debugger") + 1,
                    severity="medium",
                    category="quality",
                    rule="js/debugger",
                    title="`debugger` statement left in source",
                    message="Execution pauses whenever developer tools are open.",
                    root_cause="A debugging breakpoint was committed with the feature code.",
                    suggestion="Remove the statement or gate it behind an explicit development flag.",
                    confidence=0.95,
                    fix={
                        "kind": "patch",
                        "file_path": path,
                        "content": _remove_line(content, index) or content,
                        "diff": unified_diff(path, content, _remove_line(content, index) or content),
                        "rationale": "Remove the committed breakpoint.",
                    },
                )
            )

        if re.match(r"\s*var\s+", line):
            issue = Issue(
                file_path=path,
                line=index,
                column=line.index("var") + 1,
                severity="low",
                category="quality",
                rule="js/var-declaration",
                title="Function-scoped `var` declaration",
                message="`var` hoists out of blocks and is redeclarable.",
                root_cause="The binding is not block scoped, so loops and closures can observe stale values.",
                suggestion="Use `let` for mutable bindings and `const` for values that do not change.",
                confidence=0.85,
            )
            _patch(issue, path, content, _with_line(content, index, lambda s: re.sub(r"\bvar\b", "let", s, count=1)),
                   "Switch the binding to block-scoped `let`.")
            issues.append(issue)

        if re.search(r"\beval\s*\(", line):
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=line.index("eval") + 1,
                    severity="high",
                    category="security",
                    rule="js/eval",
                    title="`eval()` executes arbitrary strings",
                    message="Dynamic code execution creates a direct injection sink.",
                    root_cause="Any value reaching this call is interpreted as JavaScript with the page's privileges.",
                    suggestion="Replace eval with JSON.parse or an explicit dispatch table.",
                    confidence=0.93,
                )
            )

        if re.search(r"\.innerHTML\s*=", line):
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=line.index("innerHTML") + 1,
                    severity="high",
                    category="security",
                    rule="js/innerhtml",
                    title="Unsanitised HTML assignment",
                    message="Assigning to innerHTML parses markup and inline handlers.",
                    root_cause="String content becomes DOM nodes; user-controlled data can inject script.",
                    suggestion="Use textContent for text, or sanitise the HTML with a reviewed library.",
                    confidence=0.85,
                )
            )

        if re.search(r"\bconsole\.(log|debug)\s*\(", line):
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=line.index("console") + 1,
                    severity="info",
                    category="quality",
                    rule="js/console-log",
                    title="Debug logging left in source",
                    message="Console output ships to every client.",
                    root_cause="Diagnostic logging was not removed after the feature was verified.",
                    suggestion="Remove the call or route it through a levelled logger.",
                    confidence=0.7,
                )
            )

        if re.search(r"['\"]http://", line):
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=1,
                    severity="medium",
                    category="security",
                    rule="js/insecure-transport",
                    title="Plaintext HTTP endpoint",
                    message="Traffic to this URL is unencrypted.",
                    root_cause="The URL scheme is http, so credentials and payloads can be read or modified in transit.",
                    suggestion="Use https and redirect any legacy callers.",
                    confidence=0.9,
                )
            )

        secret = SECRET_RE.search(line)
        if secret:
            issues.append(
                Issue(
                    file_path=path,
                    line=index,
                    column=secret.start(2) + 1,
                    severity="critical",
                    category="security",
                    rule="js/hardcoded-secret",
                    title=f"Hardcoded credential in `{secret.group(1)}`",
                    message="A literal secret is bundled into client code.",
                    root_cause=(
                        "Anything in a browser bundle is public. This literal must be treated as leaked "
                        "the moment the build is shipped."
                    ),
                    suggestion="Move the value to a server-side secret and rotate it.",
                    confidence=0.95,
                )
            )

    # Relative import resolution
    directory = posixpath.dirname(path)
    for match in JS_IMPORT_RE.finditer(content):
        spec = match.group("spec")
        clause = match.group("clause") or ""
        target = posixpath.normpath(posixpath.join(directory, spec))
        if target.startswith(".."):
            line = content[: match.start()].count("\n") + 1
            issues.append(
                Issue(
                    file_path=path,
                    line=line,
                    column=1,
                    severity="high",
                    category="security",
                    rule="js/import-outside-project",
                    title="Import escapes the project root",
                    message=f"`{spec}` resolves outside the workspace.",
                    root_cause="The module specifier walks above the project root, which is a path-traversal pattern.",
                    suggestion="Keep imports inside the project tree.",
                    confidence=0.9,
                )
            )
            continue
        if any(target + suffix in files for suffix in JS_RESOLVE_SUFFIXES):
            continue
        line = content[: match.start()].count("\n") + 1
        issue = Issue(
            file_path=path,
            line=line,
            column=1,
            severity="high",
            category="dependency",
            rule="js/unresolved-import",
            title=f"Missing local module '{spec}'",
            message=f"'{target}' does not exist in the project, so the bundle cannot resolve it.",
            root_cause=(
                f"The import at {path}:{line} points at '{spec}', but no matching file exists. "
                "The module graph is broken: the app raises a resolution error before any code runs."
            ),
            suggestion=f"Create '{target}.js' or correct the import specifier.",
            confidence=0.97,
        )
        stub_path = target if target.endswith((".js", ".ts")) else f"{target}.js"
        _create(issue, stub_path, _js_stub_for(stub_path, clause),
                f"Create the missing module '{stub_path}' so the import graph resolves.")
        issues.append(issue)


# ───────────────────────────── HTML / CSS / JSON ─────────────────────────────


def _analyse_html(path: str, content: str, files: dict[str, str], issues: list[Issue]) -> None:
    directory = posixpath.dirname(path)
    for match in re.finditer(r"""(?:src|href)\s*=\s*["'](?!https?:|//|#|data:|mailto:)([^"']+)["']""", content, re.I):
        target = posixpath.normpath(posixpath.join(directory, match.group(1).split("?")[0]))
        if target.startswith("..") or target not in files:
            line = content[: match.start()].count("\n") + 1
            issues.append(
                Issue(
                    file_path=path,
                    line=line,
                    column=1,
                    severity="medium",
                    category="dependency",
                    rule="html/missing-asset",
                    title=f"Missing asset '{match.group(1)}'",
                    message="The referenced file is not part of the project.",
                    root_cause=(
                        f"The browser requests this resource relative to '{path}', but the file is absent, "
                        "so the page loads with a 404 and incomplete styling or behaviour."
                    ),
                    suggestion="Add the asset or correct the path.",
                    confidence=0.95,
                )
            )
    if re.search(r"<script[^>]*>\s*[^<]*eval\(", content):
        issues.append(
            Issue(
                file_path=path,
                line=1,
                column=1,
                severity="medium",
                category="security",
                rule="html/inline-eval",
                title="Inline script uses eval",
                message="Inline markup contains dynamic execution.",
                root_cause="Inline script bypasses review boundaries and complicates CSP.",
                suggestion="Move behaviour into a module file and remove eval.",
                confidence=0.8,
            )
        )


def _analyse_css(path: str, content: str, issues: list[Issue]) -> None:
    clean = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
    balance = clean.count("{") - clean.count("}")
    if balance != 0:
        issues.append(
            Issue(
                file_path=path,
                line=content.count("\n") + 1,
                column=1,
                severity="medium",
                category="syntax",
                rule="css/unbalanced-braces",
                title="Unbalanced CSS braces",
                message=f"{abs(balance)} unmatched brace(s) detected.",
                root_cause="A rule block is not closed, so every subsequent rule is parsed inside it and silently dropped.",
                suggestion="Close the open rule and re-check the file after the last edited rule.",
                confidence=0.85,
            )
        )


def _analyse_json(path: str, content: str, issues: list[Issue]) -> None:
    try:
        json.loads(content)
    except json.JSONDecodeError as exc:
        issues.append(
            Issue(
                file_path=path,
                line=exc.lineno,
                column=exc.colno,
                severity="high",
                category="syntax",
                rule="json/syntax",
                title="Invalid JSON document",
                message=exc.msg,
                root_cause=f"The JSON parser failed at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
                suggestion="Fix the trailing comma, quote or bracket reported by the parser.",
                confidence=0.99,
            )
        )


# ───────────────────────────── Cross-file ─────────────────────────────


def _resolve_python_import(module: str, level: int, source_path: str, files: dict[str, str]) -> str | None:
    if level > 0:
        base = posixpath.dirname(source_path)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        parts = [part for part in module.split(".") if part]
        candidate = posixpath.normpath(posixpath.join(base, *parts)) if parts else base
    else:
        candidate = module.replace(".", "/")
    if not candidate or candidate == ".":
        candidate = posixpath.dirname(source_path)

    for path in (f"{candidate}/__init__.py", f"{candidate}.py"):
        if path in files:
            return path

    prefix = candidate.rstrip("/") + "/"
    if any(path.startswith(prefix) and path.endswith(".py")
           for path in files):
        return candidate

    return None


def _analyse_python_imports(path: str, content: str, files: dict[str, str], issues: list[Issue]) -> None:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return
    top_levels = {item.split("/")[0] for item in files if "/" in item}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if not node.module and not node.level:
            continue
        module = node.module or ""
        relative = node.level > 0
        if not relative and module.split(".")[0] not in top_levels:
            continue
        resolved = _resolve_python_import(module, node.level, path, files)
        if resolved:
            continue
        display = ("." * node.level) + module
        issue = Issue(
            file_path=path,
            line=node.lineno,
            column=node.col_offset + 1,
            severity="high",
            category="dependency",
            rule="py/unresolved-local-import",
            title=f"Missing local module '{display}'",
            message=f"`from {display} import ...` cannot resolve to a file in this project.",
            root_cause=(
                f"The import at {path}:{node.lineno} targets a module that is not part of the project tree, "
                "so importing this file raises ModuleNotFoundError before any logic executes."
            ),
            suggestion=f"Create the module for '{display}' or correct the import path.",
            confidence=0.97,
        )
        issue.suggestion = (
            "Check the import path and implement the missing module. "
            "Placeholder implementations are not generated automatically."
        )
        issues.append(issue)



def project_metrics(files: dict[str, str]) -> dict[str, Any]:
    by_language: dict[str, dict[str, int]] = {}
    total_lines = 0
    for path, content in files.items():
        language = detect_language(path)
        line_count = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
        total_lines += line_count
        bucket = by_language.setdefault(language, {"files": 0, "lines": 0})
        bucket["files"] += 1
        bucket["lines"] += line_count
    languages = [
        {"language": name, **stats} for name, stats in sorted(by_language.items(), key=lambda item: -item[1]["lines"])
    ]
    return {
        "file_count": len(files),
        "line_count": total_lines,
        "languages": languages,
        "has_readme": any(path.lower().startswith("readme") for path in files),
        "has_tests": any(PYTEST_FILE.search(path) or ".test." in path for path in files),
    }


def compute_health(issues: list[dict] | list[Issue]) -> int:
    score = 100
    for issue in issues:
        severity = issue["severity"] if isinstance(issue, dict) else issue.severity
        score -= SEVERITY_WEIGHT.get(severity, 0)
    return max(0, min(100, score))


def analyze_file(path: str, content: str, files: dict[str, str]) -> list[Issue]:
    issues: list[Issue] = []
    language = detect_language(path)
    if language == "python":
        _analyse_python(path, content, files, issues)
        _analyse_python_imports(path, content, files, issues)
    elif language in ("javascript", "typescript"):
        _analyse_javascript(path, content, files, issues)
    elif language == "html":
        _analyse_html(path, content, files, issues)
    elif language == "css":
        _analyse_css(path, content, issues)
    elif language == "json":
        _analyse_json(path, content, issues)
    return issues


def analyze_project(files: dict[str, str]) -> list[Issue]:
    issues: list[Issue] = []
    for path, content in sorted(files.items()):
        issues.extend(analyze_file(path, content, files))

    metrics = project_metrics(files)
    if not metrics["has_tests"]:
        issues.append(
            Issue(
                file_path=next(iter(sorted(files)), ""),
                line=1,
                column=1,
                severity="medium",
                category="test",
                rule="project/missing-tests",
                title="No automated tests in the project",
                message="No test files were found.",
                root_cause=(
                    "Nothing in the project imports the production modules under a test harness, so "
                    "regressions are only visible when a human runs the app."
                ),
                suggestion="Generate a test suite from the debugger, then run it in the sandbox.",
                confidence=0.9,
            )
        )
    if not metrics["has_readme"]:
        issues.append(
            Issue(
                file_path=next(iter(sorted(files)), ""),
                line=1,
                column=1,
                severity="low",
                category="quality",
                rule="project/missing-readme",
                title="Project has no README",
                message="Setup and run instructions are not documented.",
                root_cause="New contributors cannot reproduce the environment or the run command.",
                suggestion="Add a README describing setup, run and test commands.",
                confidence=0.8,
            )
        )

    # Collapse exact duplicates (same rule + location).
    unique: dict[tuple, Issue] = {}
    for issue in issues:
        key = (issue.file_path, issue.line, issue.rule)
        if key not in unique:
            unique[key] = issue
    return sorted(unique.values(), key=lambda item: (SEVERITY_ORDER.get(item.severity, 9), item.file_path, item.line))
