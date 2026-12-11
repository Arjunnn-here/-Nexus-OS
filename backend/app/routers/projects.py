"""Project CRUD, overview and task board."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Body
from pydantic import BaseModel, Field

from .. import db, repository
from ..security import ConflictError, ValidationError
from ..services import agents, llm
from ..services.analyzer import project_metrics
from ..services.sandbox import sandbox
from ..services.intake import create_project, persist_analysis

router = APIRouter(prefix="/api/projects", tags=["projects"])

TASK_STATUSES = {"pending", "running", "done", "blocked"}


class ProjectCreate(BaseModel):
    prompt: str = Field(min_length=8, max_length=2000)
    name: str | None = Field(default=None, max_length=80)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=600)
    status: str | None = Field(default=None, pattern="^(active|archived)$")


class TaskUpdate(BaseModel):
    status: Literal["pending", "running", "done", "blocked"]


@router.get("")
def list_projects() -> dict:
    projects = repository.list_projects()
    return {"projects": projects, "count": len(projects)}


@router.post("", status_code=201)
def new_project(payload: ProjectCreate) -> dict:
    return create_project(payload.prompt, payload.name)


@router.get("/{project_id}")
def read_project(project_id: str) -> dict:
    return {"project": repository.get_project(project_id)}


@router.patch("/{project_id}")
def update_project(project_id: str, payload: ProjectUpdate) -> dict:
    repository.get_project(project_id)
    changes: list[str] = []
    values: list[object] = []
    if payload.name is not None:
        changes.append("name = ?")
        values.append(payload.name.strip())
    if payload.description is not None:
        changes.append("description = ?")
        values.append(payload.description.strip())
    if payload.status is not None:
        changes.append("status = ?")
        values.append(payload.status)
    if not changes:
        return {"project": repository.get_project(project_id)}
    values.extend([db.now(), project_id])
    with db.tx() as conn:
        conn.execute(f"UPDATE projects SET {', '.join(changes)}, updated_at = ? WHERE id = ?", values)
    return {"project": repository.get_project(project_id)}


@router.delete("/{project_id}")
def delete_project(project_id: str) -> dict:
    repository.get_project(project_id)
    with db.tx() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return {"deleted": project_id}


@router.get("/{project_id}/overview")
def overview(project_id: str) -> dict:
    project = repository.get_project(project_id)
    files = repository.file_rows(project_id)
    contents = repository.files_map(project_id)
    test_run = repository.latest_test_run(project_id)
    return {
        "project": project,
        "files": files,
        "tasks": repository.tasks(project_id),
        "issues": repository.issues(project_id, status="open"),
        "proposals": repository.proposals(project_id, status="proposed"),
        "runs": repository.runs(project_id),
        "messages": repository.recent_messages(project_id, limit=60),
        "executions": repository.executions(project_id, limit=12),
        "events": repository.events(project_id, limit=24),
        "test_run": test_run,
        "metrics": project_metrics(contents),
        "agents": agents.agent_catalog(),
        "sandbox": sandbox.status(),
        "llm": llm.status(),
    }


@router.post("/{project_id}/scan")
def rescan(project_id: str) -> dict:
    repository.get_project(project_id)
    result = persist_analysis(project_id)
    return {
        "issues": result["issues"],
        "proposals_created": result["proposals_created"],
        "metrics": result["metrics"],
        "health": result["health"],
        "project": result["project"],
    }


@router.get("/{project_id}/tasks")
def list_tasks(project_id: str) -> dict:
    repository.get_project(project_id)
    rows = repository.tasks(project_id)
    summary = {status: sum(1 for row in rows if row["status"] == status) for status in TASK_STATUSES}
    return {"tasks": rows, "summary": summary}


@router.patch("/{project_id}/tasks/{task_id}")
def update_task(project_id: str, task_id: str, payload: TaskUpdate) -> dict:
    repository.get_project(project_id)
    with db.read() as conn:
        row = conn.execute(
            "SELECT id FROM tasks WHERE id = ? AND project_id = ?", (task_id, project_id)
        ).fetchone()
    if row is None:
        raise repository.NotFoundError("Task not found.")
    with db.tx() as conn:
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (payload.status, db.now(), task_id)
        )
    project = repository.refresh_project(project_id)
    return {"task": next((task for task in repository.tasks(project_id) if task["id"] == task_id), None),
            "project": project}


@router.get("/{project_id}/proposals")
def list_proposals(project_id: str, status: str | None = None) -> dict:
    repository.get_project(project_id)
    if status and status not in {"proposed", "applied", "rejected", "superseded", "stale"}:
        raise ValidationError("Unknown proposal status filter.")
    return {"proposals": repository.proposals(project_id, status=status)}


@router.get("/{project_id}/proposals/{proposal_id}")
def read_proposal(project_id: str, proposal_id: str) -> dict:
    proposal = repository.get_proposal(proposal_id)
    if proposal["project_id"] != project_id:
        raise repository.NotFoundError("Proposal not found.")
    return {"proposal": proposal}


@router.post("/{project_id}/proposals/{proposal_id}/apply")
def apply_proposal(project_id: str, proposal_id: str) -> dict:
    proposal = repository.get_proposal(proposal_id)
    if proposal["project_id"] != project_id:
        raise repository.NotFoundError("Proposal not found.")
    try:
        result = agents.apply_proposal(proposal_id)
    except ConflictError:
        raise
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"),
                project_id,
                "proposal.applied",
                "Patch applied",
                f"{proposal['agent']} · {proposal['file_path']}",
                db.now(),
            ),
        )
    return result


@router.post("/{project_id}/proposals/{proposal_id}/reject")
def reject_proposal(
    project_id: str, proposal_id: str, payload: dict = Body(default_factory=dict)
) -> dict:
    proposal = repository.get_proposal(proposal_id)
    if proposal["project_id"] != project_id:
        raise repository.NotFoundError("Proposal not found.")
    reason = str(payload.get("reason", ""))[:300]
    rejected = agents.reject_proposal(proposal_id, reason)
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (db.new_id("evt_"), project_id, "proposal.rejected", "Patch rejected", reason or proposal["file_path"], db.now()),
        )
    return {"proposal": rejected}
