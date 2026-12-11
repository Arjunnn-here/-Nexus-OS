"""File tree, editor CRUD, search and raw asset serving."""
from __future__ import annotations

import mimetypes
import posixpath

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field

from .. import db, repository
from ..security import (
    ConflictError,
    NotFoundError,
    ValidationError,
    detect_language,
    normalise_path,
    validate_content,
)

router = APIRouter(prefix="/api/projects", tags=["files"])

MAX_SEARCH_RESULTS = 200


class FileCreate(BaseModel):
    path: str = Field(min_length=1, max_length=180)
    content: str = Field(default="", max_length=400_000)


class FileUpdate(BaseModel):
    path: str | None = Field(default=None, max_length=180)
    content: str | None = Field(default=None, max_length=400_000)


class ReplaceRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    replacement: str = Field(default="", max_length=4000)
    case_sensitive: bool = False
    paths: list[str] | None = None


@router.get("/{project_id}/files")
def list_files(project_id: str) -> dict:
    project = repository.get_project(project_id)
    files = repository.file_rows(project_id)
    return {"files": files, "count": len(files), "project": project}


@router.get("/{project_id}/files/{file_id}")
def read_file(project_id: str, file_id: str) -> dict:
    repository.get_project(project_id)
    return {"file": repository.get_file(project_id, file_id)}


@router.post("/{project_id}/files", status_code=201)
def create_file(project_id: str, payload: FileCreate) -> dict:
    repository.get_project(project_id)
    path = normalise_path(payload.path)
    content = validate_content(payload.content)
    existing = repository.files_map(project_id)
    if path in existing:
        raise ConflictError(f"'{path}' already exists. Open it to edit instead.")
    file = repository.add_file(project_id, path, content)
    repository.refresh_project(project_id)
    return {"file": file, "project": repository.get_project(project_id)}


@router.patch("/{project_id}/files/{file_id}")
def update_file(project_id: str, file_id: str, payload: FileUpdate) -> dict:
    repository.get_project(project_id)
    current = repository.get_file(project_id, file_id)
    target_path = current["path"]
    content = current["content"]

    if payload.path is not None:
        target_path = normalise_path(payload.path)
        if target_path != current["path"]:
            with db.read() as conn:
                clash = conn.execute(
                    "SELECT id FROM files WHERE project_id = ? AND path = ?", (project_id, target_path)
                ).fetchone()
            if clash is not None and clash["id"] != file_id:
                raise ConflictError(f"'{target_path}' already exists.")
    if payload.content is not None:
        content = validate_content(payload.content)

    with db.tx() as conn:
        conn.execute(
            "UPDATE files SET path = ?, content = ?, language = ?, updated_at = ? WHERE id = ? AND project_id = ?",
            (target_path, content, detect_language(target_path), db.now(), file_id, project_id),
        )
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (db.now(), project_id))
    repository.refresh_project(project_id)
    return {"file": repository.get_file(project_id, file_id), "project": repository.get_project(project_id)}


@router.delete("/{project_id}/files/{file_id}")
def delete_file(project_id: str, file_id: str) -> dict:
    repository.get_project(project_id)
    repository.delete_file(project_id, file_id)
    project = repository.refresh_project(project_id)
    return {"deleted": file_id, "project": project}


@router.get("/{project_id}/search")
def search(project_id: str, q: str = Query(min_length=1, max_length=120)) -> dict:
    repository.get_project(project_id)
    needle = q.lower()
    results: list[dict] = []
    total = 0
    for file in repository.file_rows(project_id):
        content = repository.get_file(project_id, file["id"])["content"]
        for number, line in enumerate(content.splitlines(), start=1):
            if needle in line.lower():
                total += 1
                if len(results) < MAX_SEARCH_RESULTS:
                    results.append(
                        {
                            "file_id": file["id"],
                            "path": file["path"],
                            "line": number,
                            "text": line.strip()[:240],
                        }
                    )
    return {"query": q, "results": results, "total": total, "truncated": total > len(results)}


@router.post("/{project_id}/search-replace")
def search_replace(project_id: str, payload: ReplaceRequest) -> dict:
    repository.get_project(project_id)
    files = repository.files_map(project_id)
    allowed = set(payload.paths) if payload.paths else None
    changed: list[dict] = []
    skipped: list[dict] = []
    for path, content in files.items():
        if allowed is not None and path not in allowed:
            continue
        if payload.case_sensitive:
            occurrences = content.count(payload.query)
            updated = content.replace(payload.query, payload.replacement)
        else:
            occurrences = content.lower().count(payload.query.lower())
            updated = _replace_insensitive(content, payload.query, payload.replacement)
        if occurrences == 0:
            continue
        try:
            validate_content(updated)
        except ValidationError as exc:
            skipped.append({"path": path, "reason": str(exc)})
            continue
        repository.add_file(project_id, path, updated)
        changed.append({"path": path, "replacements": occurrences})
    if changed:
        repository.refresh_project(project_id)
    return {"changed": changed, "skipped": skipped, "total": sum(item["replacements"] for item in changed)}


def _replace_insensitive(content: str, query: str, replacement: str) -> str:
    lowered = content.lower()
    needle = query.lower()
    out: list[str] = []
    cursor = 0
    while True:
        index = lowered.find(needle, cursor)
        if index < 0:
            out.append(content[cursor:])
            break
        out.append(content[cursor:index])
        out.append(replacement)
        cursor = index + len(query)
    return "".join(out)


@router.get("/{project_id}/raw/{path:path}")
def raw_file(project_id: str, path: str) -> Response:
    repository.get_project(project_id)
    files = repository.files_map(project_id)
    clean = path.replace("\\", "/")
    if clean not in files:
        # Allow extension-less directory requests to fall back to index.html.
        candidate = posixpath.join(clean, "index.html") if clean else "index.html"
        if candidate not in files:
            raise NotFoundError("File not found.")
        clean = candidate
    content = files[clean]
    media, _ = mimetypes.guess_type(clean)
    if media is None:
        media = {
            "javascript": "text/javascript",
            "css": "text/css",
            "html": "text/html",
            "markdown": "text/markdown",
            "plaintext": "text/plain",
        }.get(detect_language(clean), "text/plain")
    if media.startswith("text/") or media in {"application/javascript", "application/json"}:
        media = f"{media}; charset=utf-8"
    return Response(
        content=content,
        media_type=media,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox allow-scripts allow-forms allow-modals allow-popups",
        },
    )


@router.get("/{project_id}/preview/meta")
def preview_meta(project_id: str) -> dict:
    repository.get_project(project_id)
    files = repository.files_map(project_id)
    entry = next(
        (path for path in ("web/index.html", "index.html", "public/index.html", "static/index.html") if path in files),
        None,
    )
    if entry is None:
        entry = next((path for path in sorted(files) if path.endswith(".html")), None)
    scripts = sorted(path for path in files if path.endswith((".js", ".mjs")))
    styles = sorted(path for path in files if path.endswith(".css"))
    return {
        "available": entry is not None,
        "entry": entry,
        "url": f"/api/projects/{project_id}/raw/{entry}" if entry else None,
        "assets": {"scripts": scripts, "styles": styles},
        "note": (
            "Served from the project snapshot over HTTP with a sandboxed CSP. "
            "Server-side routes are not executed by the preview."
        ),
    }
