"""Architecture graphs, analytics and the activity feed."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter

from .. import repository
from ..services import graphs
from ..services.analyzer import compute_health, project_metrics

router = APIRouter(prefix="/api/projects", tags=["analytics"])

SEVERITIES = ("critical", "high", "medium", "low", "info")


@router.get("/{project_id}/graph")
def graph(project_id: str) -> dict:
    project = repository.get_project(project_id)
    build = graphs.build_graphs(repository.files_map(project_id))
    return {"project": project, **build}


@router.get("/{project_id}/events")
def events(project_id: str, limit: int = 50) -> dict:
    repository.get_project(project_id)
    return {"events": repository.events(project_id, limit=max(1, min(200, limit)))}


@router.get("/{project_id}/analytics")
def analytics(project_id: str) -> dict:
    project = repository.get_project(project_id)
    files = repository.files_map(project_id)
    metrics = project_metrics(files)
    issues = repository.issues(project_id)
    open_issues = [issue for issue in issues if issue["status"] == "open"]

    severity = Counter(issue["severity"] for issue in open_issues)
    categories = Counter(issue["category"] for issue in open_issues)
    hotspots = Counter(issue["file_path"] for issue in open_issues).most_common(8)

    runs = repository.runs(project_id)
    executions = repository.executions(project_id, limit=200)
    tests = repository.test_runs(project_id, limit=20)
    tasks = repository.tasks(project_id)
    snapshots = repository.snapshots(project_id)

    execution_status = Counter(execution["status"] for execution in executions)
    task_status = Counter(task["status"] for task in tasks)

    latest_test = repository.latest_test_run(project_id)
    pass_rate = None
    if latest_test and latest_test["total"]:
        pass_rate = round(latest_test["passed"] / latest_test["total"] * 100)

    start = (datetime.now(timezone.utc) - timedelta(days=13)).date()
    buckets: dict[str, int] = {}
    for offset in range(14):
        day = start + timedelta(days=offset)
        buckets[day.isoformat()] = 0
    for event in repository.events(project_id, limit=400):
        day = str(event["created_at"])[:10]
        if day in buckets:
            buckets[day] += 1

    return {
        "project": project,
        "metrics": metrics,
        "health": compute_health(open_issues),
        "issues": {
            "total": len(issues),
            "open": len(open_issues),
            "fixed": sum(1 for issue in issues if issue["status"] == "fixed"),
            "by_severity": {key: severity.get(key, 0) for key in SEVERITIES},
            "by_category": dict(categories.most_common()),
            "hotspots": [{"path": path, "count": count} for path, count in hotspots],
        },
        "tasks": {
            "total": len(tasks),
            "by_status": {key: task_status.get(key, 0) for key in ("done", "running", "pending", "blocked")},
            "completion": project["progress"],
        },
        "agents": {
            "runs": len(runs),
            "completed": sum(1 for run in runs if run["status"] == "completed"),
            "failed": sum(1 for run in runs if run["status"] == "failed"),
            "degraded": sum(1 for run in runs if run["degraded"]),
            "proposals": len(repository.proposals(project_id)),
            "applied": len(repository.proposals(project_id, status="applied")),
        },
        "execution": {
            "total": len(executions),
            "by_status": {key: execution_status.get(key, 0) for key in ("ok", "error", "timeout", "blocked")},
            "avg_duration_ms": round(
                sum(item["duration_ms"] for item in executions) / len(executions)
            ) if executions else 0,
        },
        "tests": {
            "runs": len(tests),
            "latest": latest_test,
            "pass_rate": pass_rate,
            "history": [
                {
                    "id": run["id"],
                    "status": run["status"],
                    "total": run["total"],
                    "passed": run["passed"],
                    "failed": run["failed"],
                    "created_at": run["created_at"],
                }
                for run in reversed(tests)
            ],
        },
        "snapshots": len(snapshots),
        "activity": [{"date": day, "count": count} for day, count in buckets.items()],
    }
