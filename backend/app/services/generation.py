import json
import time

from . import llm



def _agent_call(system, user, max_tokens):
    for attempt in range(3):
        try:
            return llm.chat_json(
                system, user, max_tokens=max_tokens
            )
        except llm.LLMError as exc:
            message = str(exc).lower()

            if "429" not in message or attempt == 2:
                raise

            delay = 65 * (attempt + 1)
            print(
                f"[NEXUS] Rate limit reached. Retrying in {delay}s",
                flush=True
            )
            time.sleep(delay)


def generate_project(mission):
    print("[NEXUS] Architect Agent: Planning", flush=True)

    plan = _agent_call(
        """You are the NEXUS OS Architect Agent.
        Design a complete application.
        Return JSON with name, description, kind,
        features, api_contract, data_model, tasks.
        For web apps use FastAPI, SQLite and plain JavaScript.
        Use api/main.py, core/, web/ and tests/.
        Allowed task agents: architect, backend, frontend,
        testing, security, debugging.""",
        mission,
        max_tokens=1500
    )

    kind = str(plan.get("kind", "")).lower().strip()
    kind = kind.replace("_", "-").replace(" ", "-")

    if "web" in mission.lower() or "website" in mission.lower():
        kind = "web-app"
    elif kind not in {"web-app", "service", "cli"}:
        kind = "service"

    plan["kind"] = kind
    print(f"[NEXUS] Application type: {kind}", flush=True)

    context = json.dumps(plan, ensure_ascii=False)

    print("[NEXUS] Backend Agent: Implementing", flush=True)

    backend = _agent_call(
        """You are the Backend Agent.
        Implement the architecture and business logic.
        Keep the backend compact.
        Prefer two or three Python modules.
        Use sqlite3 instead of an external ORM.
        Avoid unnecessary comments and boilerplate.
        Return complete, correctly escaped JSON.
        Never truncate a file or the JSON response.
        Return JSON: {"files":[{"path":"...","content":"..."}]}.
        Use api/main.py with FastAPI app for web projects.
        Include core modules and requirements.txt.
        Use Python standard library, FastAPI and httpx only
        for application dependencies where possible.
        Serve web/index.html and its assets for web apps.
        Implement all planned API contracts.
        Use relative paths. No secrets or placeholders.
        Do not generate frontend or test files.""",
        mission + "\nArchitecture:\n" + context,
        max_tokens=5000
    )

    backend_files = backend.get("files", [])

    if not isinstance(backend_files, list) or not backend_files:
        raise llm.LLMError("Backend Agent returned no files.")

    frontend_files = []

    if plan.get("kind") == "web-app":
        print("[NEXUS] Frontend Agent: Building UI", flush=True)

        frontend = _agent_call(
            """You are the Frontend Agent.
            Build a polished, responsive and functional UI.
            Keep the implementation compact.
            Avoid unnecessary libraries and verbose comments.
            Return complete and correctly escaped JSON.
            Return JSON: {"files":[{"path":"...","content":"..."}]}.
            Generate web/index.html, web/styles.css and web/app.js.
            Use plain HTML, CSS and JavaScript.
            Match the actual backend endpoints and schemas.
            Implement loading, empty and error states.
            Use relative API URLs.
            No fake buttons, external CDNs or placeholders.""",
            mission + "\nArchitecture:\n" + context
            + "\nBackend:\n" + json.dumps(backend_files),
            max_tokens=5000
        )

        frontend_files = frontend.get("files", [])

        if not isinstance(frontend_files, list) or not frontend_files:
            raise llm.LLMError("Frontend Agent returned no files.")

    print("[NEXUS] Testing Agent: Writing tests", flush=True)

    testing = _agent_call(
        """You are the Testing Agent.
        Return JSON: {"files":[{"path":"...","content":"..."}]}.
        Generate a concise README.md and meaningful pytest tests in tests/.
        Keep the response compact and valid JSON.
        Test the actual business logic and API contracts.
        Include positive and negative test cases.
        Do not use external network services.
        Do not modify existing implementation files.
        Document accurate installation and startup commands.
        Never claim tests have passed without execution.""",
        mission + "\nArchitecture:\n" + context
        + "\nImplementation:\n"
        + json.dumps(backend_files + frontend_files),
        max_tokens=3000
    )

    test_files = testing.get("files", [])

    if not isinstance(test_files, list) or not test_files:
        raise llm.LLMError("Testing Agent returned no files.")

    files = backend_files + frontend_files + test_files

    paths = [entry.get("path") for entry in files]

    if len(paths) != len(set(paths)):
        duplicates = sorted({
            path for path in paths if paths.count(path) > 1
        })
        raise llm.LLMError(
            "Duplicate files: " + ", ".join(duplicates)
        )

    required = {"README.md"}

    if plan.get("kind") == "web-app":
        required.update({
            "api/main.py",
            "web/index.html",
            "web/styles.css",
            "web/app.js",
            "requirements.txt"
        })

    missing = required - set(paths)

    if missing:
        raise llm.LLMError(
            "Missing required files: " + ", ".join(sorted(missing))
        )

    if not any(
        path.startswith("tests/") and path.endswith(".py")
        for path in paths
    ):
        raise llm.LLMError("Testing Agent returned no Python tests.")

    print("[NEXUS] Generation completed", flush=True)

    return {
        "name": plan.get("name", "Nexus Application"),
        "description": plan.get("description", ""),
        "kind": plan.get("kind", "service"),
        "tasks": plan.get("tasks", []),
        "files": files
    }
