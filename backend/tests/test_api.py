"""End-to-end API tests for the NEXUS OS backend.

Runs against a throw-away SQLite database and the real sandbox/tester, so these
assertions cover the actual generated code rather than mocks.
"""
from __future__ import annotations

import io
import os
import tempfile
import time
import zipfile
from pathlib import Path

TEMP_DIR = tempfile.mkdtemp(prefix="nexus_test_")
os.environ["NEXUS_DB_PATH"] = str(Path(TEMP_DIR) / "test.db")
os.environ["NEXUS_SEED_SAMPLE"] = "1"
os.environ["NEXUS_LLM_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def sample(client):
    projects = client.get("/api/projects").json()["projects"]
    project = next(item for item in projects if item["is_sample"] == 1)
    return project


def test_health_reports_runtime(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["sandbox"]["tier"] in {"guarded", "docker"}
    assert body["llm"]["configured"] is False


def test_sample_project_is_seeded(client, sample):
    assert sample["name"] == "Aurora Notes"
    files = client.get(f"/api/projects/{sample['id']}/files").json()
    paths = {item["path"] for item in files["files"]}
    assert {"app/store.py", "app/api.py", "tests/test_store.py"} <= paths
    issues = client.get(f"/api/projects/{sample['id']}/issues").json()
    assert issues["count"] > 0
    assert any(issue["category"] == "security" for issue in issues["issues"])


def test_generated_project_is_runnable(client):
    response = client.post(
        "/api/projects",
        json={"prompt": "Build a habit tracker web app with streaks and a SQLite API"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    project = body["project"]
    assert project["name"]
    files = {item["path"] for item in body["files"]}
    assert {"core/store.py", "api/main.py", "web/index.html", "tests/test_store.py"} <= files
    assert body["blueprint"]["engine"] == "local-heuristic"

    executed = client.post(
        f"/api/projects/{project['id']}/execute", json={"path": "api/main.py"}
    )
    assert executed.status_code == 200
    assert executed.json()["execution"]["status"] == "ok"


def test_generated_projects_pass_their_own_tests(client):
    """A scaffold whose own tests fail is broken, so cover several domains end to end."""
    prompts = [
        "Build a reading list web app with SQLite persistence and a search API",
        "Create a CLI for expense logging with monthly summaries and tests",
        "A REST service for a bug tracker with severity, status and comments",
    ]
    for prompt in prompts:
        body = client.post("/api/projects", json={"prompt": prompt}).json()
        project_id = body["project"]["id"]
        target = next(item["path"] for item in body["files"] if item["path"].endswith("store.py"))
        generated = client.post(
            f"/api/projects/{project_id}/tests/generate", json={"path": target}
        )
        assert generated.status_code == 201, generated.text
        run = client.post(f"/api/projects/{project_id}/tests/run", json={}).json()["test_run"]
        assert run["total"] > 0, (prompt, run["output"][-1500:])
        assert run["failed"] == 0, (prompt, run["output"][-1500:])


def test_file_crud_and_guardrails(client, sample):
    created = client.post(
        f"/api/projects/{sample['id']}/files",
        json={"path": "docs/notes.md", "content": "# Notes\n"},
    )
    assert created.status_code == 201
    file_id = created.json()["file"]["id"]

    renamed = client.patch(
        f"/api/projects/{sample['id']}/files/{file_id}",
        json={"path": "docs/journal.md", "content": "# Journal\nhello\n"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["file"]["path"] == "docs/journal.md"

    traversal = client.post(
        f"/api/projects/{sample['id']}/files", json={"path": "../../escape.py", "content": ""}
    )
    assert traversal.status_code == 400

    duplicate = client.post(
        f"/api/projects/{sample['id']}/files",
        json={"path": "docs/journal.md", "content": ""},
    )
    assert duplicate.status_code == 409

    deleted = client.delete(f"/api/projects/{sample['id']}/files/{file_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/projects/{sample['id']}/files/{file_id}").status_code == 404


def test_search_and_replace(client, sample):
    found = client.get(f"/api/projects/{sample['id']}/search", params={"q": "NoteStore"})
    assert found.status_code == 200 and found.json()["total"] > 0

    replaced = client.post(
        f"/api/projects/{sample['id']}/search-replace",
        json={"query": "focused", "replacement": "deliberate", "paths": ["README.md"]},
    )
    assert replaced.status_code == 200
    assert replaced.json()["total"] >= 1
    assert replaced.json()["changed"][0]["path"] == "README.md"

    unscoped = client.post(
        f"/api/projects/{sample['id']}/search-replace",
        json={"query": "no-such-token-anywhere", "replacement": "x"},
    ).json()
    assert unscoped["total"] == 0


def test_agent_mission_produces_proposals(client, sample):
    started = client.post(
        f"/api/projects/{sample['id']}/agents/runs",
        json={"mission": "Audit the project and fix the failing note lookup"},
    )
    assert started.status_code == 202, started.text

    run = None
    for _ in range(80):
        runs = client.get(f"/api/projects/{sample['id']}/agents/runs").json()["runs"]
        if runs and runs[0]["status"] != "running":
            run = runs[0]
            break
        time.sleep(0.25)
    assert run is not None and run["status"] == "completed", run
    detail = client.get(f"/api/projects/{sample['id']}/agents/runs/{run['id']}").json()
    assert len(detail["messages"]) > 5
    assert any(message["agent"] == "security" for message in detail["messages"])

    proposals = client.get(f"/api/projects/{sample['id']}/proposals").json()["proposals"]
    assert proposals, "agents must emit at least one reviewable proposal"


def test_generate_and_run_tests(client, sample):
    generated = client.post(
        f"/api/projects/{sample['id']}/tests/generate", json={"path": "app/models.py"}
    )
    assert generated.status_code == 201, generated.text
    assert generated.json()["cases"][0]["name"] == "test_module_imports"

    run = client.post(f"/api/projects/{sample['id']}/tests/run", json={})
    assert run.status_code == 200, run.text
    result = run.json()["test_run"]
    assert result["total"] >= 4
    assert result["failed"] == 1, "the seeded KeyError regression must still be reported"
    assert result["passed"] >= 3
    assert any(case["status"] == "failed" for case in result["cases"])


def test_apply_proposal_repairs_failing_test(client, sample):
    proposals = client.get(
        f"/api/projects/{sample['id']}/proposals", params={"status": "proposed"}
    ).json()["proposals"]
    targeted = next(
        (
            item
            for item in proposals
            if item["file_path"] == "app/store.py" and "_notes.get(note_id)" in item["diff"]
        ),
        None,
    )
    assert targeted is not None, "seed must include a KeyError repair proposal"

    applied = client.post(f"/api/projects/{sample['id']}/proposals/{targeted['id']}/apply")
    assert applied.status_code == 200, applied.text
    rerun = client.post(f"/api/projects/{sample['id']}/tests/run", json={}).json()["test_run"]
    assert rerun["failed"] == 0 and rerun["passed"] >= 4


def test_snapshot_restore_and_export(client, sample):
    snapshot = client.post(
        f"/api/projects/{sample['id']}/snapshots",
        json={"label": "Before refactor", "message": "checkpoint"},
    )
    assert snapshot.status_code == 201
    snapshot_id = snapshot.json()["snapshot"]["id"]

    files = client.get(f"/api/projects/{sample['id']}/files").json()["files"]
    target = next(item for item in files if item["path"] == "README.md")
    client.patch(
        f"/api/projects/{sample['id']}/files/{target['id']}",
        json={"content": "destroyed\n"},
    )
    restored = client.post(f"/api/projects/{sample['id']}/snapshots/{snapshot_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["restored_files"] >= 6
    rebuilt_rows = client.get(f"/api/projects/{sample['id']}/files").json()["files"]
    rebuilt = next(item for item in rebuilt_rows if item["path"] == "README.md")
    restored_file = client.get(f"/api/projects/{sample['id']}/files/{rebuilt['id']}").json()["file"]
    assert restored_file["content"] != "destroyed\n"

    exported = client.get(f"/api/projects/{sample['id']}/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        names = archive.namelist()
        assert "README.md" in names and ".nexus/manifest.json" in names


def test_graph_and_analytics(client, sample):
    graph = client.get(f"/api/projects/{sample['id']}/graph").json()
    assert graph["dependency"]["nodes"] and graph["dependency"]["edges"]
    assert graph["database"]["nodes"] and graph["database"]["summary"]["tables"] >= 1

    analytics = client.get(f"/api/projects/{sample['id']}/analytics").json()
    assert analytics["metrics"]["file_count"] >= 6
    assert analytics["issues"]["open"] >= 0
    assert len(analytics["activity"]) == 14


def test_overview_payload_is_complete(client, sample):
    """Overview feeds the whole workspace shell, so every slice must be present."""
    overview = client.get(f"/api/projects/{sample['id']}/overview").json()
    for key in ("project", "files", "proposals", "runs", "executions", "messages", "agents", "sandbox", "llm", "metrics"):
        assert key in overview, key
    assert overview["files"][0]["path"]
    assert overview["sandbox"]["tier"] in {"docker", "guarded"}
    assert len(overview["agents"]) == 6

    analytics = client.get(f"/api/projects/{sample['id']}/analytics").json()
    latest = analytics["tests"]["latest"]
    if latest is not None:
        assert isinstance(latest["cases"], list)


def test_terminal_is_project_scoped(client, sample):
    listing = client.post(
        f"/api/projects/{sample['id']}/terminal", json={"command": "ls"}
    ).json()
    assert "app/store.py" in listing["output"]

    blocked = client.post(
        f"/api/projects/{sample['id']}/terminal", json={"command": "rm -rf /"}
    ).json()
    assert blocked["status"] == "error"
    assert "not available" in blocked["output"]


def test_unknown_project_returns_404(client):
    assert client.get("/api/projects/proj_missing/files").status_code == 404
    assert client.get("/api/projects/proj_missing/overview").status_code == 404


def test_developer_review_apply(client, monkeypatch):
    from app.routers import developer
    from app import repository
    created = client.post('/api/projects', json={'prompt':'Build a simple notes web app with tests'}).json()
    pid = created['project']['id']
    base = repository.files_map(pid)
    monkeypatch.setattr(developer.llm, 'chat_json', lambda *a, **kw: {'summary':'Add documentation','files':[{'path':'guide.md','content':'# Usage\n'}]})
    monkeypatch.setattr(developer.sandbox,'status',lambda:{'configured_mode':'docker','tier':'docker'})
    monkeypatch.setattr(developer.testing,'run_tests',lambda *a,**kw:{'status':'passed','passed':1,'total':1,'isolation':'container · test'})
    url=f'/api/projects/{pid}/developer/'
    proposed=client.post(url+'propose',json={'instruction':'Add a usage guide'}); assert proposed.status_code==200,proposed.text
    token={'token':proposed.json()['token']}
    assert repository.files_map(pid)==base
    assert client.post(url+'apply',json=token).status_code==409
    assert client.post(url+'validate',json=token).status_code==200
    applied=client.post(url+'apply',json=token); assert applied.status_code==200,applied.text
    assert repository.files_map(pid)==dict(base, **{'guide.md':'# Usage\n'})
    assert client.post(url+'apply',json=token).status_code==409
