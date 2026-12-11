"""Test generation and execution.

Python test cases are generated from the module AST with inferred sample
arguments, written into the project, then executed by the sandbox runner using
pytest. Every reported pass/fail comes from that real execution.
"""
from __future__ import annotations

import ast
import json
import posixpath
import re
from dataclasses import dataclass
from typing import Any

from .. import db
from ..security import ValidationError, detect_language, normalise_path
from .sandbox import sandbox

SAMPLE_BY_NAME = {
    "id": "1",
    "item_id": "1",
    "note_id": "1",
    "count": "1",
    "limit": "10",
    "quantity": "2",
    "amount": "19.5",
    "price": "19.5",
    "total": "19.5",
    "title": '"NEXUS sample"',
    "name": '"NEXUS sample"',
    "query": '"sample"',
    "search": '"sample"',
    "text": '"sample"',
    "body": '"sample body"',
    "detail": '"sample detail"',
    "status": '"open"',
}
SKIP_PARAMS = {"self", "cls", "db_path", "db", "conn", "connection", "cursor", "session"}


@dataclass
class TestCase:
    name: str
    target: str
    kind: str


def _sample_for(annotation: str | None, name: str) -> str | None:
    if annotation:
        base = annotation.replace("Optional[", "").rstrip("]")
        if base in {"int"}:
            return "1"
        if base == "float":
            return "1.5"
        if base == "str":
            return '"sample"'
        if base == "bool":
            return "True"
        if base.startswith(("list", "List", "Sequence")):
            return "[]"
        if base.startswith(("dict", "Dict", "Mapping")):
            return "{}"
    return SAMPLE_BY_NAME.get(name)


def _annotation_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001
        return None


def _call_for(function: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str | None, list[str]]:
    if isinstance(function, ast.AsyncFunctionDef):
        return None, ["Async functions require an event loop; skipped by the generator."]
    notes: list[str] = []
    positional = function.args.posonlyargs + function.args.args
    first_optional = len(positional) - len(function.args.defaults)
    kwargs: list[str] = []
    for index, argument in enumerate(positional):
        if argument.arg in SKIP_PARAMS:
            continue
        if index >= first_optional:
            notes.append(f"{argument.arg} uses its default")
            continue
        value = _sample_for(_annotation_name(argument.annotation), argument.arg)
        if value is None:
            return None, [f"Cannot infer a value for required argument '{argument.arg}'."]
        kwargs.append(f"{argument.arg}={value}")
    kwonly = [arg for arg in function.args.kwonlyargs if arg.arg not in SKIP_PARAMS]
    for argument in kwonly:
        value = _sample_for(_annotation_name(argument.annotation), argument.arg)
        if value:
            kwargs.append(f"{argument.arg}={value}")
    return ", ".join(kwargs), notes


def generate_tests(files: dict[str, str], target_path: str) -> dict[str, Any]:
    target = normalise_path(target_path)
    if target not in files:
        raise ValidationError(f"Target file '{target}' does not exist.")
    if detect_language(target) != "python":
        raise ValidationError("Automatic test generation currently supports Python modules only.")
    if target.endswith("__init__.py"):
        raise ValidationError("Choose a concrete module, not a package initialiser.")
    content = files[target]
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        raise ValidationError(
            f"Cannot generate tests while the module has a syntax error (line {exc.lineno}: {exc.msg})."
        ) from exc

    functions = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_")
    ]
    if not functions:
        raise ValidationError("No public top-level functions were found to test.")

    module_name = "target_" + re.sub(r"\W+", "_", posixpath.splitext(posixpath.basename(target))[0])
    lines = [
        f'"""Generated smoke tests for {target}.',
        "",
        "Produced by the NEXUS OS testing agent from the module AST. Each case executes the",
        "real function inside the sandbox; a pass means the call completed without raising.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import importlib.util",
        "import sys",
        "from pathlib import Path",
        "",
        "ROOT = Path(__file__).resolve().parents[1]",
        "sys.path.insert(0, str(ROOT))",
        "",
        "",
        "def _load_module():",
        f'    target = ROOT / {target!r}',
        f'    spec = importlib.util.spec_from_file_location({module_name!r}, target)',
        "    module = importlib.util.module_from_spec(spec)",
        "    assert spec.loader is not None",
        "    sys.modules[spec.name] = module",
        "    spec.loader.exec_module(module)",
        "    return module",
        "",
        "",
        "module = _load_module()",
        "",
        "",
        "def test_module_imports() -> None:",
        "    assert module is not None",
        "",
    ]
    cases = [{"name": "test_module_imports", "target": target, "kind": "import"}]
    skipped: list[str] = []
    for function in functions[:8]:
        call, notes = _call_for(function)
        if call is None:
            skipped.extend(f"{function.name}: {note}" for note in notes)
            continue
        safe_name = re.sub(r"\W+", "_", function.name)
        test_name = f"test_{safe_name}_executes"
        lines.extend(
            [
                "",
                f"def {test_name}() -> None:",
                f'    """Execute {function.name} with generated sample arguments."""',
                f"    module.{function.name}({call})",
                "",
            ]
        )
        cases.append({"name": test_name, "target": function.name, "kind": "smoke"})

    stem = re.sub(r"[^a-z0-9]+", "_", posixpath.splitext(target)[0].replace("/", "_")).strip("_")
    test_path = f"tests/test_generated_{stem}.py"
    return {
        "path": test_path,
        "content": "\n".join(lines).rstrip() + "\n",
        "cases": cases,
        "skipped": skipped,
        "target": target,
    }


def _test_files(files: dict[str, str]) -> list[str]:
    return sorted(
        path for path in files
        if detect_language(path) == "python"
        and (path.startswith("tests/") or "/tests/" in path or posixpath.basename(path).startswith("test_"))
        and posixpath.basename(path).endswith(".py")
    )


def run_tests(project_id: str, files: dict[str, str], timeout: int = 25) -> dict[str, Any]:
    test_files = _test_files(files)
    if not test_files:
        raise ValidationError("No Python test files exist. Generate tests first.")
    result = sandbox.run(files, test_files[0], language="python", timeout=timeout, argv=test_files[1:], kind="pytest")
    output = (result.stdout + "\n" + result.stderr).strip()
    cases: list[dict] = []
    seen: set[str] = set()
    for line in output.splitlines():
        match = re.match(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)", line.strip())
        if not match:
            continue
        case_id = match.group(1).replace("\\", "/")
        if case_id in seen:
            continue
        seen.add(case_id)
        cases.append({"name": case_id, "status": match.group(2).lower()})

    def count(label: str) -> int:
        found = re.search(rf"(\d+) {label}", output)
        return int(found.group(1)) if found else 0

    passed = count("passed")
    failed = count("failed") + count("error") + count("errors")
    total = passed + failed + count("skipped")
    if not passed and not failed and cases:
        passed = sum(1 for case in cases if case["status"] in {"passed", "xfail", "xpass"})
        failed = sum(1 for case in cases if case["status"] in {"failed", "error"})
        total = len(cases)
    status = "passed" if result.exit_code == 0 and failed == 0 and passed > 0 else ("failed" if failed else "error")

    record = {
        "id": db.new_id("test_"),
        "project_id": project_id,
        "file_path": test_files[0],
        "status": status,
        "total": total,
        "passed": passed,
        "failed": failed,
        "duration_ms": result.duration_ms,
        "output": output[:20000],
        "cases": cases,
        "isolation": result.isolation,
        "created_at": db.now(),
    }
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO test_runs (id, project_id, file_path, status, total, passed, failed, duration_ms, output, cases, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record["id"], project_id, record["file_path"], status, total, passed, failed,
                result.duration_ms, record["output"], json.dumps(cases), record["created_at"],
            ),
        )
    return record
