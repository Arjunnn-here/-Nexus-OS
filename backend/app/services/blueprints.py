"""Deterministic project planner and code generator.

The local engine is deliberately real: it produces runnable Python, a complete
SQLite layer, pytest coverage and a working browser client. In LLM mode the model
may draft a different file set, which is validated with the same path and size
rules before it is accepted.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from ..security import ValidationError, detect_language, normalise_path, validate_content
from . import llm

MAX_GENERATED_FILES = 60
MIN_PROMPT = 8
MAX_PROMPT = 2000

DOMAINS: dict[str, dict[str, Any]] = {
    "tasks": {
        "singular": "task",
        "plural": "tasks",
        "label": "Task",
        "plural_label": "Tasks",
        "keywords": ["task", "todo", "to-do", "kanban", "checklist", "sprint", "project management"],
        "fields": [
            {"name": "title", "type": "text", "label": "Title", "required": True},
            {"name": "detail", "type": "text", "label": "Notes", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "todo"},
            {"name": "priority", "type": "int", "label": "Priority", "default": 2},
        ],
    },
    "notes": {
        "singular": "note",
        "plural": "notes",
        "label": "Note",
        "plural_label": "Notes",
        "keywords": ["note", "journal", "memo", "wiki", "knowledge", "notebook", "document"],
        "fields": [
            {"name": "title", "type": "text", "label": "Title", "required": True},
            {"name": "detail", "type": "text", "label": "Body", "default": ""},
            {"name": "status", "type": "text", "label": "Stage", "default": "draft"},
            {"name": "tag", "type": "text", "label": "Tag", "default": "general"},
        ],
    },
    "expenses": {
        "singular": "expense",
        "plural": "expenses",
        "label": "Expense",
        "plural_label": "Expenses",
        "keywords": ["expense", "budget", "finance", "invoice", "spending", "cost", "accounting"],
        "fields": [
            {"name": "title", "type": "text", "label": "Description", "required": True},
            {"name": "detail", "type": "text", "label": "Category notes", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "logged"},
            {"name": "amount", "type": "float", "label": "Amount", "default": 0.0},
        ],
    },
    "recipes": {
        "singular": "recipe",
        "plural": "recipes",
        "label": "Recipe",
        "plural_label": "Recipes",
        "keywords": ["recipe", "cook", "meal", "kitchen", "menu", "food"],
        "fields": [
            {"name": "title", "type": "text", "label": "Recipe", "required": True},
            {"name": "detail", "type": "text", "label": "Method", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "draft"},
            {"name": "rating", "type": "int", "label": "Rating (1-5)", "default": 0},
        ],
    },
    "books": {
        "singular": "book",
        "plural": "books",
        "label": "Book",
        "plural_label": "Library",
        "keywords": ["book", "library", "reading", "author", "novel", "publication"],
        "fields": [
            {"name": "title", "type": "text", "label": "Title", "required": True},
            {"name": "detail", "type": "text", "label": "Synopsis", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "queued"},
            {"name": "author", "type": "text", "label": "Author", "default": ""},
        ],
    },
    "contacts": {
        "singular": "contact",
        "plural": "contacts",
        "label": "Contact",
        "plural_label": "Contacts",
        "keywords": ["contact", "crm", "lead", "customer", "client", "sales", "deal"],
        "fields": [
            {"name": "title", "type": "text", "label": "Name", "required": True},
            {"name": "detail", "type": "text", "label": "Context", "default": ""},
            {"name": "status", "type": "text", "label": "Stage", "default": "lead"},
            {"name": "company", "type": "text", "label": "Company", "default": ""},
        ],
    },
    "habits": {
        "singular": "habit",
        "plural": "habits",
        "label": "Habit",
        "plural_label": "Habits",
        "keywords": ["habit", "routine", "streak", "wellness", "tracker"],
        "fields": [
            {"name": "title", "type": "text", "label": "Habit", "required": True},
            {"name": "detail", "type": "text", "label": "Why it matters", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "active"},
            {"name": "streak", "type": "int", "label": "Current streak", "default": 0},
        ],
    },
    "bugs": {
        "singular": "issue",
        "plural": "issues",
        "label": "Issue",
        "plural_label": "Issue tracker",
        "keywords": ["bug", "issue", "ticket", "defect", "support", "incident"],
        "fields": [
            {"name": "title", "type": "text", "label": "Summary", "required": True},
            {"name": "detail", "type": "text", "label": "Reproduction", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "open"},
            {"name": "severity", "type": "int", "label": "Severity (1-5)", "default": 3},
        ],
    },
    "inventory": {
        "singular": "item",
        "plural": "items",
        "label": "Item",
        "plural_label": "Inventory",
        "keywords": ["inventory", "stock", "warehouse", "product", "catalog", "shop", "store"],
        "fields": [
            {"name": "title", "type": "text", "label": "Item", "required": True},
            {"name": "detail", "type": "text", "label": "Notes", "default": ""},
            {"name": "status", "type": "text", "label": "Availability", "default": "in stock"},
            {"name": "quantity", "type": "int", "label": "Quantity", "default": 0},
        ],
    },
}


@dataclass
class Blueprint:
    name: str
    description: str
    kind: str
    domain: dict[str, Any]
    files: dict[str, str]
    tasks: list[dict[str, Any]]
    engine: str = "local-heuristic"
    notes: list[str] = field(default_factory=list)
    degraded: bool = False
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "engine": self.engine,
            "degraded": self.degraded,
            "notes": self.notes,
            "files": [{"path": path, "language": detect_language(path), "lines": content.count("\n") + 1}
                      for path, content in self.files.items()],
            "tasks": self.tasks,
        }


SYSTEM_ARCHITECT = """
You are the Architect Agent of NEXUS OS.

Generate a complete, functional application based on the user's mission.

Return only a valid JSON object containing:
- name
- description
- kind: web-app, service or cli
- files: array of objects containing path and content
- tasks: array of objects containing title, agent and description

Architecture requirements:
- For web applications, use api/main.py for FastAPI.
- Expose the FastAPI application as app.
- Use core/ for database and business logic.
- Use web/index.html, web/styles.css and web/app.js.
- Place all automated tests inside tests/.
- Include README.md and requirements.txt.
- Use SQLite where persistence is required.
- Use plain HTML, CSS and JavaScript without a build step.
- Use root-relative API URLs beginning /api/ and assets /styles.css and /app.js.
- Target Python 3.12, FastAPI 0.115.6 and Pydantic 2.10.6. Use Field(pattern=...), never regex=; use from_attributes=True.
- Use only standard library, FastAPI, Pydantic, SQLAlchemy 2.0.36, pytest and httpx. No external CDNs.
- Implement the actual features requested by the user.
- Include meaningful validation and error handling.
- Render user-provided values with textContent and DOM APIs, never innerHTML.
- Alias datetime types (e.g. import datetime as dt; date: dt.date) to avoid Pydantic field/type name collisions.
- Refresh dashboard analytics after mutations; handle failed HTTP responses and show useful errors.
- Use responsive layouts, accessible labels, keyboard controls, empty/loading states and consistent spacing.
- Test invalid input, persistence, update and delete paths, not only happy paths.
- Include functional tests with assertions using synchronous FastAPI TestClient (HTTPX 0.28.1).
- Use TestClient as a context manager for application startup and shutdown.
- Include __init__.py in Python package directories.
- Never generate placeholder modules or functions.
- Keep code compact enough to finish the entire JSON response.
- Keep all files complete and internally consistent.
- Use relative POSIX paths only.
- Never include secrets or binary files.
- Keep the project under 40 files.

Allowed agents:
architect, frontend, backend, debugging, security, testing.
"""


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "nexus-project"


def _title_from_prompt(prompt: str) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z0-9+-]*", prompt)
    stop = {
        "build", "create", "make", "develop", "design", "generate", "please", "a", "an", "the",
        "me", "for", "with", "that", "which", "using", "simple", "small", "web", "application",
        "app", "platform", "tool", "system", "and", "of", "to", "in", "on", "my", "our", "new",
    }
    picked = [word for word in words if word.lower() not in stop][:3]
    if not picked:
        return "Untitled Workspace"
    return " ".join(word.capitalize() for word in picked)


def _pick_domain(prompt: str) -> dict[str, Any]:
    lowered = prompt.lower()
    best: tuple[int, dict[str, Any]] | None = None
    for domain in DOMAINS.values():
        hits = sum(1 for keyword in domain["keywords"] if keyword in lowered)
        if hits and (best is None or hits > best[0]):
            best = (hits, domain)
    if best:
        return best[1]
    generic = {
        "singular": "entry",
        "plural": "entries",
        "label": "Entry",
        "plural_label": "Entries",
        "keywords": [],
        "fields": [
            {"name": "title", "type": "text", "label": "Title", "required": True},
            {"name": "detail", "type": "text", "label": "Detail", "default": ""},
            {"name": "status", "type": "text", "label": "Status", "default": "open"},
            {"name": "score", "type": "int", "label": "Score", "default": 0},
        ],
    }
    return generic


def _pick_kind(prompt: str) -> str:
    lowered = prompt.lower()
    if re.search(r"\b(cli|command[- ]line|terminal tool|shell tool)\b", lowered):
        return "cli"
    if re.search(r"\b(web[ -]?(?:application|app)|website|web client|dashboard|front[- ]?end|full[- ]?stack|ui)\b", lowered):
        return "web-app"
    if re.search(r"\b(api|rest|backend|endpoint|microservice|service)\b", lowered):
        return "service"
    return "web-app"


STORE_TEMPLATE = '''"""@@DOC@@"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "@@SLUG@@.db"

SCHEMA = """
@@SCHEMA_SQL@@
"""

FIELDS = @@FIELDS_REPR@@
SEARCHABLE = @@SEARCHABLE_REPR@@
NUMERIC = {"int", "float"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialise(db_path: Path | str = DB_PATH) -> None:
    with connect(db_path) as connection:
        connection.executescript(SCHEMA)


def _row(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def _validate(payload: dict, partial: bool = False) -> None:
    if not partial:
        title = payload.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title is required")
    for name, spec in FIELDS.items():
        if name not in payload or payload[name] is None:
            continue
        if spec["type"] in {"int", "float"} and not isinstance(payload[name], (int, float)):
            raise ValueError(f"{name} must be numeric")
        if spec["type"] == "text" and not isinstance(payload[name], str):
            raise ValueError(f"{name} must be text")


def create(@@CREATE_SIG@@) -> dict:
    initialise(db_path)
    payload = {@@PAYLOAD_DICT@@}
    payload["title"] = title.strip()
    _validate(payload)
    payload["created_at"] = _now()
    columns = ", ".join(payload)
    placeholders = ", ".join("?" for _ in payload)
    with connect(db_path) as connection:
        cursor = connection.execute(
            f"INSERT INTO @@PLURAL@@ ({columns}) VALUES ({placeholders})",
            tuple(payload.values()),
        )
        item_id = cursor.lastrowid
    item = get(db_path, int(item_id or 0))
    if item is None:
        raise RuntimeError("created record could not be read back")
    return item


def get(db_path: Path | str = DB_PATH, item_id: int = 0) -> dict | None:
    initialise(db_path)
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM @@PLURAL@@ WHERE id = ?", (item_id,)).fetchone()
    return _row(row)


def list_items(db_path: Path | str = DB_PATH, search: str | None = None) -> list[dict]:
    initialise(db_path)
    query = "SELECT * FROM @@PLURAL@@"
    params: tuple = ()
    if search:
        clause = " OR ".join(f"{name} LIKE ?" for name in SEARCHABLE)
        query += f" WHERE {clause}"
        params = tuple(f"%{search}%" for _ in SEARCHABLE)
    query += " ORDER BY id DESC"
    with connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def update(db_path: Path | str = DB_PATH, item_id: int = 0, **changes) -> dict | None:
    initialise(db_path)
    allowed = {name for name in FIELDS if name != "id"}
    payload = {key: value for key, value in changes.items() if key in allowed and value is not None}
    payload.pop("created_at", None)
    if "title" in payload and (not isinstance(payload["title"], str) or not payload["title"].strip()):
        raise ValueError("title cannot be empty")
    if not payload:
        return get(db_path, item_id)
    _validate(payload, partial=True)
    assignments = ", ".join(f"{key} = ?" for key in payload)
    with connect(db_path) as connection:
        connection.execute(
            f"UPDATE @@PLURAL@@ SET {assignments} WHERE id = ?",
            (*payload.values(), item_id),
        )
    return get(db_path, item_id)


def delete(db_path: Path | str = DB_PATH, item_id: int = 0) -> bool:
    initialise(db_path)
    with connect(db_path) as connection:
        cursor = connection.execute("DELETE FROM @@PLURAL@@ WHERE id = ?", (item_id,))
        return cursor.rowcount > 0


def stats(db_path: Path | str = DB_PATH) -> dict:
    initialise(db_path)
    with connect(db_path) as connection:
        total = connection.execute("SELECT COUNT(*) FROM @@PLURAL@@").fetchone()[0]
        by_status = connection.execute(
            "SELECT status, COUNT(*) AS count FROM @@PLURAL@@ GROUP BY status ORDER BY count DESC"
        ).fetchall()
    return {"total": total, "by_status": [dict(row) for row in by_status]}
'''

API_TEMPLATE = '''"""@@DOC@@"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core.store import create, delete, get, initialise, list_items, stats, update

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "@@SLUG@@.db"

@asynccontextmanager
async def lifespan(_: FastAPI):
    initialise(DB_PATH)
    yield


app = FastAPI(title="@@NAME@@ API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class @@MODEL@@Create(BaseModel):
@@CREATE_FIELDS@@


class @@MODEL@@Update(BaseModel):
@@UPDATE_FIELDS@@


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "store": str(DB_PATH.name)}


@app.get("/api/@@PLURAL@@")
def read_@@PLURAL@@(search: str | None = Query(default=None, max_length=120)) -> list[dict]:
    return list_items(DB_PATH, search)


@app.get("/api/@@PLURAL@@/stats")
def read_stats() -> dict:
    return stats(DB_PATH)


@app.get("/api/@@PLURAL@@/{item_id}")
def read_one(item_id: int) -> dict:
    item = get(DB_PATH, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="@@LABEL@@ not found")
    return item


@app.post("/api/@@PLURAL@@", status_code=201)
def create_one(payload: @@MODEL@@Create) -> dict:
    try:
        return create(DB_PATH, **payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.patch("/api/@@PLURAL@@/{item_id}")
def update_one(item_id: int, payload: @@MODEL@@Update) -> dict:
    if get(DB_PATH, item_id) is None:
        raise HTTPException(status_code=404, detail="@@LABEL@@ not found")
    try:
        item = update(DB_PATH, item_id, **payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="@@LABEL@@ not found")
    return item


@app.delete("/api/@@PLURAL@@/{item_id}")
def delete_one(item_id: int) -> dict:
    if not delete(DB_PATH, item_id):
        raise HTTPException(status_code=404, detail="@@LABEL@@ not found")
    return {"deleted": item_id}
'''

TEST_TEMPLATE = '''"""Generated tests for @@TARGET@@ (NEXUS OS testing agent)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.store import create, delete, get, initialise, list_items, update  # noqa: E402


def test_schema_initialises(tmp_path: Path) -> None:
    database = tmp_path / "test.db"
    initialise(database)
    assert list_items(database) == []


def test_create_and_read(tmp_path: Path) -> None:
    database = tmp_path / "test.db"
    created = create(database, @@SAMPLE_ARGS@@)
    assert created["id"] > 0
    assert created["title"] == @@SAMPLE_TITLE@@
    fetched = get(database, created["id"])
    assert fetched is not None
    assert fetched["id"] == created["id"]


def test_search_and_list(tmp_path: Path) -> None:
    database = tmp_path / "test.db"
    create(database, @@SAMPLE_ARGS@@)
    assert len(list_items(database)) == 1
    assert len(list_items(database, search="no-such-value")) == 0


def test_update_and_delete(tmp_path: Path) -> None:
    database = tmp_path / "test.db"
    created = create(database, @@SAMPLE_ARGS@@)
    updated = update(database, created["id"], title="Updated @@LABEL@@")
    assert updated is not None
    assert updated["title"] == "Updated @@LABEL@@"
    assert delete(database, created["id"]) is True
    assert get(database, created["id"]) is None
'''

SCHEMA_TEMPLATE = """-- @@NAME@@ schema, generated by NEXUS OS
CREATE TABLE IF NOT EXISTS @@PLURAL@@ (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
@@COLUMNS@@
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_@@PLURAL@@_status ON @@PLURAL@@ (status);
"""

README_TEMPLATE = """# @@NAME@@

@@DESCRIPTION@@

Generated by NEXUS OS from the mission:

> @@PROMPT@@

## Layout

```
@@TREE@@
```

## Run

@@RUN_BLOCK@@

## Test

```bash
python -m pytest tests -v
```

## Notes

- Data lives in `data/@@SLUG@@.db` (SQLite, created on first write).
- All inputs are validated in the store layer before SQL executes; queries use bound parameters.
- The browser client falls back to local storage when the API is unreachable and says so in the header.
"""

WEB_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>@@NAME@@</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <header class="masthead">
    <div class="identity">
      <span class="mark" aria-hidden="true"></span>
      <div>
        <h1>@@NAME@@</h1>
        <p>@@DESCRIPTION@@</p>
      </div>
    </div>
    <div class="runtime" id="mode-badge" data-mode="connecting">
      <span class="dot" aria-hidden="true"></span>
      <span id="mode-label">Connecting</span>
    </div>
  </header>

  <main class="layout">
    <section class="panel collection">
      <header class="panel-head">
        <h2>@@PLURAL_LABEL@@</h2>
        <span class="count" id="count">0</span>
      </header>
      <div class="toolbar">
        <label class="search">
          <span class="sr-only">Search</span>
          <input id="search" type="search" placeholder="Search @@PLURAL@@" autocomplete="off" />
        </label>
        <div class="filters" id="filters" role="group" aria-label="Filter by status"></div>
      </div>
      <ul class="records" id="records"></ul>
      <div class="empty" id="empty" hidden>
        <p class="empty-title">Nothing here yet</p>
        <p class="empty-body">Add the first @@SINGULAR@@ using the form.</p>
      </div>
    </section>

    <section class="panel composer">
      <header class="panel-head">
        <h2 id="form-title">New @@SINGULAR@@</h2>
      </header>
      <form id="record-form" novalidate>
        <div class="fields" id="fields"></div>
        <p class="error" id="form-error" role="alert" hidden></p>
        <div class="actions">
          <button type="submit" class="btn primary" id="submit">Create @@SINGULAR@@</button>
          <button type="button" class="btn ghost" id="cancel" hidden>Cancel edit</button>
        </div>
      </form>
      <div class="runtime-note">
        <h3>Runtime</h3>
        <p id="runtime-note">Checking API availability…</p>
      </div>
    </section>
  </main>

  <footer class="footer">
    <span>@@NAME@@ · @@SINGULAR@@ store</span>
    <span id="clock" aria-hidden="true"></span>
  </footer>

  <script src="app.js"></script>
</body>
</html>
"""

WEB_CSS = """/* @@NAME@@ — generated interface */
:root {
  --bg: #0a0b0d;
  --panel: #111317;
  --panel-2: #15181d;
  --line: #24272e;
  --line-soft: #1b1e24;
  --text: #eaecf1;
  --muted: #8d95a3;
  --accent: #d7f45a;
  --accent-ink: #14160c;
  --danger: #ff6a5f;
  --radius: 3px;
  --mono: ui-monospace, "SFMono-Regular", "Cascadia Mono", Consolas, monospace;
}

* { box-sizing: border-box; }

body {
  margin: 0;
  min-height: 100vh;
  background:
    linear-gradient(#0a0b0d, #0a0b0d) padding-box,
    repeating-linear-gradient(90deg, rgba(255,255,255,0.02) 0 1px, transparent 1px 80px);
  color: var(--text);
  font: 15px/1.55 "Inter", "Segoe UI", system-ui, sans-serif;
  display: flex;
  flex-direction: column;
}

.masthead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 22px 32px;
  border-bottom: 1px solid var(--line);
}

.identity { display: flex; align-items: center; gap: 16px; }
.identity h1 { margin: 0; font-size: 19px; letter-spacing: -0.01em; }
.identity p { margin: 2px 0 0; color: var(--muted); font-size: 12.5px; }
.mark {
  width: 26px; height: 26px; display: block;
  background: var(--accent);
  clip-path: polygon(0 0, 100% 0, 100% 62%, 62% 100%, 0 100%);
}

.runtime {
  display: flex; align-items: center; gap: 8px;
  font-family: var(--mono); font-size: 11px; letter-spacing: 0.08em;
  text-transform: uppercase; color: var(--muted);
  border: 1px solid var(--line); padding: 6px 10px; border-radius: var(--radius);
}
.runtime .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--muted); }
.runtime[data-mode="live"] .dot { background: var(--accent); }
.runtime[data-mode="local"] .dot { background: #f0b45a; }
.runtime[data-mode="error"] .dot { background: var(--danger); }

.layout {
  flex: 1;
  display: grid;
  grid-template-columns: minmax(0, 1.65fr) minmax(320px, 1fr);
  gap: 1px;
  background: var(--line);
  margin: 24px 32px;
  border: 1px solid var(--line);
}

.panel { background: var(--panel); padding: 20px 22px; min-width: 0; }
.panel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.panel-head h2 { margin: 0; font-size: 13px; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); font-weight: 600; }
.count { font-family: var(--mono); font-size: 12px; color: var(--muted); border: 1px solid var(--line); padding: 2px 8px; border-radius: 999px; }

.toolbar { display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px; }
.search input {
  width: 100%; padding: 10px 12px; color: var(--text);
  background: var(--panel-2); border: 1px solid var(--line); border-radius: var(--radius);
  font: inherit; font-size: 13.5px;
}
.search input:focus-visible, .field input:focus-visible, .field textarea:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 1px; border-color: transparent;
}
.filters { display: flex; flex-wrap: wrap; gap: 6px; }
.chip {
  border: 1px solid var(--line); background: transparent; color: var(--muted);
  padding: 4px 10px; border-radius: var(--radius); font-family: var(--mono);
  font-size: 10.5px; letter-spacing: 0.06em; text-transform: uppercase; cursor: pointer;
}
.chip[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }

.records { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.record {
  border: 1px solid var(--line-soft); background: var(--panel-2);
  padding: 12px 14px; border-radius: var(--radius);
  display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px;
}
.record:hover { border-color: var(--line); }
.record h3 { margin: 0; font-size: 14px; font-weight: 550; }
.record p { margin: 4px 0 0; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
.record-meta { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; font-family: var(--mono); font-size: 10.5px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }
.status { color: var(--accent); }
.record-actions { display: flex; gap: 6px; align-items: start; }
.icon-btn {
  background: transparent; border: 1px solid var(--line); color: var(--muted);
  font-family: var(--mono); font-size: 10.5px; padding: 4px 7px;
  border-radius: var(--radius); cursor: pointer; text-transform: uppercase;
}
.icon-btn:hover { color: var(--text); border-color: var(--muted); }
.icon-btn.danger:hover { color: var(--danger); border-color: var(--danger); }

.empty { border: 1px dashed var(--line); padding: 40px 20px; text-align: center; }
.empty-title { margin: 0 0 4px; font-size: 14px; }
.empty-body { margin: 0; color: var(--muted); font-size: 13px; }

.fields { display: flex; flex-direction: column; gap: 12px; }
.field label { display: block; font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); margin-bottom: 5px; }
.field input, .field textarea, .field select {
  width: 100%; background: var(--panel-2); border: 1px solid var(--line);
  color: var(--text); border-radius: var(--radius); padding: 9px 11px;
  font: inherit; font-size: 13.5px;
}
.field textarea { min-height: 96px; resize: vertical; }
.actions { display: flex; gap: 8px; margin-top: 16px; }
.btn {
  border-radius: var(--radius); padding: 9px 14px; font: inherit; font-size: 13px;
  font-weight: 600; cursor: pointer; border: 1px solid transparent;
}
.btn.primary { background: var(--accent); color: var(--accent-ink); }
.btn.primary:hover { filter: brightness(1.06); }
.btn.ghost { background: transparent; border-color: var(--line); color: var(--muted); }
.btn.ghost:hover { color: var(--text); }
.error { color: var(--danger); font-size: 12.5px; margin: 10px 0 0; }
.hint { color: var(--muted); font-size: 11.5px; margin: 10px 0 0; }
.runtime-note { margin-top: 26px; padding-top: 16px; border-top: 1px solid var(--line-soft); }
.runtime-note h3 { margin: 0 0 6px; font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }
.runtime-note p { margin: 0; color: var(--muted); font-size: 12.5px; }

.footer {
  display: flex; justify-content: space-between; gap: 12px;
  padding: 14px 32px; border-top: 1px solid var(--line);
  font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.06em;
  text-transform: uppercase; color: var(--muted);
}
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); border: 0; }

@media (max-width: 880px) {
  .layout { grid-template-columns: 1fr; margin: 16px; }
  .masthead, .footer { padding-inline: 16px; }
}
"""

WEB_JS = """/* @@NAME@@ — browser client generated by NEXUS OS */
"use strict";

const FIELDS = @@FIELDS_JSON@@;
const API = "/api/@@PLURAL@@";
const STORAGE_KEY = "nexus.@@SLUG@@.records";
const state = { records: [], query: "", status: "all", editingId: null, mode: "connecting" };

const $ = (id) => document.getElementById(id);

function text(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function readCache() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (error) {
    return null;
  }
}

function writeCache(records) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(records));
    return true;
  } catch (error) {
    return false;
  }
}

async function request(path, options) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 2500);
  try {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      ...(options || {}),
    });
    if (!response.ok) throw new Error("HTTP " + response.status);
    if (response.status === 204) return null;
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

function setMode(mode) {
  state.mode = mode;
  const badge = $("mode-badge");
  badge.dataset.mode = mode;
  const labels = {
    live: "Live API",
    local: "Local demo store",
    connecting: "Connecting",
    error: "API unavailable",
  };
  $("mode-label").textContent = labels[mode] || mode;
  $("runtime-note").textContent = mode === "live"
    ? "Records are persisted by the FastAPI service in SQLite. Mutations hit the API."
    : mode === "local"
      ? "API unreachable. Records are held in this browser (local storage, or memory if storage is blocked). This is a labelled demo fallback."
      : "Checking for a running API, then falling back to browser storage.";
}

async function loadRecords() {
  try {
    const data = await request(API);
    if (!Array.isArray(data)) throw new Error("Unexpected payload");
    state.records = data;
    setMode("live");
  } catch (error) {
    const cached = readCache();
    state.records = Array.isArray(cached) ? cached : [];
    setMode("local");
  }
  render();
}

function payloadFromForm(form) {
  const payload = {};
  for (const field of FIELDS) {
    const input = form.elements.namedItem(field.name);
    if (!input) continue;
    if (field.type === "bool") {
      payload[field.name] = Boolean(input.checked);
    } else if (field.type === "int" || field.type === "float") {
      payload[field.name] = Number(input.value || 0);
    } else {
      payload[field.name] = input.value;
    }
  }
  return payload;
}

async function submitRecord(event) {
  event.preventDefault();
  const form = $("record-form");
  const error = $("form-error");
  const payload = payloadFromForm(form);
  if (!payload.title || !String(payload.title).trim()) {
    error.textContent = "A title is required.";
    error.hidden = false;
    return;
  }
  error.hidden = true;
  const editing = state.editingId;

  if (state.mode === "live") {
    try {
      if (editing) {
        await request(API + "/" + editing, { method: "PATCH", body: JSON.stringify(payload) });
      } else {
        await request(API, { method: "POST", body: JSON.stringify(payload) });
      }
      resetForm();
      await loadRecords();
      return;
    } catch (failure) {
      setMode("local");
    }
  }

  if (editing) {
    state.records = state.records.map((record) =>
      record.id === editing ? { ...record, ...payload } : record
    );
  } else {
    state.records = [
      { ...payload, id: Date.now(), created_at: new Date().toISOString() },
      ...state.records,
    ];
  }
  writeCache(state.records);
  resetForm();
  render();
}

async function removeRecord(id) {
  if (state.mode === "live") {
    try {
      await request(API + "/" + id, { method: "DELETE" });
      await loadRecords();
      return;
    } catch (failure) {
      setMode("local");
    }
  }
  state.records = state.records.filter((record) => record.id !== id);
  writeCache(state.records);
  render();
}

function beginEdit(record) {
  state.editingId = record.id;
  const form = $("record-form");
  for (const field of FIELDS) {
    const input = form.elements.namedItem(field.name);
    if (!input) continue;
    if (field.type === "bool") input.checked = Boolean(record[field.name]);
    else input.value = record[field.name] ?? "";
  }
  $("form-title").textContent = "Edit @@SINGULAR@@";
  $("submit").textContent = "Save changes";
  $("cancel").hidden = false;
  form.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function resetForm() {
  state.editingId = null;
  $("record-form").reset();
  $("form-title").textContent = "New @@SINGULAR@@";
  $("submit").textContent = "Create @@SINGULAR@@";
  $("cancel").hidden = true;
  $("form-error").hidden = true;
}

function renderFields() {
  const container = $("fields");
  container.textContent = "";
  for (const field of FIELDS) {
    const wrapper = text("div", "field");
    const label = text("label", null, field.label + (field.required ? " *" : ""));
    label.htmlFor = "field-" + field.name;
    wrapper.appendChild(label);
    let input;
            if (field.name === "detail" || field.name === "body") {
      input = document.createElement("textarea");
    } else if (field.type === "bool") {
      input = document.createElement("input");
      input.type = "checkbox";
    } else if (field.type === "int" || field.type === "float") {
      input = document.createElement("input");
      input.type = "number";
      input.step = field.type === "int" ? "1" : "0.01";
    } else {
      input = document.createElement("input");
      input.type = "text";
      input.maxLength = 400;
    }
    input.id = "field-" + field.name;
    input.name = field.name;
    if (field.default !== undefined) input.value = field.default;
    wrapper.appendChild(input);
    container.appendChild(wrapper);
  }
}

function renderFilters() {
  const container = $("filters");
  container.textContent = "";
  const statuses = ["all", ...new Set(state.records.map((record) => String(record.status || "open")))];
  for (const status of statuses) {
    const button = text("button", "chip", status);
    button.type = "button";
    button.dataset.status = status;
    button.setAttribute("aria-pressed", String(state.status === status));
    button.addEventListener("click", () => {
      state.status = status;
      render();
    });
    container.appendChild(button);
  }
}

function render() {
  const list = $("records");
  list.textContent = "";
  const query = state.query.trim().toLowerCase();
  const visible = state.records.filter((record) => {
    const matchesStatus = state.status === "all" || String(record.status || "open") === state.status;
    const haystack = FIELDS.map((field) => String(record[field.name] ?? "")).join(" ").toLowerCase();
    return matchesStatus && (!query || haystack.includes(query));
  });

  $("count").textContent = String(state.records.length);
  renderFilters();

  if (!visible.length) {
    $("empty").hidden = false;
    $("empty").querySelector(".empty-title").textContent = state.records.length ? "No matching records" : "Nothing here yet";
  } else {
    $("empty").hidden = true;
    for (const record of visible) {
      const item = document.createElement("li");
      item.className = "record";
      const body = document.createElement("div");
      body.appendChild(text("h3", null, String(record.title || "Untitled")));
      if (record.detail) body.appendChild(text("p", null, String(record.detail)));
      const meta = text("div", "record-meta");
      meta.appendChild(text("span", "status", String(record.status || "open")));
      for (const field of FIELDS) {
        if (["title", "detail", "status"].includes(field.name)) continue;
        if (record[field.name] === undefined || record[field.name] === "") continue;
        meta.appendChild(text("span", null, field.label + ": " + record[field.name]));
      }
      body.appendChild(meta);
      const actions = text("div", "record-actions");
      const edit = text("button", "icon-btn", "Edit");
      edit.type = "button";
      edit.addEventListener("click", () => beginEdit(record));
      const remove = text("button", "icon-btn danger", "Delete");
      remove.type = "button";
      remove.addEventListener("click", () => removeRecord(record.id));
      actions.append(edit, remove);
      item.append(body, actions);
      list.appendChild(item);
    }
  }
}

function clock() {
  const now = new Date();
  $("clock").textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function boot() {
  renderFields();
  setMode("connecting");
  $("record-form").addEventListener("submit", submitRecord);
  $("cancel").addEventListener("click", resetForm);
  $("search").addEventListener("input", (event) => {
    state.query = event.target.value;
    render();
  });
  clock();
  setInterval(clock, 30000);
  loadRecords().catch(() => {
    setMode("error");
    render();
  });
}

document.addEventListener("DOMContentLoaded", boot);
"""

CLI_TEMPLATE = '''"""@@DOC@@"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.store import create, delete, get, list_items, update

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "@@SLUG@@.db"


def command_add(args: argparse.Namespace) -> int:
    item = create(DB_PATH, title=args.title, @@CLI_CREATE@@)
    print(f"created #{item['id']}: {item['title']}")
    return 0


def command_list(args: argparse.Namespace) -> int:
    items = list_items(DB_PATH, search=args.search)
    if not items:
        print("no @@PLURAL@@ recorded")
        return 0
    width = max(len(item["title"]) for item in items)
    print(f"{'ID':>4}  {'TITLE':<{width}}  STATUS")
    for item in items:
        print(f"{item['id']:>4}  {item['title']:<{width}}  {item['status']}")
    return 0


def command_complete(args: argparse.Namespace) -> int:
    item = update(DB_PATH, args.id, status="done")
    if item is None:
        print(f"no @@SINGULAR@@ with id {args.id}", file=sys.stderr)
        return 1
    print(f"completed #{item['id']}: {item['title']}")
    return 0


def command_delete(args: argparse.Namespace) -> int:
    if not delete(DB_PATH, args.id):
        print(f"no @@SINGULAR@@ with id {args.id}", file=sys.stderr)
        return 1
    print(f"deleted #{args.id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="@@SLUG@@", description="@@DESCRIPTION@@")
    subparsers = parser.add_subparsers(dest="command")

    add = subparsers.add_parser("add", help="create a @@SINGULAR@@")
    add.add_argument("title")
    @@CLI_ARGS@@
    add.set_defaults(func=command_add)

    listing = subparsers.add_parser("list", help="list @@PLURAL@@")
    listing.add_argument("--search", default=None)
    listing.set_defaults(func=command_list)

    complete = subparsers.add_parser("complete", help="mark a @@SINGULAR@@ done")
    complete.add_argument("id", type=int)
    complete.set_defaults(func=command_complete)

    remove = subparsers.add_parser("delete", help="delete a @@SINGULAR@@")
    remove.add_argument("id", type=int)
    remove.set_defaults(func=command_delete)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
'''

PY_TYPES = {"text": "str", "int": "int", "float": "float", "bool": "bool"}


def _field_default(field: dict) -> str:
    value = field.get("default")
    if field["type"] == "text":
        return repr(value or "")
    if field["type"] == "bool":
        return "True" if value else "False"
    if field["type"] == "float":
        return repr(float(value or 0.0))
    return str(int(value or 0))


def _column_sql(field: dict) -> str:
    name = field["name"]
    if field["type"] == "text":
        return f"    {name} TEXT NOT NULL DEFAULT '{field.get('default', '')}'"
    if field["type"] == "int":
        return f"    {name} INTEGER NOT NULL DEFAULT {int(field.get('default', 0) or 0)}"
    if field["type"] == "float":
        return f"    {name} REAL NOT NULL DEFAULT {float(field.get('default', 0.0) or 0.0)}"
    if field["type"] == "bool":
        return f"    {name} INTEGER NOT NULL DEFAULT {1 if field.get('default') else 0}"
    return f"    {name} TEXT NOT NULL DEFAULT ''"


def _sample_value(field: dict) -> Any:
    if field["type"] == "int":
        return 2
    if field["type"] == "float":
        return 19.5
    if field["type"] == "bool":
        return True
    return f"Sample {field['label'].lower()}"


def _signature(fields: list[dict]) -> str:
    parts = ["db_path: Path | str = DB_PATH", "*", "title: str"]
    for field in fields:
        if field["name"] == "title":
            continue
        parts.append(f"{field['name']}: {PY_TYPES[field['type']]} = {_field_default(field)}")
    return ", ".join(parts)


def _generated_domain(prompt: str) -> dict[str, Any]:
    domain = dict(_pick_domain(prompt))
    fields = domain.get("fields") or _pick_domain("generic")["fields"]
    domain["fields"] = fields
    return domain


def build_local_blueprint(prompt: str, name: str | None = None) -> Blueprint:
    prompt = prompt.strip()
    if len(prompt) < MIN_PROMPT:
        raise ValidationError(f"Describe the project in at least {MIN_PROMPT} characters.")
    if len(prompt) > MAX_PROMPT:
        raise ValidationError(f"Prompt exceeds {MAX_PROMPT} characters.")
    domain = _generated_domain(prompt)
    kind = _pick_kind(prompt)
    project_name = (name or _title_from_prompt(prompt)).strip()[:64] or "Untitled Workspace"
    slug = _slugify(project_name)
    description = prompt.rstrip(".") + "."
    singular = domain["singular"]
    plural = domain["plural"]
    label = domain["label"]
    plural_label = domain["plural_label"]
    model = "".join(part.capitalize() for part in singular.split("_"))
    fields = domain["fields"]
    field_map = {field["name"]: field for field in fields}

    schema_columns = ",\n".join(_column_sql(field) for field in fields if field["name"] != "title")
    index_columns = ["created_at"] + (["status"] if "status" in field_map else [])
    index_sql = "\n".join(
        f"CREATE INDEX IF NOT EXISTS idx_{plural}_{column} ON {plural} ({column});"
        for column in index_columns
    )
    schema_sql = (
        f"CREATE TABLE IF NOT EXISTS {plural} (\n"
        "    id INTEGER PRIMARY KEY AUTOINCREMENT,\n"
        f"    title TEXT NOT NULL,\n{schema_columns},\n"
        "    created_at TEXT NOT NULL\n"
        ");\n\n"
        f"{index_sql}"
    )

    store = (
        STORE_TEMPLATE.replace("@@DOC@@", f"SQLite persistence for {label} records.")
        .replace("@@SLUG@@", slug)
        .replace("@@PLURAL@@", plural)
        .replace("@@SCHEMA_SQL@@", schema_sql)
        .replace("@@FIELDS_REPR@@", repr({field["name"]: {"type": field["type"]} for field in fields}))
        .replace("@@SEARCHABLE_REPR@@", repr([field["name"] for field in fields if field["type"] == "text"]))
        .replace("@@CREATE_SIG@@", _signature(fields))
        .replace(
            "@@PAYLOAD_DICT@@",
            ", ".join(f'"{field["name"]}": {field["name"]}' for field in fields if field["name"] != "title"),
        )
    )

    create_fields = []
    update_fields = []
    for field in fields:
        py_type = PY_TYPES[field["type"]]
        if field["name"] == "title":
            create_fields.append('    title: str = Field(min_length=1, max_length=200)')
            update_fields.append("    title: str | None = Field(default=None, min_length=1, max_length=200)")
        elif field["name"] == "detail":
            create_fields.append('    detail: str = Field(default="", max_length=8000)')
            update_fields.append("    detail: str | None = None")
        else:
            create_fields.append(f"    {field['name']}: {py_type} = {_field_default(field)}")
            update_fields.append(f"    {field['name']}: {py_type} | None = None")

    api = (
        API_TEMPLATE.replace("@@DOC@@", f"HTTP API for {project_name}.")
        .replace("@@NAME@@", project_name)
        .replace("@@SLUG@@", slug)
        .replace("@@PLURAL@@", plural)
        .replace("@@MODEL@@", model)
        .replace("@@LABEL@@", label)
        .replace("@@CREATE_FIELDS@@", "\n".join(create_fields))
        .replace("@@UPDATE_FIELDS@@", "\n".join(update_fields))
    )

    sample_kwargs = []
    for field in fields:
        if field["name"] == "title":
            continue
        value = _sample_value(field)
        sample_kwargs.append(f"{field['name']}={value!r}")
    sample_title_expr = '"Sample " + "' + label + '"'
    test_code = (
        TEST_TEMPLATE.replace("@@TARGET@@", f"{singular} store")
        .replace(
            "@@SAMPLE_ARGS@@",
            "title=" + sample_title_expr + (", " + ", ".join(sample_kwargs) if sample_kwargs else ""),
        )
        .replace("@@SAMPLE_TITLE@@", sample_title_expr)
        .replace("@@LABEL@@", label)
    )

    schema_file = (
        SCHEMA_TEMPLATE.replace("@@NAME@@", project_name)
        .replace("@@PLURAL@@", plural)
        .replace("@@COLUMNS@@", "\n".join(_column_sql(field) for field in fields if field["name"] != "title"))
    )

    files: dict[str, str] = {
        "README.md": "",
        "core/__init__.py": '"""Core domain package."""\n',
        "core/store.py": store,
        "tests/test_store.py": test_code,
        "db/schema.sql": schema_file,
    }
    if kind in {"web-app", "service"}:
        files["api/__init__.py"] = '"""HTTP layer."""\n'
        files["api/main.py"] = api
    if kind == "web-app":
        fields_json = json.dumps(
            [
                {
                    "name": field["name"],
                    "label": field["label"],
                    "type": field["type"],
                    "required": bool(field.get("required")),
                    "default": field.get("default", "" if field["type"] == "text" else 0),
                }
                for field in fields
            ],
            indent=2,
        )
        replacements = {
            "@@NAME@@": project_name,
            "@@DESCRIPTION@@": description,
            "@@PLURAL@@": plural,
            "@@PLURAL_LABEL@@": plural_label,
            "@@SINGULAR@@": singular,
            "@@SLUG@@": slug,
        }
        html = WEB_HTML
        css = WEB_CSS.replace("@@NAME@@", project_name)
        js = WEB_JS
        for token, value in {**replacements, "@@FIELDS_JSON@@": fields_json}.items():
            html = html.replace(token, value)
            js = js.replace(token, value)
        files["web/index.html"] = html
        files["web/styles.css"] = css
        files["web/app.js"] = js
    if kind == "cli":
        cli_args = []
        cli_kwargs = []
        for field in fields:
            if field["name"] == "title":
                continue
            cli_args.append(
                f'    add.add_argument("--{field["name"]}", default={_field_default(field)!r})'
            )
            cli_kwargs.append(f'{field["name"]}=args.{field["name"]}')
        files["cli.py"] = (
            CLI_TEMPLATE.replace("@@DOC@@", f"Command line interface for {project_name}.")
            .replace("@@NAME@@", project_name)
            .replace("@@DESCRIPTION@@", description)
            .replace("@@SLUG@@", slug)
            .replace("@@SINGULAR@@", singular)
            .replace("@@PLURAL@@", plural)
            .replace("@@CLI_CREATE@@", ", ".join(cli_kwargs))
            .replace("@@CLI_ARGS@@", "\n".join(cli_args))
        )

    tree_lines = "\n".join(sorted(files))
    run_block = ""
    if kind == "web-app":
        run_block = (
            "```bash\n"
            "# API\nuvicorn api.main:app --reload --port 8000\n\n"
            "# In another terminal: open web/index.html, or serve it\n"
            "python -m http.server 5173 --directory web\n"
            "```\n\n"
            "The browser client uses the API when it is reachable and falls back to a clearly\n"
            "labelled local demo store otherwise."
        )
    elif kind == "service":
        run_block = "```bash\nuvicorn api.main:app --reload --port 8000\n```"
    else:
        run_block = "```bash\npython cli.py --help\npython cli.py add \"First record\"\npython cli.py list\n```"

    files["README.md"] = (
        README_TEMPLATE.replace("@@NAME@@", project_name)
        .replace("@@DESCRIPTION@@", description)
        .replace("@@PROMPT@@", prompt)
        .replace("@@TREE@@", tree_lines)
        .replace("@@RUN_BLOCK@@", run_block)
        .replace("@@SLUG@@", slug)
    )

    tasks = [
        {
            "title": "Design data model and module boundaries",
            "description": f"Define the {label.lower()} record shape and the core/store.py contract.",
            "agent": "architect",
            "status": "done",
        },
        {
            "title": f"Implement {label.lower()} persistence",
            "description": "SQLite schema, validated writes and bound-parameter queries.",
            "agent": "backend",
            "status": "pending",
        },
    ]
    if kind in {"web-app", "service"}:
        tasks.append(
            {
                "title": "Expose and validate HTTP endpoints",
                "description": f"CRUD routes for /api/{plural} with 404 and 422 handling.",
                "agent": "backend",
                "status": "pending",
            }
        )
    if kind == "web-app":
        tasks.append(
            {
                "title": f"Build the {label.lower()} workspace UI",
                "description": "Browser client with search, filters, edit and delete.",
                "agent": "frontend",
                "status": "pending",
            }
        )
    tasks += [
        {
            "title": "Run the generated test suite",
            "description": "Execute pytest in the sandbox and triage failures.",
            "agent": "testing",
            "status": "pending",
        },
        {
            "title": "Security and dependency review",
            "description": "Check for injection sinks, secrets and unsafe execution.",
            "agent": "security",
            "status": "pending",
        },
        {
            "title": "Clear static analysis findings",
            "description": "Review the debugger queue and approve verified fixes.",
            "agent": "debugging",
            "status": "pending",
        },
    ]

    notes = [
        "Generated by the deterministic local planner.",
        f"Blueprint: {kind} · {len(files)} files · entity '{singular}'.",
    ]

    return Blueprint(
        name=project_name,
        description=description,
        kind=kind,
        domain=domain,
        files=files,
        tasks=tasks,
        engine="local-heuristic",
        notes=notes,
    )


def _validate_llm_files(raw_files: Any) -> dict[str, str]:
    if not isinstance(raw_files, list) or not raw_files:
        raise llm.LLMError("Architect returned no files.")
    if len(raw_files) > MAX_GENERATED_FILES:
        raise llm.LLMError(f"Architect returned more than {MAX_GENERATED_FILES} files.")
    files: dict[str, str] = {}
    for entry in raw_files:
        if not isinstance(entry, dict):
            raise llm.LLMError("Architect file entries must be objects.")
        path = normalise_path(str(entry.get("path", "")))
        content = validate_content(str(entry.get("content", "")))
        if not content.strip() and path.split("/")[-1] != "__init__.py":
            raise llm.LLMError(f"Architect returned an empty file: {path}")
        if path in files:
            raise llm.LLMError(f"Duplicate generated path: {path}")
        if path.endswith(".py"):
            from .compatibility import repair_pydantic
            content = repair_pydantic(content)
            try:
                compile(content, path, "exec")
            except SyntaxError as exc:
                raise llm.LLMError(f"Generated Python syntax error in {path}:{exc.lineno}") from None
        files[path] = content
    return files


def build_llm_blueprint(prompt: str, name: str | None) -> Blueprint:
    user = (
        f"Mission: {prompt}\n"
        f"Requested project name: {name or 'choose a concise product name'}\n"
        f"Requested application kind: {_pick_kind(prompt)}.\n"
        "Produce a compact complete runnable project using the runtime versions and dependencies in the system instructions. "
        "Browser code must be plain ES2020 with no build step. Include README.md with commands."
    )
    data = llm.chat_json(SYSTEM_ARCHITECT, user, max_tokens=16000)
    files = _validate_llm_files(data.get("files"))
    if not any(path.lower().endswith(".py") for path in files):
        raise llm.LLMError("Architect output contained no Python source.")
    project_name = str(data.get("name") or name or _title_from_prompt(prompt))[:64].strip()
    description = str(data.get("description") or prompt)[:400]
    kind = str(data.get("kind") or "service")
    if kind not in {"web-app", "service", "cli"}:
        kind = "service"
    if _pick_kind(prompt) == "web-app":
        required = {"api/main.py", "web/index.html", "web/styles.css", "web/app.js"}
        missing = required - files.keys()
        if missing:
            raise llm.LLMError("Web application missing files: " + ", ".join(sorted(missing)))
        kind = "web-app"
    tasks_raw = data.get("tasks")
    tasks: list[dict[str, Any]] = []
    if isinstance(tasks_raw, list):
        for entry in tasks_raw[:12]:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title", "")).strip()[:140]
            if not title:
                continue
            agent = str(entry.get("agent", "architect"))
            if agent not in {"architect", "frontend", "backend", "debugging", "security", "testing"}:
                agent = "architect"
            tasks.append(
                {
                    "title": title,
                    "description": str(entry.get("description", ""))[:400],
                    "agent": agent,
                    "status": "pending",
                }
            )
    if not tasks:
        tasks = build_local_blueprint(prompt, project_name).tasks
    return Blueprint(
        name=project_name or "Untitled Workspace",
        description=description,
        kind=kind,
        domain=_generated_domain(prompt),
        files=files,
        tasks=tasks,
        engine=settings_model_label(),
        notes=[f"Blueprint produced by {settings_model_label()} and validated by NEXUS OS."],
    )


def settings_model_label() -> str:
    from ..config import settings

    return f"llm:{settings.llm_model}"


def plan_project(prompt: str, name: str | None = None) -> Blueprint:
    prompt = (prompt or "").strip()
    if len(prompt) < MIN_PROMPT:
        raise ValidationError(f"Describe the project in at least {MIN_PROMPT} characters.")
    if len(prompt) > MAX_PROMPT:
        raise ValidationError(f"Prompt exceeds {MAX_PROMPT} characters.")
    from ..config import settings

    if not settings.llm_configured:
        return build_local_blueprint(prompt, name)
    try:
        return build_llm_blueprint(prompt, name)
    except (llm.LLMError, ValidationError, KeyError, TypeError, ValueError) as exc:
        fallback = build_local_blueprint(prompt, name)
        fallback.degraded = True
        fallback.error = str(exc)[:300]
        fallback.notes.append("LLM planning failed; the deterministic planner produced this blueprint instead.")
        return fallback
