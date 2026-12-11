from fastapi import APIRouter, Header, HTTPException
from .. import repository
from ..services import preview
router = APIRouter(prefix='/api/projects', tags=['live-preview'])
@router.post('/{project_id}/preview/start')
def start(project_id: str, x_nexus_preview: str = Header(default="")):
    if x_nexus_preview != "1": raise HTTPException(403, "Preview control header required")
    repository.get_project(project_id)
    return preview.start(project_id)
@router.post('/{project_id}/preview/stop')
def stop(project_id: str, x_nexus_preview: str = Header(default="")):
    if x_nexus_preview != "1": raise HTTPException(403, "Preview control header required")
    repository.get_project(project_id)
    return preview.stop(project_id)
@router.get('/{project_id}/preview/status')
def status(project_id: str):
    repository.get_project(project_id)
    return preview.status(project_id)
