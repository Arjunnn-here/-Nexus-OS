"""NEXUS OS API.

Serves the JSON API, the WebSocket event stream and (when built) the compiled
single-page client from ``frontend/dist``.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, repository
from .config import ROOT_DIR, settings
from .routers import agents, analytics, debug, executions, files, projects, snapshots, system, preview, preview_gateway, developer
from .security import ConflictError, NotFoundError, ValidationError
from .services.seed import ensure_sample_project
from .ws import manager

DIST_DIR = ROOT_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.ensure_db()
    if settings.seed_sample:
        try:
            await asyncio.to_thread(ensure_sample_project)
        except Exception as exc:  # noqa: BLE001 - seeding must not stop the server
            print(f"[nexus] sample seed skipped: {type(exc).__name__}: {exc}")
    try:
        yield
    finally:
        await asyncio.to_thread(preview.preview.close_all)


app = FastAPI(
    title="NEXUS OS",
    description="Autonomous AI engineering workspace: projects, agents, sandboxed execution and analysis.",
    version=settings.version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.middleware("http")
async def protect_workspace(request: Request, call_next):
    if request.url.path.startswith('/api/'):
        origin = request.headers.get('origin')
        if origin == 'null' or request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse(status_code=403, content={'detail': 'Cross-site workspace access denied'})
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and origin:
            if origin not in (*settings.cors_origins, str(request.base_url).rstrip('/')):
                return JSONResponse(status_code=403, content={'detail': 'Foreign workspace origin'})
    response = await call_next(request)
    if request.url.path.startswith('/api/'):
        response.headers.setdefault('Cache-Control', 'no-store')
    return response


@app.exception_handler(ValidationError)
async def validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc), "error": "validation_error"})


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc), "error": "not_found"})


@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc), "error": "conflict"})


for module in (system, projects, files, agents, debug, executions, snapshots, analytics, preview, preview_gateway, developer):
    app.include_router(module.router)


@app.websocket("/ws/projects/{project_id}")
async def project_stream(websocket: WebSocket, project_id: str) -> None:
    origin = websocket.headers.get('origin')
    expected = str(websocket.url).replace('wss://', 'https://', 1).replace('ws://', 'http://', 1).split('/ws/')[0]
    if origin and origin not in (*settings.cors_origins, expected):
        await websocket.close(code=4403)
        return
    try:
        repository.get_project(project_id)
    except NotFoundError:
        await websocket.close(code=4404)
        return
    await manager.connect(project_id, websocket)
    await websocket.send_json({"type": "hello", "project_id": project_id})
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=25)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "heartbeat"})
                continue
            if message.strip() in {"ping", '"ping"'}:
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 - a dropped socket is not a server error
        pass
    finally:
        await manager.disconnect(project_id, websocket)


if DIST_DIR.is_dir():
    assets = DIST_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith(("api/", "ws/", "preview-session/")):
            return JSONResponse(status_code=404, content={"detail": "Not found."})
        candidate = (DIST_DIR / full_path).resolve()
        if full_path and candidate.is_file() and DIST_DIR.resolve() in candidate.parents:
            return FileResponse(candidate)
        index = DIST_DIR / "index.html"
        if index.is_file():
            return FileResponse(index)
        return JSONResponse(status_code=404, content={"detail": "Client build missing."})


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {
        "name": "NEXUS OS",
        "version": settings.version,
        "api": "/api/health",
        "docs": "/docs",
        "client": "built" if DIST_DIR.is_dir() else "run the Vite dev server on :5173",
    }
