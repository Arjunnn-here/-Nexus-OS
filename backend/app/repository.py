"""Shared persistence helpers used by routers and agent services."""
from __future__ import annotations

import json
from typing import Any, Iterable

from . import db
from .security import ConflictError, NotFoundError, detect_language, normalise_path, validate_file_count

RUNNING_STATUSES = ("pending", "running")


def get_project(project_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise NotFoundError("Project not found.")
    return dict(row)


def touch_project(project_id: str) -> None:
    with db.tx() as conn:
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (db.now(), project_id))


def list_projects() -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM projects ORDER BY is_sample DESC, updated_at DESC"
        ).fetchall()
        projects = []
        for row in rows:
            project = dict(row)
            files = conn.execute(
                "SELECT COUNT(*) AS count FROM files WHERE project_id = ?", (project["id"],)
            ).fetchone()
            tasks = conn.execute(
                "SELECT status, COUNT(*) AS count FROM tasks WHERE project_id = ? GROUP BY status",
                (project["id"],),
            ).fetchall()
            issues = conn.execute(
                "SELECT COUNT(*) AS count FROM issues WHERE project_id = ? AND status = 'open'",
                (project["id"],),
            ).fetchone()
            project["file_count"] = files["count"] if files else 0
            project["issue_count"] = issues["count"] if issues else 0
            project["task_summary"] = {row["status"]: row["count"] for row in tasks}
            projects.append(project)
    return projects


def file_rows(project_id: str) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, path, language, length(content) AS size, updated_at FROM files "
            "WHERE project_id = ? ORDER BY path",
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def files_map(project_id: str) -> dict[str, str]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT path, content FROM files WHERE project_id = ? ORDER BY path", (project_id,)
        ).fetchall()
    return {row["path"]: row["content"] for row in rows}


def get_file(project_id: str, file_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ? AND project_id = ?", (file_id, project_id)
        ).fetchone()
    if row is None:
        raise NotFoundError("File not found.")
    return dict(row)


def add_file(project_id: str, path: str, content: str) -> dict:
    clean = normalise_path(path)
    with db.tx() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM files WHERE project_id = ?", (project_id,)
        ).fetchone()["count"]
        existing = conn.execute(
            "SELECT id FROM files WHERE project_id = ? AND path = ?", (project_id, clean)
        ).fetchone()
        if existing is None:
            validate_file_count(count + 1)
        file_id = existing["id"] if existing else db.new_id("file_")
        timestamp = db.now()
        if existing:
            conn.execute(
                "UPDATE files SET content = ?, language = ?, updated_at = ? WHERE id = ?",
                (content, detect_language(clean), timestamp, file_id),
            )
        else:
            conn.execute(
                "INSERT INTO files (id, project_id, path, content, language, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (file_id, project_id, clean, content, detect_language(clean), timestamp),
            )
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (timestamp, project_id))
    return get_file(project_id, file_id)


def delete_file(project_id: str, file_id: str) -> None:
    with db.tx() as conn:
        cursor = conn.execute(
            "DELETE FROM files WHERE id = ? AND project_id = ?", (file_id, project_id)
        )
        if cursor.rowcount == 0:
            raise NotFoundError("File not found.")
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (db.now(), project_id))


def tasks(project_id: str, run_id: str | None = None) -> list[dict]:
    query = "SELECT * FROM tasks WHERE project_id = ?"
    params: list[Any] = [project_id]
    if run_id:
        query += " AND run_id = ?"
        params.append(run_id)
    query += " ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'pending' THEN 1 WHEN 'blocked' THEN 2 ELSE 3 END, created_at"
    with db.read() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def issues(project_id: str, status: str | None = None) -> list[dict]:
    query = "SELECT * FROM issues WHERE project_id = ?"
    params: list[Any] = [project_id]
    if status:
        query += " AND status = ?"
        params.append(status)
    query += (
        " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 "
        "WHEN 'low' THEN 3 ELSE 4 END, file_path, line"
    )
    with db.read() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def proposals(project_id: str, status: str | None = None) -> list[dict]:
    query = "SELECT * FROM proposals WHERE project_id = ?"
    params: list[Any] = [project_id]
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC"
    with db.read() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_proposal(proposal_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    if row is None:
        raise NotFoundError("Proposal not found.")
    return dict(row)


def snapshots(project_id: str) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, project_id, label, message, kind, files_count, lines_count, created_at "
            "FROM snapshots WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_snapshot(project_id: str, snapshot_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM snapshots WHERE id = ? AND project_id = ?", (snapshot_id, project_id)
        ).fetchone()
    if row is None:
        raise NotFoundError("Snapshot not found.")
    snapshot = dict(row)
    snapshot["payload"] = json.loads(snapshot.get("payload") or "{}")
    return snapshot


def runs(project_id: str) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT 30",
            (project_id,),
        ).fetchall()
    result = []
    for row in rows:
        run = dict(row)
        run["stats"] = json.loads(run.get("stats") or "{}")
        result.append(run)
    return result


def get_run(run_id: str) -> dict:
    with db.read() as conn:
        row = conn.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise NotFoundError("Agent run not found.")
    run = dict(row)
    run["stats"] = json.loads(run.get("stats") or "{}")
    return run


def messages(run_id: str) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_messages WHERE run_id = ? ORDER BY created_at, rowid", (run_id,)
        ).fetchall()
    result = []
    for row in rows:
        message = dict(row)
        message["payload"] = json.loads(message.get("payload") or "{}")
        result.append(message)
    return result


def recent_messages(project_id: str, limit: int = 40) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_messages WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    result = []
    for row in rows:
        message = dict(row)
        message["payload"] = json.loads(message.get("payload") or "{}")
        result.append(message)
    return list(reversed(result))


def events(project_id: str, limit: int = 30) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def executions(project_id: str, limit: int = 40) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM executions WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def latest_test_run(project_id: str) -> dict | None:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM test_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["cases"] = json.loads(result.get("cases") or "[]")
    return result


def test_runs(project_id: str, limit: int = 20) -> list[dict]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, status, total, passed, failed, duration_ms, created_at FROM test_runs "
            "WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def project_progress(project_id: str) -> int:
    rows = tasks(project_id)
    if not rows:
        return 0
    done = sum(1 for row in rows if row["status"] == "done")
    return round(done / len(rows) * 100)


def refresh_project(project_id: str) -> dict:
    from .services.analyzer import compute_health

    open_issues = issues(project_id, status="open")
    health = compute_health(open_issues)
    progress = project_progress(project_id)
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET health = ?, progress = ?, updated_at = ? WHERE id = ?",
            (health, progress, db.now(), project_id),
        )
    return get_project(project_id)


def replace_files(project_id: str, files: dict[str, str]) -> None:
    with db.tx() as conn:
        conn.execute("DELETE FROM files WHERE project_id = ?", (project_id,))
        timestamp = db.now()
        for path, content in files.items():
            clean = normalise_path(path)
            conn.execute(
                "INSERT INTO files (id, project_id, path, content, language, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (db.new_id("file_"), project_id, clean, content, detect_language(clean), timestamp),
            )
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (timestamp, project_id))


def set_tasks(project_id: str, entries: Iterable[dict], run_id: str | None = None) -> list[dict]:
    created: list[dict] = []
    with db.tx() as conn:
        for entry in entries:
            task_id = db.new_id("task_")
            timestamp = db.now()
            conn.execute(
                "INSERT INTO tasks (id, project_id, run_id, title, description, agent, status, priority, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    project_id,
                    run_id,
                    str(entry.get("title", "Untitled task"))[:180],
                    str(entry.get("description", ""))[:600],
                    entry.get("agent", "architect"),
                    entry.get("status", "pending"),
                    int(entry.get("priority", 2)),
                    timestamp,
                    timestamp,
                ),
            )
            created.append(
                {
                    "id": task_id,
                    "project_id": project_id,
                    "run_id": run_id,
                    "title": str(entry.get("title", "Untitled task"))[:180],
                    "description": str(entry.get("description", ""))[:600],
                    "agent": entry.get("agent", "architect"),
                    "status": entry.get("status", "pending"),
                    "priority": int(entry.get("priority", 2)),
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
            )
    return created


def mark_task(project_id: str, agent: str, status: str = "done") -> None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE project_id = ? AND agent = ? AND status != 'done'",
            (status, db.now(), project_id, agent),
        )


def store_issue(conn, project_id: str, issue) -> str:
    issue_id = db.new_id("iss_")
    conn.execute(
        "INSERT INTO issues (id, project_id, file_path, line, column, severity, category, rule, title, message, "
        "root_cause, suggestion, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
        (
            issue_id,
            project_id,
            issue.file_path,
            issue.line,
            issue.column,
            issue.severity,
            issue.category,
            issue.rule,
            issue.title,
            issue.message,
            issue.root_cause,
            issue.suggestion,
            db.now(),
        ),
    )
    return issue_id


def ensure_project(project_id: str) -> dict:
    return get_project(project_id)


def require_file(project_id: str, path: str) -> dict:
    with db.read() as conn:
        row = conn.execute(
            "SELECT * FROM files WHERE project_id = ? AND path = ?", (project_id, path)
        ).fetchone()
    if row is None:
        raise NotFoundError(f"File '{path}' does not exist in this project.")
    return dict(row)


def proposal_conflict(project_id: str, file_path: str, base_content: str) -> None:
    current = files_map(project_id)
    if current.get(file_path, "") != base_content:
        raise ConflictError(
            "The file changed after this proposal was generated. Re-run the review to produce a fresh diff."
        )
