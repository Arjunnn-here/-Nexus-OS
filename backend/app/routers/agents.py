"""Multi-agent missions and their message streams."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import repository, ws
from ..security import ConflictError
from ..services import agents

router = APIRouter(prefix="/api", tags=["agents"])


class MissionRequest(BaseModel):
    mission: str = Field(min_length=6, max_length=2000)
    use_ai: bool = True


@router.get("/agents/catalog")
def catalog() -> dict:
    return {"agents": agents.agent_catalog()}


@router.get("/projects/{project_id}/agents/runs")
def list_runs(project_id: str) -> dict:
    repository.get_project(project_id)
    return {"runs": repository.runs(project_id)}


@router.post("/projects/{project_id}/agents/runs", status_code=202)
async def start_run(project_id: str, payload: MissionRequest) -> dict:
    repository.get_project(project_id)
    active = [run for run in repository.runs(project_id) if run["status"] == "running"]
    if active:
        raise HTTPException(
            status_code=409,
            detail=f"Mission '{active[0]['mission'][:60]}' is still running. Wait for it to finish.",
        )
    if not repository.files_map(project_id):
        raise ConflictError("This project has no files for the agents to review.")

    mission = payload.mission.strip()
    asyncio.create_task(agents.run_mission(project_id, mission, use_ai=payload.use_ai))
    await ws.emit(project_id, "agent.mission_queued", "Mission queued", mission[:200])
    return {"accepted": True, "mission": mission, "stream": f"/ws/projects/{project_id}"}


@router.get("/projects/{project_id}/agents/runs/{run_id}")
def read_run(project_id: str, run_id: str) -> dict:
    run = repository.get_run(run_id)
    if run["project_id"] != project_id:
        raise repository.NotFoundError("Run not found.")
    return {"run": run, "messages": repository.messages(run_id)}
