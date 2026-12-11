"""Intelligent debugger routes: findings, generated tests and pytest runs."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import db, repository, ws
from ..security import NotFoundError
from ..services import testing

router = APIRouter(prefix="/api/projects", tags=["debugger"])


class GenerateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=180)


class RunTestsRequest(BaseModel):
    timeout: int | None = Field(default=None, ge=5, le=30)


@router.get("/{project_id}/issues")
def list_issues(project_id: str, status: str | None = None) -> dict:
    repository.get_project(project_id)
    if status and status not in {"open", "fixed", "ignored"}:
        raise NotFoundError("Unknown issue status filter.")
    issues = repository.issues(project_id, status=status)
    summary: dict[str, int] = {}
    for issue in issues:
        summary[issue["severity"]] = summary.get(issue["severity"], 0) + 1
    return {"issues": issues, "summary": summary, "count": len(issues)}


@router.post("/{project_id}/issues/{issue_id}/dismiss")
def dismiss_issue(project_id: str, issue_id: str) -> dict:
    repository.get_project(project_id)
    with db.tx() as conn:
        cursor = conn.execute(
            "UPDATE issues SET status = 'ignored' WHERE id = ? AND project_id = ?", (issue_id, project_id)
        )
        if cursor.rowcount == 0:
            raise NotFoundError("Issue not found.")
    project = repository.refresh_project(project_id)
    return {"project": project, "dismissed": issue_id}


@router.post("/{project_id}/tests/generate", status_code=201)
async def generate(project_id: str, payload: GenerateRequest) -> dict:
    repository.get_project(project_id)
    files = repository.files_map(project_id)
    generated = testing.generate_tests(files, payload.path)
    file = repository.add_file(project_id, generated["path"], generated["content"])
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"),
                project_id,
                "tests.generated",
                "Tests generated",
                f"{generated['path']} · {len(generated['cases'])} cases from {generated['target']}",
                db.now(),
            ),
        )
    project = repository.refresh_project(project_id)
    await ws.emit(project_id, "tests.generated", "Tests generated", generated["path"])
    return {
        "file": file,
        "cases": generated["cases"],
        "skipped": generated["skipped"],
        "target": generated["target"],
        "project": project,
    }


@router.post("/{project_id}/tests/run")
async def run(project_id: str, payload: RunTestsRequest) -> dict:
    repository.get_project(project_id)
    files = repository.files_map(project_id)
    result = testing.run_tests(project_id, files, timeout=payload.timeout or 25)
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"),
                project_id,
                "tests.completed" if result["status"] == "passed" else "tests.failed",
                f"Test run {result['status']}",
                f"{result['passed']}/{result['total']} passed · {result['duration_ms']} ms",
                db.now(),
            ),
        )
    await ws.emit(
        project_id,
        "tests.completed",
        f"Test run {result['status']}",
        f"{result['passed']}/{result['total']} passed",
        {"test_run": {key: result[key] for key in ("id", "status", "total", "passed", "failed")}},
    )
    return {"test_run": result}


@router.get("/{project_id}/tests")
def history(project_id: str) -> dict:
    repository.get_project(project_id)
    return {
        "latest": repository.latest_test_run(project_id),
        "runs": repository.test_runs(project_id),
    }


class RepairRequest(BaseModel):
    use_ai: bool = False
    apply: bool = False


@router.post('/{project_id}/repair')
def repair_project(project_id: str, payload: RepairRequest) -> dict:
    from ..services.repair import repair
    return repair(project_id, use_ai=payload.use_ai, apply=payload.apply)
