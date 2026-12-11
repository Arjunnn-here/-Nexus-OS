"""Seeded sample project.

Aurora Notes is a complete, intentionally imperfect project: it runs, it has a
real failing test, and it contains static-analysis findings the debugger can fix.
It is marked ``is_sample`` so the UI can label it as demonstration content.
"""
from __future__ import annotations

import json

from .. import db
from ..repository import set_tasks
from .analyzer import analyze_project, compute_health
from . import snapshots
from .blueprints import WEB_CSS, WEB_HTML, WEB_JS

SAMPLE_PROMPT = (
    "Aurora Notes — a focused note workspace with search, tagging and archival, "
    "backed by a Python service and a dependency-light browser client."
)

README = """# Aurora Notes

A focused note workspace: capture field notes, search the corpus, tag entries and
archive what is done.

This project ships inside NEXUS OS as the reference sample. It is intentionally
imperfect — the seeded defects are what the debugger and security agents review.

## Layout

```
app/models.py     Note dataclass
app/store.py      JSON-backed store (executable demo at the bottom)
app/api.py        FastAPI surface on /api/notes
tests/            pytest suite (one test currently fails)
db/schema.sql     relational schema used by the hosted deployment
web/              dependency-light browser client
```

## Run the API

```bash
pip install fastapi uvicorn
uvicorn app.api:app --reload --port 8000
```

## Run the store demo

```bash
python app/store.py
```

## Test

```bash
python -m pytest tests -v
```

`test_missing_note_returns_none` fails on purpose: `NoteStore.get` raises
`KeyError` for an unknown id instead of returning `None`.
"""

MODELS = '''"""Domain model for Aurora Notes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Note:
    id: int
    title: str
    body: str = ""
    status: str = "active"
    tag: str = "general"
    created_at: str = ""
    tags: list[str] = field(default_factory=list)
'''

STORE = '''"""JSON-backed note store used by the Aurora Notes API."""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from typing import Iterable

from app.models import Note, utcnow

DB_PATH = os.environ.get("AURORA_DB", "data/aurora-notes.json")


class NoteStore:
    def __init__(self, path: str = DB_PATH) -> None:
        self.path = path
        self._notes: dict[int, Note] = {}
        self._next_id = 1
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            for item in payload:
                note = Note(**item)
                self._notes[note.id] = note
                self._next_id = max(self._next_id, note.id + 1)
        except FileNotFoundError:
            self._notes = {}
        except:
            self._notes = {}

    def save(self) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump([asdict(note) for note in self._notes.values()], handle, indent=2)

    def create(self, title: str, body: str = "", status: str = "active", tag: str = "general") -> Note:
        if not title or not title.strip():
            raise ValueError("title is required")
        note = Note(
            id=self._next_id,
            title=title.strip(),
            body=body,
            status=status,
            tag=tag,
            created_at=utcnow(),
        )
        self._notes[note.id] = note
        self._next_id += 1
        self.save()
        return note

    def get(self, note_id: int) -> Note | None:
        return self._notes[note_id]

    def list_all(self) -> list[Note]:
        return sorted(self._notes.values(), key=lambda note: note.id, reverse=True)

    def search(self, query: str) -> list[Note]:
        needle = query.strip().lower()
        if not needle:
            return self.list_all()
        return [
            note
            for note in self.list_all()
            if needle in note.title.lower() or needle in note.body.lower()
        ]

    def update(self, note_id: int, **changes: object) -> Note:
        note = self.get(note_id)
        if note is None:
            raise KeyError(note_id)
        for key in ("title", "body", "status", "tag"):
            if key in changes and changes[key] is not None:
                setattr(note, key, str(changes[key]))
        self.save()
        return note

    def archive(self, note_id: int) -> Note:
        note = self.get(note_id)
        if note is None:
            raise KeyError(note_id)
        if note.created_at == None:
            raise ValueError("note has no timestamp")
        note.status = "archived"
        self.save()
        return note

    def remove(self, note_id: int) -> bool:
        if note_id in self._notes:
            del self._notes[note_id]
            self.save()
            return True
        return False


if __name__ == "__main__":
    demo_path = "data/demo-notes.json"
    store = NoteStore(demo_path)
    store.create("Kickoff notes", "Wire the API to the new store.", tag="engineering")
    second = store.create("Design review", "Compare the two list layouts.", tag="design")
    print(f"Created {len(store.list_all())} notes in {demo_path}")
    for note in store.list_all():
        print(f"#{note.id}  {note.title}  [{note.tag}]")
    print(f"Search 'design' -> {len(store.search('design'))} match(es)")
    store.update(second.id, status="review")
    current = store.get(second.id)
    print(f"#{second.id} is now {current.status if current else 'missing'}")
'''

API = '''"""FastAPI surface for Aurora Notes."""

from __future__ import annotations

import os
from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.store import NoteStore

API_TOKEN = "aurora-dev-token-2024"

app = FastAPI(title="Aurora Notes", version="1.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
store = NoteStore()


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=8000)
    status: str = Field(default="active", max_length=40)
    tag: str = Field(default="general", max_length=40)


class NoteUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    status: str | None = None
    tag: str | None = None


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "notes": len(store.list_all())}


@app.get("/api/notes")
def list_notes(search: str | None = None) -> list[dict]:
    notes = store.search(search) if search else store.list_all()
    return [asdict(note) for note in notes]


@app.get("/api/notes/{note_id}")
def read_note(note_id: int) -> dict:
    note = store.get(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="note not found")
    return asdict(note)


@app.post("/api/notes", status_code=201)
def create_note(payload: NoteCreate) -> dict:
    note = store.create(payload.title, payload.body, payload.status, payload.tag)
    return asdict(note)


@app.patch("/api/notes/{note_id}")
def patch_note(note_id: int, payload: NoteUpdate) -> dict:
    try:
        note = store.update(note_id, **payload.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="note not found") from exc
    return asdict(note)


@app.delete("/api/notes/{note_id}", status_code=204)
def delete_note(note_id: int) -> None:
    if not store.remove(note_id):
        raise HTTPException(status_code=404, detail="note not found")
'''

TESTS = '''"""Behavioural tests for the Aurora note store."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store import NoteStore


@pytest.fixture()
def store(tmp_path: Path) -> NoteStore:
    return NoteStore(tmp_path / "notes.json")


def test_create_assigns_incrementing_ids(store: NoteStore) -> None:
    first = store.create("First note", "body")
    second = store.create("Second note", "body")
    assert (first.id, second.id) == (1, 2)


def test_search_matches_title_and_body(store: NoteStore) -> None:
    store.create("Deploy checklist", "rotate the staging token")
    store.create("Design review", "layout pass")
    assert len(store.search("design")) == 1
    assert len(store.search("token")) == 1


def test_archive_changes_status(store: NoteStore) -> None:
    note = store.create("Old note")
    archived = store.archive(note.id)
    assert archived.status == "archived"


def test_missing_note_returns_none(store: NoteStore) -> None:
    assert store.get(999) is None
'''

SCHEMA = """-- Aurora Notes relational schema
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL UNIQUE
);

CREATE TABLE note_tags (
    note_id INTEGER NOT NULL REFERENCES notes(id),
    tag_id INTEGER NOT NULL REFERENCES tags(id),
    PRIMARY KEY (note_id, tag_id)
);

CREATE INDEX idx_notes_status ON notes (status);
"""

SAMPLE_FIELDS = [
    {"name": "title", "label": "Title", "type": "text", "required": True, "default": ""},
    {"name": "body", "label": "Body", "type": "text", "required": False, "default": ""},
    {"name": "status", "label": "Status", "type": "text", "required": False, "default": "active"},
    {"name": "tag", "label": "Tag", "type": "text", "required": False, "default": "general"},
]


def _web_files() -> dict[str, str]:
    replacements = {
        "@@NAME@@": "Aurora Notes",
        "@@DESCRIPTION@@": "Capture, search and archive field notes.",
        "@@PLURAL@@": "notes",
        "@@PLURAL_LABEL@@": "Notes",
        "@@SINGULAR@@": "note",
        "@@SLUG@@": "aurora-notes",
        "@@FIELDS_JSON@@": json.dumps(SAMPLE_FIELDS, indent=2),
    }
    html = WEB_HTML
    js = WEB_JS
    for token, value in replacements.items():
        html = html.replace(token, value)
        js = js.replace(token, value)
    return {
        "web/index.html": html,
        "web/styles.css": WEB_CSS.replace("@@NAME@@", "Aurora Notes"),
        "web/app.js": js,
    }


def sample_files() -> dict[str, str]:
    files = {
        "README.md": README,
        "app/__init__.py": '"""Aurora Notes application package."""\n',
        "app/models.py": MODELS,
        "app/store.py": STORE,
        "app/api.py": API,
        "tests/test_store.py": TESTS,
        "db/schema.sql": SCHEMA,
    }
    files.update(_web_files())
    return files


def ensure_sample_project() -> None:
    from . import snapshots

    with db.read() as conn:
        exists = conn.execute("SELECT id FROM projects WHERE is_sample = 1 LIMIT 1").fetchone()
    if exists:
        return

    files = sample_files()
    project_id = db.new_id("proj_")
    timestamp = db.now()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO projects (id, name, slug, description, prompt, blueprint, status, health, progress, engine, is_sample, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'active', 100, 0, 'local-heuristic', 1, ?, ?)",
            (
                project_id,
                "Aurora Notes",
                "aurora-notes",
                "Reference workspace with a Python service, a browser client and seeded findings.",
                SAMPLE_PROMPT,
                "service",
                timestamp,
                timestamp,
            ),
        )
        for path, content in files.items():
            conn.execute(
                "INSERT INTO files (id, project_id, path, content, language, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    db.new_id("file_"), project_id, path, content,
                    "python" if path.endswith(".py") else
                    "javascript" if path.endswith(".js") else
                    "css" if path.endswith(".css") else
                    "html" if path.endswith(".html") else
                    "sql" if path.endswith(".sql") else
                    "markdown" if path.endswith(".md") else "plaintext",
                    timestamp,
                ),
            )

    set_tasks(
        project_id,
        [
            {"title": "Model the note domain", "description": "Dataclass plus serialisation contract.", "agent": "architect", "status": "done"},
            {"title": "Implement the JSON note store", "description": "Create, search, update, archive and delete.", "agent": "backend", "status": "done"},
            {"title": "Expose /api/notes with FastAPI", "description": "CRUD surface with validation and 404 handling.", "agent": "backend", "status": "done"},
            {"title": "Ship the browser note workspace", "description": "Search, filtering, edit and delete in the client.", "agent": "frontend", "status": "done"},
            {"title": "Repair the failing store test", "description": "`NoteStore.get` raises KeyError for unknown ids.", "agent": "debugging", "status": "pending"},
            {"title": "Run the suite and report pass rate", "description": "Execute pytest in the sandbox.", "agent": "testing", "status": "pending"},
            {"title": "Resolve the seeded security findings", "description": "Hardcoded token and unsafe exception handling.", "agent": "security", "status": "pending"},
        ],
        run_id=None,
    )

    issues = analyze_project(files)
    proposals_created = 0
    with db.tx() as conn:
        for issue in issues:
            issue_id = db.new_id("iss_")
            conn.execute(
                "INSERT INTO issues (id, project_id, file_path, line, column, severity, category, rule, title, message, "
                "root_cause, suggestion, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
                (
                    issue_id, project_id, issue.file_path, issue.line, issue.column, issue.severity,
                    issue.category, issue.rule, issue.title, issue.message, issue.root_cause,
                    issue.suggestion, db.now(),
                ),
            )
            if issue.fix and proposals_created < 6:
                agent = "security" if issue.category == "security" else "debugging"
                conn.execute(
                    "INSERT INTO proposals (id, project_id, run_id, issue_id, file_path, agent, kind, base_content, "
                    "proposed_content, diff, rationale, confidence, status, created_at) "
                    "VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
                    (
                        db.new_id("prop_"), project_id, issue_id, issue.fix["file_path"], agent,
                        issue.fix["kind"], files.get(issue.fix["file_path"], ""), issue.fix["content"],
                        issue.fix["diff"], issue.fix["rationale"], issue.confidence, db.now(),
                    ),
                )
                proposals_created += 1

    health = compute_health(issues)
    with db.tx() as conn:
        conn.execute(
            "UPDATE projects SET health = ?, progress = 57 WHERE id = ?", (health, project_id)
        )
    snapshots.create_snapshot(project_id, "Genesis", kind="auto", message="Imported reference workspace")
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO events (id, project_id, type, title, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                db.new_id("evt_"), project_id, "project.created", "Reference project imported",
                f"Aurora Notes seeded with {len(files)} files and {len(issues)} findings.", db.now(),
            ),
        )
