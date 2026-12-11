# NEXUS OS — Architecture

Two processes, one SQLite file. The browser never talks to the filesystem, the LLM
key never leaves the server, and generated code only ever runs inside the sandbox.

```
┌──────────────────────────────── Browser (React 18 + Vite) ───────────────────────────────┐
│  CommandCenter   Studio (Monaco)   Agents   Debugger   Architecture   Delivery   Analytics │
│         │             │              │         │            │            │           │      │
│         └─────────────┴──────────────┴────┬────┴────────────┴────────────┴───────────┘      │
│                                            │ zustand + workspace context                  │
│                                            │ fetch /api/*        WebSocket /ws/projects/:id│
└────────────────────────────────────────────┼──────────────────────────────────────────────┘
                                             │
┌──────────────────────────────── FastAPI ───┼──────────────────────────────────────────────┐
│  routers: system · projects · files · agents · debug · executions · snapshots · analytics │
│                                             │                                             │
│      ┌──────────────────────────────────────┴──────────────────────────────────┐          │
│      │ services                                                                 │          │
│      │  intake ─ blueprints ─ ─ ─ seed                                          │          │
│      │  analyzer (AST + patterns) ── agents pipeline ── llm (optional, server)   │          │
│      │  graphs (dependency / database / routes)                                 │          │
│      │  testing (generate + isolated pytest)                                    │          │
│      │  snapshots (snapshot / restore / zip)                                    │          │
│      │  sandbox ── docker tier  ── or ── guarded subprocess tier                │          │
│      └──────────────────────────────────────────────────────────────────────────┘          │
│                                     │                                                     │
│                              repository.py (bound SQL) ── SQLite  data/nexus.db           │
└─────────────────────────────────────┼─────────────────────────────────────────────────────┘
                                      │ materialised temp copy per run
                              ┌───────┴────────┐
                              │ run directory  │  → container / audited subprocess → stdout
                              └────────────────┘
```

## Request flow: dispatching a mission

```mermaid
sequenceDiagram
  participant U as Agents page
  participant A as POST /agents/runs
  participant P as agents.pipeline
  participant R as repository (SQLite)
  participant W as WebSocket

  U->>A: { goal, agent ids }
  A-->>U: 202 { run_id }
  A->>P: dispatch in background thread
  loop six stages
    P->>R: read files, issues
    P->>P: analyze + build proposals
    P->>R: persist stage, proposals, findings
    P->>W: run.stage / run.message event
    W-->>U: live progress
  end
  P->>R: mark run completed + summary
  P->>W: run.completed
  U->>W: next poll of /overview reconciles final state
```

## Data model (SQLite)

```
projects ──< files            (path, content, language, size)
         ──< tasks            (status, agent, priority)
         ──< issues           (rule, severity, line, status)
         ──< proposals        (agent, file, diff, status, rationale)
         ──< runs             (goal, engine, status, summary, stages)
         ──< messages         (run transcript)
         ──< executions       (kind, command, status, output, duration)
         ──< test_runs        (status, total/passed/failed, cases JSON)
         ──< snapshots        (label, manifest JSON, payload JSON)
         ──< events           (kind, payload — analytics feed)
```

Files are rows, not host paths. This makes snapshots a JSON manifest, restore a single
transaction, export a deterministic archive, and every execution an isolated copy. The
materialised copy is the only place on disk a run can see, which is what the audit hook
enforces in the guarded tier.

## Frontend state

- `store/ui.ts` — command palette, toasts, panel sizes (zustand).
- `store/workspace.tsx` — one provider per project route: loads `/overview`, exposes
  `mutate()` helpers, reconnects the WebSocket with backoff, polls while a run is
  active, and reconciles events into local state.
- Pages own only their own view state; all persistence goes through the typed client in
  `lib/api.ts` with a consistent error envelope.

## Failure behaviour

| Failure | Behaviour |
| --- | --- |
| Backend unreachable | Shell shows a `offline` state; actions surface the error instead of spinning forever. |
| LLM key present but request fails | Run falls back to the local engine, marks itself degraded, and records the reason. |
| Docker requested but absent | Falls back to the guarded tier and labels it in `/system` and the UI. |
| Execution timeout | Process tree killed, status `timeout`, partial output retained. |
| WebSocket closed | Reconnect with backoff; polling keeps the workspace current meanwhile. |
| Missing project / file | Typed 404 → route-level not-found state, not a blank screen. |
