"""Sandboxed execution, project terminal and run history."""
from __future__ import annotations

import shlex

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import db, repository, ws
from ..security import NotFoundError, ValidationError, detect_language, normalise_path
from ..services.sandbox import sandbox

router = APIRouter(prefix="/api/projects", tags=["execution"])


class ExecuteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=180)
    argv: list[str] = Field(default_factory=list, max_length=12)
    timeout: int | None = Field(default=None, ge=1, le=30)


class TerminalRequest(BaseModel):
    command: str = Field(min_length=1, max_length=400)


def _record(
    project_id: str,
    file_path: str,
    language: str,
    kind: str,
    result,
) -> dict:
    record = {
        "id": db.new_id("exec_"),
        "project_id": project_id,
        "file_path": file_path,
        "language": language,
        "status": result.status,
        "exit_code": result.exit_code,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "duration_ms": result.duration_ms,
        "isolation": result.isolation,
        "kind": kind,
        "created_at": db.now(),
    }
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO executions (id, project_id, file_path, language, status, exit_code, stdout, stderr, "
            "duration_ms, isolation, kind, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record["id"], project_id, file_path, language, record["status"], record["exit_code"],
                record["stdout"][:40000], record["stderr"][:40000], record["duration_ms"],
                record["isolation"], kind, record["created_at"],
            ),
        )
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"), project_id,
                "execution.completed" if result.status == "ok" else "execution.failed",
                f"{kind.capitalize()} {result.status}",
                f"{file_path} · {result.duration_ms} ms · {result.isolation}",
                db.now(),
            ),
        )
    record["blocked_reason"] = result.blocked_reason
    record["truncated"] = result.truncated
    record["timed_out"] = result.timed_out
    return record


@router.post("/{project_id}/execute")
async def execute(project_id: str, payload: ExecuteRequest) -> dict:
    repository.get_project(project_id)
    path = normalise_path(payload.path)
    files = repository.files_map(project_id)
    if path not in files:
        raise NotFoundError(f"'{path}' does not exist in this project.")
    language = detect_language(path)
    result = sandbox.run(files, path, language=language, timeout=payload.timeout, argv=payload.argv, kind="run")
    record = _record(project_id, path, language, "run", result)
    await ws.emit(
        project_id,
        "execution.completed",
        f"Executed {path}",
        f"{result.status} · exit {result.exit_code} · {result.duration_ms} ms",
        {"execution": {key: record[key] for key in ("id", "status", "exit_code", "duration_ms", "isolation")}},
    )
    return {"execution": record}


@router.get("/{project_id}/executions")
def executions(project_id: str) -> dict:
    repository.get_project(project_id)
    return {"executions": repository.executions(project_id), "sandbox": sandbox.status()}


HELP = """NEXUS terminal — project-scoped commands (no host shell)
  help                     show this reference
  ls [dir]                 list project files
  tree                     directory tree
  cat <path>               print a file
  wc <path>                line and byte counts
  grep <term>              search every file
  run <path> [args...]     execute a Python or JavaScript file
  pytest                   run the project test suite
  clear                    clear the transcript

Every command operates on this project's files inside the sandbox.
"""


@router.post("/{project_id}/terminal")
async def terminal(project_id: str, payload: TerminalRequest) -> dict:
    project = repository.get_project(project_id)
    files = repository.files_map(project_id)
    raw = payload.command.strip()
    try:
        parts = shlex.split(raw, posix=True)
    except ValueError as exc:
        return {"output": f"parse error: {exc}", "status": "error", "command": raw}
    if not parts:
        return {"output": "", "status": "ok", "command": raw}

    verb, args = parts[0].lower(), parts[1:]

    def find(target: str) -> str:
        clean = normalise_path(target)
        if clean not in files:
            raise NotFoundError(f"no such file: {clean}")
        return clean

    if verb in {"help", "?"}:
        return {"output": HELP, "status": "ok", "command": raw}

    if verb == "ls":
        prefix = normalise_path(args[0]).rstrip("/") + "/" if args and args[0] not in {".", "/"} else ""
        entries = sorted(path for path in files if path.startswith(prefix))
        if not entries:
            return {"output": f"empty: {prefix or project['name']}", "status": "ok", "command": raw}
        width = max(len(path) for path in entries)
        lines = [f"{path:<{width}}  {len(files[path].encode('utf-8')):>7} B" for path in entries]
        return {"output": "\n".join(lines), "status": "ok", "command": raw}

    if verb == "tree":
        lines: list[str] = [project["name"]]
        for path in sorted(files):
            depth = path.count("/")
            lines.append(f"{'  ' * depth}{path.split('/')[-1]}")
        return {"output": "\n".join(lines), "status": "ok", "command": raw}

    if verb == "cat":
        if not args:
            return {"output": "usage: cat <path>", "status": "error", "command": raw}
        path = find(args[0])
        return {"output": files[path], "status": "ok", "command": raw}

    if verb == "wc":
        if not args:
            return {"output": "usage: wc <path>", "status": "error", "command": raw}
        path = find(args[0])
        content = files[path]
        return {
            "output": f"{content.count(chr(10)) + 1} lines  {len(content.encode('utf-8'))} bytes  {path}",
            "status": "ok",
            "command": raw,
        }

    if verb == "grep":
        if not args:
            return {"output": "usage: grep <term>", "status": "error", "command": raw}
        needle = args[0].lower()
        hits: list[str] = []
        for path in sorted(files):
            for number, line in enumerate(files[path].splitlines(), start=1):
                if needle in line.lower():
                    hits.append(f"{path}:{number}: {line.strip()[:160]}")
        return {"output": "\n".join(hits[:400]) or f"no matches for '{args[0]}'", "status": "ok", "command": raw}

    if verb in {"run", "python", "node"}:
        if not args:
            return {"output": "usage: run <path> [args...]", "status": "error", "command": raw}
        path = find(args[0])
        result = sandbox.run(files, path, language=detect_language(path), argv=args[1:], kind="run")
        record = _record(project_id, path, detect_language(path), "terminal", result)
        output = (result.stdout or "") + (("\n" + result.stderr) if result.stderr else "")
        if result.blocked_reason:
            output = result.blocked_reason
        await ws.emit(project_id, "execution.completed", f"Terminal ran {path}", result.status)
        return {
            "output": output.strip() or f"[{result.status}] no output",
            "status": result.status,
            "exit_code": result.exit_code,
            "duration_ms": result.duration_ms,
            "isolation": result.isolation,
            "execution_id": record["id"],
            "command": raw,
        }

    if verb == "pytest":
        from ..services.testing import run_tests

        result = run_tests(project_id, files)
        output = result["output"] or f"{result['passed']} passed, {result['failed']} failed"
        await ws.emit(project_id, "tests.completed", "Terminal ran pytest", f"{result['passed']}/{result['total']} passed")
        return {
            "output": output,
            "status": result["status"],
            "summary": {key: result[key] for key in ("total", "passed", "failed", "duration_ms")},
            "command": raw,
        }

    if verb == "clear":
        return {"output": "", "status": "ok", "clear": True, "command": raw}

    return {
        "output": f"{verb}: command not available. This terminal is project-scoped; type 'help'.",
        "status": "error",
        "command": raw,
    }
