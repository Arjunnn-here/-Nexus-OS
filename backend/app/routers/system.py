"""Health and runtime capability reporting."""
from __future__ import annotations

import platform
import sys

from fastapi import APIRouter

from .. import db, repository, ws
from ..config import settings
from ..services import llm
from ..services.sandbox import sandbox

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health() -> dict:
    db.ensure_db()
    with db.read() as conn:
        projects = conn.execute("SELECT COUNT(*) AS count FROM projects").fetchone()["count"]
        files = conn.execute("SELECT COUNT(*) AS count FROM files").fetchone()["count"]
    return {
        "status": "ok",
        "version": settings.version,
        "engine": settings.llm_engine,
        "llm": llm.status(),
        "sandbox": sandbox.status(),
        "counts": {"projects": projects, "files": files},
        "sockets": ws.manager.counts(),
    }


@router.get("/system")
def system() -> dict:
    db.ensure_db()
    projects = repository.list_projects()
    return {
        "version": settings.version,
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "database": settings.db_path.name,
        },
        "llm": llm.status(),
        "sandbox": sandbox.status(),
        "seed_sample": settings.seed_sample,
        "counts": {"projects": len(projects)},
    }
