# NEXUS OS — Autonomous AI Engineering Workspace

A single-workspace engineering environment for small Python/JS codebases: dispatch a
team of specialised agents, review their proposals as diffs, repair failing tests,
visualise the architecture, run code in a guarded sandbox, snapshot and export the
result.

Everything in this repository runs locally. There is no account system, no hosted
service, and no telemetry.

---

## What it actually does

| Module | Behaviour |
| --- | --- |
| **Command center** | Workspace health, open findings by severity, recent sessions, quick actions, project creation. |
| **Code studio** | File tree, Monaco editor with diff view, tabs, save/rename/delete, workspace search & replace, project-scoped terminal, live preview pane for web projects. |
| **Agents** | Six agents (Architect, Backend, Frontend, QA, Security, Debugger) run as a real pipeline. Each returns findings and file-level proposals. Proposals are reviewed as unified diffs and applied or rejected individually. |
| **Debugger** | Static analysis over the stored files (AST for Python, pattern rules for JS/TS/HTML/CSS/SQL) with mechanical fixes, test generation and test execution. |
| **Architecture** | Dependency graph (imports, calls, foreign keys, HTTP routes) with layered auto-layout, drag, pan/zoom, direction toggle and a filter. |
| **Delivery** | Task board, snapshots, restore, and ZIP export with a manifest. |
| **Analytics** | Health score, issue distribution, agent throughput, execution status, test pass rate and a 14-day activity chart. |

### The engine is deterministic, not a mock

The planner is a local heuristic engine over real project state. Findings come from
parsing the actual files; proposals carry real line diffs; applying a proposal writes
the real file; generated tests are executed by pytest against a materialised copy of
the project.

An LLM is **optional**. When `NEXUS_LLM_API_KEY` is set, an OpenAI-compatible endpoint
is used to enrich mission summaries and blueprint generation. Requests are server-side
only — the browser never receives the key. Every run records which engine produced it
(`local-heuristic` or `llm:<model>`), and the UI shows that label. With no key the
product is fully functional.

### Execution sandbox — honest description

Runs are executed in one of two tiers, reported by `GET /api/system` and shown in the UI:

1. **`docker`** — one container per run, `--network none`, read-only root, memory and
   CPU caps, no host mounts beyond a temporary work directory. Used automatically when
   a Docker daemon is reachable.
2. **`guarded`** — a CPython subprocess with a startup audit hook that denies network
   access, process creation, `ctypes`, and writes outside the run directory, plus a
   wall-clock timeout, an output cap and an isolated pytest configuration.

The guarded tier is a **defence-in-depth fallback, not a security boundary** against
hostile code — a determined attacker can still consume local resources. Run untrusted
code only in the Docker tier.

---

## Quick start (Windows, Git Bash)

```bash
cd nexus-os

# 1. Backend
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt

# 2. Frontend
cd frontend && npm install && cd ..

# 3. Run both processes
npm run dev            # http://127.0.0.1:5173  (API on :8000)
```

macOS / Linux equivalent:

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
(cd frontend && npm install)
npm run dev
```

`npm run dev` starts uvicorn and Vite together. You can also run them separately:

```bash
cd backend && .venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev
```

First start creates `backend/data/nexus.db` and seeds the **Aurora Notes** sample
project (10 files, one seeded failing test, six open proposals) so every workflow can
be tried immediately. Set `NEXUS_SEED_SAMPLE=false` to skip it.

### Scripts

| Command | Effect |
| --- | --- |
| `npm run dev` | API + Vite dev server together |
| `npm run dev:api` | uvicorn with `--reload` |
| `npm run dev:web` | Vite only |
| `npm run build` | Type-check and production build into `frontend/dist` |
| `npm test` | Backend pytest suite |
| `npm run zip` | Rebuild `NEXUS-OS.zip` deliverable |

With `frontend/dist` present the backend serves the built SPA at
`http://127.0.0.1:8000`, so a single process can host the whole product.

---

## Configuration

Copy `.env.example` to `.env` in `nexus-os/`. The process environment always wins over
the file.

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXUS_LLM_API_KEY` | empty | Enables the optional LLM enrichment. |
| `NEXUS_LLM_BASE_URL` | `https://api.openai.com/v1` | Any OpenAI-compatible gateway. |
| `NEXUS_LLM_MODEL` | `gpt-4o-mini` | Model name sent to that gateway. |
| `NEXUS_LLM_TIMEOUT` | `45` | Seconds. |
| `NEXUS_HOST` / `NEXUS_PORT` | `127.0.0.1` / `8000` | Bind address. |
| `NEXUS_CORS_ORIGINS` | dev origins | Comma-separated allowlist. |
| `NEXUS_DB_PATH` | `backend/data/nexus.db` | SQLite file. |
| `NEXUS_SEED_SAMPLE` | `true` | Seed the sample project on first boot. |
| `NEXUS_SANDBOX` | `auto` | `auto` \| `docker` \| `guarded`. |
| `NEXUS_EXEC_TIMEOUT` | `10` | Wall-clock limit per run. |
| `NEXUS_EXEC_MEMORY_MB` | `256` | Memory cap (enforced by the Docker tier). |

Secrets stay server-side: the API never echoes configuration values, and the client
only reads `/api/system`, which reports booleans and engine names.

---

## Architecture

```
nexus-os/
├── backend/
│   ├── app/
│   │   ├── main.py            app factory, CORS, error handlers, WS, SPA mount
│   │   ├── config.py          env parsing, no third-party deps
│   │   ├── db.py              SQLite connection + schema migration
│   │   ├── repository.py      all SQL, one place
│   │   ├── security.py        path validation, secret redaction
│   │   ├── ws.py              per-project event broadcaster
│   │   ├── routers/           system, projects, files, agents, debug,
│   │   │                      executions, snapshots, analytics
│   │   └── services/
│   │       ├── agents.py      6-agent pipeline + proposal generation
│   │       ├── analyzer.py    AST/pattern analysis, health scoring
│   │       ├── blueprints.py  project scaffolding
│   │       ├── graphs.py      dependency/database/route graphs
│   │       ├── intake.py      prompt → project name/kind extraction
│   │       ├── llm.py         optional OpenAI-compatible client
│   │       ├── sandbox.py     docker tier + guarded subprocess tier
│   │       ├── snapshots.py   snapshot/restore/export
│   │       ├── testing.py     test generation + isolated pytest run
│   │       └── seed.py        deterministic sample project
│   └── tests/test_api.py      end-to-end suite against the real engine
└── frontend/
    └── src/
        ├── pages/             CommandCenter, Studio, Agents, Debugger,
        │                      Architecture, Delivery, Analytics
        ├── components/        AppShell, CommandPalette, CodeEditor, Terminal…
        ├── store/             zustand UI state + workspace context (polling, WS)
        └── lib/               typed API client, formatters
```

Files live in SQLite, not on disk. Every execution, test run and preview materialises
a temporary copy and removes it afterwards, which keeps the workspace reproducible and
snapshots cheap. See [`ARCHITECTURE.md`](./ARCHITECTURE.md) for the data flow diagram.

### API surface

All routes are under `/api`. Interactive docs: `http://127.0.0.1:8000/docs`.

```
GET    /health                          runtime, sandbox tier, LLM state
GET    /system                          capability + configuration report
GET    /projects                        list
POST   /projects                        create (optionally from a blueprint prompt)
GET    /projects/{id}/overview          one payload for the workspace shell
PATCH  /projects/{id}                   rename / describe
DELETE /projects/{id}
POST   /projects/{id}/scan              re-run static analysis
GET    /projects/{id}/tasks             task board
PATCH  /projects/{id}/tasks/{task}      move task status
GET    /projects/{id}/proposals[/{p}]   list / detail with unified diff
POST   /projects/{id}/proposals/{p}/apply
POST   /projects/{id}/proposals/{p}/reject
GET    /projects/{id}/files[/{file}]    tree / content
POST   /projects/{id}/files             create
PATCH  /projects/{id}/files/{file}      save or rename
DELETE /projects/{id}/files/{file}
GET    /projects/{id}/search?q=
POST   /projects/{id}/search-replace
GET    /projects/{id}/raw/{path}         preview asset
GET    /projects/{id}/preview/meta
GET    /agents/catalog
POST   /projects/{id}/agents/runs       dispatch a mission (202)
GET    /projects/{id}/agents/runs[/{r}]
POST   /projects/{id}/execute           run a file or command
GET    /projects/{id}/executions
POST   /projects/{id}/terminal          allow-listed shell
POST   /projects/{id}/tests/generate
POST   /projects/{id}/tests/run
GET    /projects/{id}/tests
GET    /projects/{id}/issues
POST   /projects/{id}/issues/{issue}/dismiss
GET    /projects/{id}/graph             dependency / database / route graphs
GET    /projects/{id}/analytics
GET    /projects/{id}/events
GET    /projects/{id}/snapshots
POST   /projects/{id}/snapshots
POST   /projects/{id}/snapshots/{s}/restore
DELETE /projects/{id}/snapshots/{s}
GET    /projects/{id}/export            ZIP download
WS     /ws/projects/{id}                live run, execution and test events
```

---

## Security posture

- File paths are normalised, rejected on traversal, and never joined to a host path
  outside a run directory.
- Imported/created files are validated for size and extension before storage.
- SQL uses bound parameters everywhere; no string interpolation of user input.
- The API key never leaves the server, is never logged, and is redacted from outputs.
- Generated code is executed only inside the selected sandbox tier with a timeout and
  output cap.
- The terminal accepts an allow-list of read-only commands; anything else returns a
  refusal instead of being passed to a shell.

## Testing

```bash
cd backend
.venv/Scripts/python -m pytest tests -q
```

The suite boots the real FastAPI app against a temporary database and exercises the
whole product: seeding, project generation and execution, file CRUD with traversal
rejection, search/replace, an agent mission, test generation and execution, applying a
proposal that repairs a genuine failing test, snapshot → destroy → restore, ZIP export,
graphs and analytics, terminal scoping, and 404 handling.

Frontend verification is `npm run build` in `frontend/` (strict TypeScript + Vite).

## Known limits

- The guarded sandbox tier is not a hostile-code boundary; Docker is.
- Live state arrives over a WebSocket and is reconciled with a debounced refetch of
  the overview payload; reconnect uses exponential backoff. There is no multi-user
  collaboration layer.
- The LLM path is used for summaries/blueprints only — code proposals always come from
  the deterministic analyzer, so results are reviewable and reproducible.
- The preview pane runs static web projects; server-side languages are executed through
  the sandbox instead of a live server.
