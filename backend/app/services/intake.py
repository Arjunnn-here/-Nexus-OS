"""Project intake.

Turns a mission prompt into a persisted project (files, tasks, first snapshot)
and keeps the analysis tables in sync. All findings come from the deterministic
analyzer; an LLM may only influence the blueprint when explicitly configured.
"""
from __future__ import annotations

import re
from typing import Any

from .. import db, repository
from ..security import ValidationError, detect_language
from . import blueprints, llm, snapshots
from .analyzer import analyze_project, compute_health, project_metrics

MAX_PROPOSALS_PER_SCAN = 12


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60] or "nexus-project"


def persist_analysis(project_id: str, files: dict[str, str] | None = None) -> dict[str, Any]:
    """Recompute findings for a project and replace the open working set."""
    files = files if files is not None else repository.files_map(project_id)
    issues = analyze_project(files)
    proposals_created: list[dict] = []

    with db.tx() as conn:
        conn.execute("DELETE FROM issues WHERE project_id = ?", (project_id,))
        conn.execute(
            "UPDATE proposals SET status = 'stale' WHERE project_id = ? AND status = 'proposed'",
            (project_id,),
        )
        count = 0
        for issue in issues:
            issue_id = db.new_id("iss_")
            conn.execute(
                "INSERT INTO issues (id, project_id, file_path, line, column, severity, category, rule, title, "
                "message, root_cause, suggestion, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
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
            if not issue.fix or count >= MAX_PROPOSALS_PER_SCAN:
                continue
            agent = "security" if issue.category == "security" else "debugging"
            proposal_id = db.new_id("prop_")
            conn.execute(
                "INSERT INTO proposals (id, project_id, run_id, issue_id, file_path, agent, kind, base_content, "
                "proposed_content, diff, rationale, confidence, status, created_at) "
                "VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
                (
                    proposal_id,
                    project_id,
                    issue_id,
                    issue.fix["file_path"],
                    agent,
                    issue.fix["kind"],
                    files.get(issue.fix["file_path"], ""),
                    issue.fix["content"],
                    issue.fix["diff"],
                    issue.fix["rationale"],
                    issue.confidence,
                    db.now(),
                ),
            )
            count += 1
            proposals_created.append({"id": proposal_id, "file_path": issue.fix["file_path"], "agent": agent})

    project = repository.refresh_project(project_id)
    return {
        "issues": repository.issues(project_id, status="open"),
        "proposals_created": proposals_created,
        "metrics": project_metrics(files),
        "health": project["health"],
        "project": project,
    }


def create_project(prompt: str, name: str | None = None) -> dict[str, Any]:
    prompt = (prompt or "").strip()
    if len(prompt) < blueprints.MIN_PROMPT:
        raise ValidationError(f"Describe the project in at least {blueprints.MIN_PROMPT} characters.")
    blueprint = blueprints.plan_project(prompt, name)
    files = {path: content for path, content in blueprint.files.items() if content is not None}
    if not files:
        raise ValidationError("The planner produced no files. Try a more specific prompt.")

    project_id = db.new_id("proj_")
    timestamp = db.now()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO projects (id, name, slug, description, prompt, blueprint, status, health, progress, "
            "engine, is_sample, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', 100, 0, ?, 0, ?, ?)",
            (
                project_id,
                blueprint.name[:80],
                _slugify(blueprint.name),
                blueprint.description[:600],
                prompt,
                blueprint.kind,
                blueprint.engine,
                timestamp,
                timestamp,
            ),
        )
        for path, content in files.items():
            conn.execute(
                "INSERT INTO files (id, project_id, path, content, language, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (db.new_id("file_"), project_id, path, content, detect_language(path), timestamp),
            )

    repository.set_tasks(project_id, blueprint.tasks)
    snapshots.create_snapshot(project_id, "Genesis", kind="auto", message="Initial generated blueprint")
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"),
                project_id,
                "project.created",
                "Project generated",
                f"{blueprint.name} · {len(files)} files planned by {blueprint.engine}.",
                db.now(),
            ),
        )
    analysis = persist_analysis(project_id, files)
    project = repository.get_project(project_id)
    return {
        "project": project,
        "blueprint": blueprint.as_dict(),
        "files": repository.file_rows(project_id),
        "issues": analysis["issues"],
        "degraded": blueprint.degraded,
        "error": blueprint.error,
        "notes": blueprint.notes,
        "llm": llm.status(),
    }
