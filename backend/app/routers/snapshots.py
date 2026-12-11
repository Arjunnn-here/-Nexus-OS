"""Snapshots, restore and ZIP export."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from .. import db, repository, ws
from ..services import snapshots

router = APIRouter(prefix="/api/projects", tags=["snapshots"])


class SnapshotCreate(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    message: str = Field(default="", max_length=300)


@router.get("/{project_id}/snapshots")
def list_snapshots(project_id: str) -> dict:
    repository.get_project(project_id)
    return {"snapshots": repository.snapshots(project_id)}


@router.post("/{project_id}/snapshots", status_code=201)
async def create(project_id: str, payload: SnapshotCreate) -> dict:
    repository.get_project(project_id)
    snapshot = snapshots.create_snapshot(project_id, payload.label, kind="manual", message=payload.message)
    await ws.emit(project_id, "snapshot.created", f"Snapshot '{snapshot['label']}'", snapshot["message"])
    return {"snapshot": snapshot}


@router.post("/{project_id}/snapshots/{snapshot_id}/restore")
async def restore(project_id: str, snapshot_id: str) -> dict:
    repository.get_project(project_id)
    result = snapshots.restore_snapshot(project_id, snapshot_id)
    snapshot = snapshots.create_snapshot(
        project_id,
        f"Restored · {result['snapshot']['label']}",
        kind="auto",
        message=f"Safety snapshot before restoring {snapshot_id}",
    )
    repository.refresh_project(project_id)
    await ws.emit(
        project_id,
        "snapshot.restored",
        "Snapshot restored",
        f"{result['snapshot']['label']} · {result['restored_files']} files",
    )
    return {
        "snapshot": result["snapshot"],
        "restored_files": result["restored_files"],
        "safety_snapshot": snapshot,
        "project": repository.get_project(project_id),
    }


@router.delete("/{project_id}/snapshots/{snapshot_id}")
def delete(project_id: str, snapshot_id: str) -> dict:
    repository.get_project(project_id)
    snapshots.delete_snapshot(project_id, snapshot_id)
    return {"deleted": snapshot_id}


@router.get("/{project_id}/export")
def export(project_id: str) -> Response:
    project = repository.get_project(project_id)
    payload, filename = snapshots.export_zip(project_id)
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (db.new_id("evt_"), project_id, "project.exported", "Project exported", filename, db.now()),
        )
    ascii_name = filename.encode("ascii", "ignore").decode() or "project.zip"
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
            "X-Project": project["id"],
        },
    )
