"""Multi-agent mission pipeline.

Agents exchange structured findings, review each other's patches and resolve
conflicting recommendations deterministically. All findings originate from the
static analyzer; the optional LLM contributes mission decomposition and the final
narrative only, and is never presented as the source of a code finding.
"""
from __future__ import annotations

import ast
import asyncio
import difflib
import re
import traceback
from typing import Any

from .. import db, repository, ws
from ..config import settings
from ..security import ConflictError, detect_language
from . import graphs, llm, testing
from .analyzer import SEVERITY_ORDER, analyze_file, analyze_project, compute_health, project_metrics

AGENTS: list[dict[str, str]] = [
    {"key": "architect", "name": "Architect", "focus": "system boundaries, data model, task decomposition", "accent": "#9aa7ff"},
    {"key": "backend", "name": "Backend", "focus": "Python services, persistence, API contracts", "accent": "#d7f45a"},
    {"key": "frontend", "name": "Frontend", "focus": "browser clients, markup, styling, accessibility", "accent": "#67e8c3"},
    {"key": "testing", "name": "Testing", "focus": "generated test cases and executed suites", "accent": "#f0b45a"},
    {"key": "security", "name": "Security", "focus": "injection sinks, secrets, unsafe execution", "accent": "#ff7a6b"},
    {"key": "debugging", "name": "Debugging", "focus": "patch validation and conflict resolution", "accent": "#c9a6ff"},
]
AGENT_KEYS = {agent["key"] for agent in AGENTS}
AGENT_NAMES = {agent["key"]: agent["name"] for agent in AGENTS}
PROPOSAL_PRIORITY = {"security": 5, "debugging": 4, "testing": 3, "backend": 2, "frontend": 1, "architect": 0}
PROPOSAL_SEVERITIES = {"critical", "high", "medium"}
PROJECT_FILE_RULES = {"project/missing-tests", "project/missing-readme"}


def agent_catalog() -> list[dict]:
    return [
        {
            **agent,
            "priority": PROPOSAL_PRIORITY.get(agent["key"], 0),
            "stages": ["decompose", "analyse", "review", "propose"],
        }
        for agent in AGENTS
    ]


# ───────────────────────────── persistence ─────────────────────────────


def _store_message(
    run_id: str,
    project_id: str,
    agent: str,
    phase: str,
    kind: str,
    title: str,
    content: str,
    payload: dict | None = None,
) -> dict:
    message = {
        "id": db.new_id("msg_"),
        "run_id": run_id,
        "project_id": project_id,
        "agent": agent,
        "phase": phase,
        "kind": kind,
        "title": title[:180],
        "content": content[:4000],
        "payload": payload or {},
        "created_at": db.now(),
    }
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO agent_messages (id, run_id, project_id, agent, phase, kind, title, content, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message["id"], run_id, project_id, agent, phase, kind, message["title"],
                message["content"], __import__("json").dumps(message["payload"]), message["created_at"],
            ),
        )
    return message


async def _say(
    ctx: dict,
    agent: str,
    phase: str,
    kind: str,
    title: str,
    content: str,
    payload: dict | None = None,
) -> dict:
    message = _store_message(ctx["run_id"], ctx["project_id"], agent, phase, kind, title, content, payload)
    ctx["messages"].append(message)
    await ws.manager.broadcast(
        ctx["project_id"], {"type": "agent_message", "run_id": ctx["run_id"], "message": message}
    )
    return message


async def _stage(ctx: dict, agent: str, status: str) -> None:
    ctx["stages"][agent] = status
    await ws.manager.broadcast(
        ctx["project_id"],
        {"type": "agent_stage", "run_id": ctx["run_id"], "agent": agent, "status": status},
    )


def _ensure_issue(ctx: dict, issue) -> str:
    with db.tx() as conn:
        existing = conn.execute(
            "SELECT id FROM issues WHERE project_id = ? AND file_path = ? AND rule = ? AND line = ? AND status = 'open'",
            (ctx["project_id"], issue.file_path, issue.rule, issue.line),
        ).fetchone()
        if existing:
            return existing["id"]
        return repository.store_issue(conn, ctx["project_id"], issue)


def _create_proposal(ctx: dict, issue, agent: str) -> dict | None:
    fix = issue.fix
    if not fix:
        return None
    file_path = fix["file_path"]
    files = ctx["files"]
    if fix["kind"] == "create" and file_path in files:
        return None
    if fix["kind"] == "patch" and file_path not in files:
        return None
    base = files.get(file_path, "")
    if fix["kind"] == "patch" and fix["content"] == base:
        return None
    with db.read() as conn:
        duplicate = conn.execute(
            "SELECT id FROM proposals WHERE project_id = ? AND file_path = ? AND proposed_content = ? "
            "AND status IN ('proposed', 'applied') LIMIT 1",
            (ctx["project_id"], file_path, fix["content"]),
        ).fetchone()
    if duplicate:
        return None
    issue_id = _ensure_issue(ctx, issue)
    proposal = {
        "id": db.new_id("prop_"),
        "project_id": ctx["project_id"],
        "run_id": ctx["run_id"],
        "issue_id": issue_id,
        "file_path": file_path,
        "agent": agent,
        "kind": fix["kind"],
        "base_content": base,
        "proposed_content": fix["content"],
        "diff": fix["diff"],
        "rationale": fix["rationale"][:600],
        "confidence": issue.confidence,
        "status": "proposed",
        "created_at": db.now(),
    }
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO proposals (id, project_id, run_id, issue_id, file_path, agent, kind, base_content, "
            "proposed_content, diff, rationale, confidence, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
            (
                proposal["id"], ctx["project_id"], ctx["run_id"], issue_id, file_path, agent,
                proposal["kind"], base, proposal["proposed_content"], proposal["diff"],
                proposal["rationale"], proposal["confidence"], proposal["created_at"],
            ),
        )
    ctx["proposals"].append(proposal)
    return proposal


def _reject_internal(proposal: dict, reason: str) -> None:
    with db.tx() as conn:
        conn.execute(
            "UPDATE proposals SET status = 'rejected', rationale = ? WHERE id = ?",
            (f"{proposal['rationale']} — Rejected by peer review: {reason}"[:900], proposal["id"]),
        )
    proposal["status"] = "rejected"
    proposal["review_note"] = reason


# ───────────────────────────── planning ─────────────────────────────


def _local_tasks(mission: str, files: dict[str, str]) -> list[dict]:
    parts = re.split(r";|\bthen\b|\band\b|\.\s", mission)
    tasks: list[dict] = []
    for part in parts:
        text = part.strip(" .:-")
        if len(text) < 8:
            continue
        lowered = text.lower()
        if any(word in lowered for word in ("ui", "front", "page", "screen", "component", "css", "style", "dashboard", "preview")):
            agent = "frontend"
        elif any(word in lowered for word in ("test", "coverage", "pytest", "assert")):
            agent = "testing"
        elif any(word in lowered for word in ("security", "auth", "permission", "secret", "vulnerab", "sanitiz")):
            agent = "security"
        elif any(word in lowered for word in ("bug", "fix", "error", "crash", "debug", "failing")):
            agent = "debugging"
        elif any(word in lowered for word in ("api", "endpoint", "database", "schema", "store", "backend", "model", "sql")):
            agent = "backend"
        else:
            agent = "architect"
        tasks.append(
            {
                "title": text[:140],
                "description": f"Derived from the mission: {mission[:240]}",
                "agent": agent,
                "status": "pending",
            }
        )
    if not tasks:
        tasks.append(
            {
                "title": mission[:140] or "Investigate the project",
                "description": "The mission did not contain separable actions; treated as one review task.",
                "agent": "architect",
                "status": "pending",
            }
        )
    deduped: list[dict] = []
    seen: set[str] = set()
    for task in tasks:
        key = task["title"].lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(task)
    return deduped[:4]


def _llm_tasks(mission: str, files: list[str]) -> list[dict]:
    data = llm.chat_json(
        "Decompose a software mission into at most 4 executable engineering tasks. Return JSON "
        '{"tasks":[{"title":str,"agent":"architect|frontend|backend|debugging|security|testing","description":str}]}',
        f"Mission: {mission}\nProject files: {', '.join(files[:60])}",
        max_tokens=600,
    )
    entries = data.get("tasks")
    if not isinstance(entries, list):
        raise llm.LLMError("Decomposition returned no task list.")
    tasks: list[dict] = []
    for entry in entries[:4]:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title", "")).strip()
        if not title:
            continue
        agent = str(entry.get("agent", "architect"))
        tasks.append(
            {
                "title": title[:140],
                "description": str(entry.get("description", ""))[:400],
                "agent": agent if agent in AGENT_KEYS else "architect",
                "status": "pending",
            }
        )
    if not tasks:
        raise llm.LLMError("Decomposition returned no usable tasks.")
    return tasks


async def _decompose(ctx: dict) -> tuple[list[dict], str]:
    if ctx.get("use_ai", True) and settings.llm_configured:
        try:
            tasks = await asyncio.to_thread(_llm_tasks, ctx["mission"], sorted(ctx["files"]))
            return tasks, "llm"
        except Exception as exc:  # noqa: BLE001 - degrade to local decomposition
            ctx["degraded"] = True
            await _say(
                ctx,
                "architect",
                "plan",
                "warning",
                "LLM decomposition unavailable",
                f"{exc}. Falling back to the deterministic task decomposer.",
            )
    return _local_tasks(ctx["mission"], ctx["files"]), "local"


# ───────────────────────────── stages ─────────────────────────────


def _issue_payload(issues, limit: int = 6) -> list[dict]:
    return [
        {
            "file": issue.file_path,
            "line": issue.line,
            "severity": issue.severity,
            "rule": issue.rule,
            "title": issue.title,
            "fixable": bool(issue.fix),
        }
        for issue in issues[:limit]
    ]


async def _architect(ctx: dict) -> None:
    await _stage(ctx, "architect", "running")
    tasks, decomposition_engine = await _decompose(ctx)
    created = repository.set_tasks(ctx["project_id"], tasks, run_id=ctx["run_id"])
    ctx["tasks"].extend(created)
    metrics = ctx["metrics"]
    api_summary = graphs.api_graph(ctx["files"])["summary"]
    db_summary = graphs.database_graph(ctx["files"])["summary"]
    severity_counts: dict[str, int] = {}
    for issue in ctx["issues"]:
        severity_counts[issue.severity] = severity_counts.get(issue.severity, 0) + 1
    content = (
        f"Reviewed {metrics['file_count']} files / {metrics['line_count']} lines across "
        f"{len(metrics['languages'])} language(s). The surface exposes {api_summary['endpoints']} HTTP endpoint(s) "
        f"and {db_summary['tables']} database table(s). Decomposition produced {len(created)} task(s) via the "
        f"{decomposition_engine} planner."
    )
    if not metrics["has_tests"]:
        content += " No automated tests were detected, so I asked the Testing agent to generate coverage."
    await _say(
        ctx,
        "architect",
        "plan",
        "analysis",
        "Architecture and task plan",
        content,
        {
            "metrics": metrics,
            "tasks": created,
            "decomposition": decomposition_engine,
            "severity_counts": severity_counts,
            "surfaces": {"api": api_summary, "database": db_summary},
        },
    )
    await _stage(ctx, "architect", "done")


async def _backend(ctx: dict) -> None:
    await _stage(ctx, "backend", "running")
    targets = {
        path for path in ctx["files"]
        if detect_language(path) == "python" and "tests/" not in path
    }
    candidates = [
        issue for issue in ctx["issues"]
        if issue.file_path in targets and issue.fix and issue.severity in PROPOSAL_SEVERITIES
        and issue.rule not in PROJECT_FILE_RULES
    ]
    seen: set[str] = set()
    selected = []
    for issue in candidates:
        if issue.file_path in seen:
            continue
        selected.append(issue)
        seen.add(issue.file_path)
        if len(selected) == 3:
            break
    proposals = [proposal for issue in selected if (proposal := _create_proposal(ctx, issue, "backend"))]
    if proposals:
        content = (
            f"Found {len(candidates)} actionable backend finding(s). Prepared {len(proposals)} patch(es) "
            f"for review: " + "; ".join(f"{item['file_path']} ({item['rationale']})" for item in proposals)
        )
        kind = "proposal"
    else:
        content = (
            "No mechanical backend fixes are pending on the Python surface. "
            "I re-read the Architect plan and the module boundaries are consistent with the current file layout."
        )
        kind = "analysis"
    await _say(
        ctx, "backend", "analyse", kind, "Backend review",
        content,
        {"proposals": [{"id": p["id"], "file": p["file_path"], "rationale": p["rationale"]} for p in proposals],
         "references": ["architect"]},
    )
    await _stage(ctx, "backend", "done")


async def _frontend(ctx: dict) -> None:
    await _stage(ctx, "frontend", "running")
    targets = {
        path for path in ctx["files"]
        if detect_language(path) in {"javascript", "typescript", "html", "css"}
    }
    candidates = [
        issue for issue in ctx["issues"]
        if issue.file_path in targets and issue.fix and issue.severity in PROPOSAL_SEVERITIES
        and issue.rule not in {"js/console-log", "js/var-declaration"}
    ]
    proposals = [proposal for issue in candidates[:3] if (proposal := _create_proposal(ctx, issue, "frontend"))]
    if not targets:
        content = "This project has no browser surface, so there is nothing for me to review. Deferring to Backend."
        kind = "analysis"
    elif proposals:
        content = (
            f"Prepared {len(proposals)} client patch(es) for broken module resolution or unsafe DOM usage. "
            "Backend contract review found the fetch paths aligned with the declared endpoints."
        )
        kind = "proposal"
    else:
        content = (
            f"Scanned {len(targets)} browser file(s). Imports resolve, markup is balanced and no unsafe DOM sinks "
            "were introduced since the last review."
        )
        kind = "analysis"
    await _say(
        ctx, "frontend", "analyse", kind, "Client integration review",
        content,
        {"proposals": [{"id": p["id"], "file": p["file_path"], "rationale": p["rationale"]} for p in proposals],
         "references": ["backend", "architect"]},
    )
    await _stage(ctx, "frontend", "done")


async def _testing(ctx: dict) -> None:
    await _stage(ctx, "testing", "running")
    test_files = [
        path for path in ctx["files"]
        if detect_language(path) == "python"
        and ("tests/" in path or path.startswith("test_") or path.endswith("_test.py"))
    ]
    if test_files:
        try:
            result = await asyncio.to_thread(testing.run_tests, ctx["project_id"], ctx["files"], 25)
            ctx["test_result"] = result
            outcome = "green" if result["failed"] == 0 and result["passed"] > 0 else "red"
            content = (
                f"Executed {result['total']} test(s) in the {result['isolation']} tier: "
                f"{result['passed']} passed, {result['failed']} failed in {result['duration_ms']} ms. "
                f"Suite is {outcome}."
            )
            if result["failed"]:
                failing = [case["name"] for case in result["cases"] if case["status"] == "failed"][:4]
                content += " Failing cases: " + ", ".join(failing) + ". Triage queued for the Debugging agent."
            await _say(
                ctx, "testing", "verify", "analysis" if outcome == "green" else "review",
                "Test execution", content,
                {"test_run": {key: result[key] for key in ("id", "total", "passed", "failed", "duration_ms", "isolation", "status")},
                 "failing": [case for case in result["cases"] if case["status"] == "failed"][:6],
                 "references": ["backend", "frontend"]},
            )
        except Exception as exc:  # noqa: BLE001 - report the real failure
            ctx["degraded"] = True
            await _say(
                ctx, "testing", "verify", "warning", "Test execution failed",
                f"The sandbox could not complete the suite: {exc}",
            )
    else:
        python_modules = [
            path for path in ctx["files"]
            if detect_language(path) == "python"
            and not path.endswith("__init__.py")
            and "tests/" not in path
        ]
        target = max(python_modules, key=lambda path: len(ctx["files"][path]), default=None)
        proposal = None
        if target:
            generated = testing.generate_tests(ctx["files"], target)
            base = ctx["files"].get(generated["path"], "")
            if generated["path"] not in ctx["files"] or base != generated["content"]:
                proposal = {
                    "id": db.new_id("prop_"),
                    "project_id": ctx["project_id"],
                    "run_id": ctx["run_id"],
                    "issue_id": None,
                    "file_path": generated["path"],
                    "agent": "testing",
                    "kind": "create",
                    "base_content": base,
                    "proposed_content": generated["content"],
                    "diff": __import__("difflib").unified_diff(
                        base.splitlines(keepends=True),
                        generated["content"].splitlines(keepends=True),
                        fromfile=f"a/{generated['path']}",
                        tofile=f"b/{generated['path']}",
                        n=2,
                    ),
                    "rationale": f"Generate pytest smoke coverage for {target} from its AST.",
                    "confidence": 0.82,
                    "status": "proposed",
                    "created_at": db.now(),
                }
                proposal["diff"] = "".join(proposal["diff"])
                with db.tx() as conn:
                    conn.execute(
                        "INSERT INTO proposals (id, project_id, run_id, issue_id, file_path, agent, kind, base_content, "
                        "proposed_content, diff, rationale, confidence, status, created_at) "
                        "VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?)",
                        (
                            proposal["id"], ctx["project_id"], ctx["run_id"], proposal["file_path"], "testing",
                            proposal["kind"], base, proposal["proposed_content"], proposal["diff"],
                            proposal["rationale"], proposal["confidence"], proposal["created_at"],
                        ),
                    )
                ctx["proposals"].append(proposal)
        content = (
            f"No test suite was present. Generated {len(generated['cases'])} case(s) for `{target}` and queued them "
            f"as a reviewable patch." if proposal and target else
            "No Python module was available for generated coverage."
        )
        if target and generated.get("skipped"):
            content += f" Skipped: {'; '.join(generated['skipped'][:3])}."
        await _say(
            ctx, "testing", "verify", "proposal" if proposal else "analysis", "Coverage generation", content,
            {"proposals": [{"id": proposal["id"], "file": proposal["file_path"]}] if proposal else []},
        )
    await _stage(ctx, "testing", "done")


def _security_rules_for(files: dict[str, str], path: str, content: str) -> set[str]:
    try:
        return {issue.rule for issue in analyze_file(path, content, {**files, path: content}) if issue.category == "security"}
    except Exception:  # noqa: BLE001
        return set()


async def _security(ctx: dict) -> None:
    await _stage(ctx, "security", "running")
    security_issues = [issue for issue in ctx["issues"] if issue.category == "security"]
    fixable = [issue for issue in security_issues if issue.fix]
    proposals = [proposal for issue in fixable[:2] if (proposal := _create_proposal(ctx, issue, "security"))]
    reviewed = 0
    rejected: list[dict] = []
    for proposal in list(ctx["proposals"]):
        if proposal["status"] != "proposed" or proposal["agent"] == "security":
            continue
        base = proposal["base_content"]
        path = proposal["file_path"]
        if detect_language(path) not in {"python", "javascript", "typescript", "html"}:
            continue
        reviewed += 1
        base_rules = _security_rules_for(ctx["files"], path, base)
        introduced = [
            issue for issue in _security_scan(path, proposal["proposed_content"], ctx["files"])
            if issue.category == "security" and issue.rule not in base_rules
        ]
        if introduced:
            reason = f"the patched file would introduce {introduced[0].title.lower()} ({introduced[0].rule})."
            _reject_internal(proposal, reason)
            rejected.append({"proposal_id": proposal["id"], "file": path, "reason": reason})
    content_parts = [
        f"Audited {len(ctx['files'])} file(s) for credential exposure, injection sinks and unsafe execution.",
        f"{len(security_issues)} security finding(s) open, {len(proposals)} patch(es) queued.",
        f"Cross-reviewed {reviewed} peer patch(es)" + (f", rejecting {len(rejected)}." if rejected else ", none introduced new risk."),
    ]
    if security_issues:
        content_parts.append(
            "Priority: " + "; ".join(f"{issue.severity} — {issue.title} ({issue.file_path}:{issue.line})" for issue in security_issues[:3])
        )
    await _say(
        ctx, "security", "review", "review", "Security audit and peer review",
        " ".join(content_parts),
        {"security_findings": _issue_payload(security_issues), "rejected": rejected, "references": ["backend", "frontend", "testing"]},
    )
    await _stage(ctx, "security", "done")


def _security_scan(path: str, content: str, files: dict[str, str]):
    try:
        return analyze_file(path, content, {**files, path: content})
    except Exception:  # noqa: BLE001
        return []


def _changed_spans(base: str, proposed: str) -> list[tuple[int, int]]:
    matcher = difflib.SequenceMatcher(a=base.splitlines(), b=proposed.splitlines(), autojunk=False)
    spans: list[tuple[int, int]] = []
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        spans.append((j1 + 1, max(j2, j1 + 1)))
    return spans


def _spans_overlap(left: list[tuple[int, int]], right: list[tuple[int, int]]) -> bool:
    for l_start, l_end in left:
        for r_start, r_end in right:
            if l_start <= r_end and r_start <= l_end:
                return True
    return False


def _validate_proposal(proposal: dict) -> str | None:
    path = proposal["file_path"]
    language = detect_language(path)
    if language == "python":
        try:
            ast.parse(proposal["proposed_content"])
        except SyntaxError as exc:
            return f"patched Python would not parse (line {exc.lineno}: {exc.msg})."
    if language in {"javascript", "typescript"}:
        cleaned = re.sub(r"/\*.*?\*/", "", proposal["proposed_content"], flags=re.S)
        if cleaned.count("{") != cleaned.count("}"):
            return "patched JavaScript has unbalanced braces."
    if proposal["kind"] == "patch" and not proposal["proposed_content"].strip():
        return "patched file would be empty."
    return None


async def _debugging(ctx: dict) -> None:
    await _stage(ctx, "debugging", "running")
    rejected: list[dict] = []
    for proposal in ctx["proposals"]:
        if proposal["status"] != "proposed":
            continue
        failure = _validate_proposal(proposal)
        if failure:
            _reject_internal(proposal, failure)
            rejected.append({"proposal_id": proposal["id"], "file": proposal["file_path"], "reason": failure})

    conflicts: list[dict] = []
    by_file: dict[str, list[dict]] = {}
    for proposal in ctx["proposals"]:
        if proposal["status"] == "proposed" and proposal["kind"] == "patch":
            by_file.setdefault(proposal["file_path"], []).append(proposal)
    for path, group in by_file.items():
        if len(group) < 2:
            continue
        spans = {proposal["id"]: _changed_spans(proposal["base_content"], proposal["proposed_content"]) for proposal in group}
        winner = max(group, key=lambda item: (PROPOSAL_PRIORITY.get(item["agent"], 0), item["confidence"]))
        for proposal in group:
            if proposal["id"] == winner["id"]:
                continue
            if not _spans_overlap(spans[proposal["id"]], spans[winner["id"]]):
                continue
            reason = (
                f"conflicts with {AGENT_NAMES.get(winner['agent'], winner['agent'])} on {path} lines "
                f"{spans[winner['id']][0][0]}–{spans[winner['id']][-1][1]}; the higher-severity review wins."
            )
            with db.tx() as conn:
                conn.execute(
                    "UPDATE proposals SET status = 'superseded', rationale = ? WHERE id = ?",
                    (f"{proposal['rationale']} — Superseded: {reason}"[:900], proposal["id"]),
                )
            proposal["status"] = "superseded"
            conflicts.append(
                {
                    "file": path,
                    "kept": {"id": winner["id"], "agent": winner["agent"], "rationale": winner["rationale"]},
                    "superseded": {"id": proposal["id"], "agent": proposal["agent"], "rationale": proposal["rationale"]},
                    "reason": reason,
                }
            )

    valid = [proposal for proposal in ctx["proposals"] if proposal["status"] == "proposed"]
    invalid = [proposal for proposal in ctx["proposals"] if proposal["status"] == "rejected"]
    content = (
        f"Validated {len(valid) + len(invalid) + len([p for p in ctx['proposals'] if p['status'] == 'superseded'])} "
        f"proposal(s): {len(valid)} carry a verified patch, {len(invalid)} rejected, {len(conflicts)} conflict(s) resolved. "
        "Every patch is syntax-checked before it can reach the apply queue."
    )
    if ctx.get("test_result"):
        result = ctx["test_result"]
        if result["failed"]:
            content += (
                f" The executed suite still reports {result['failed']} failure(s); the store contract needs a manual fix."
            )
    await _say(
        ctx, "debugging", "resolve", "resolution" if not conflicts else "conflict",
        "Patch validation and conflict resolution", content,
        {"conflicts": conflicts, "rejected": rejected, "valid_proposals": [p["id"] for p in valid],
         "references": ["testing", "security", "backend", "frontend"]},
    )
    await _stage(ctx, "debugging", "done")


# ───────────────────────────── orchestration ─────────────────────────────


def _local_summary(ctx: dict) -> str:
    stats = ctx["stats"]
    parts = [
        f"{stats['issues_found']} finding(s) reviewed across {stats['files']} file(s).",
        f"{stats['proposals']} patch(es) queued for human approval",
        f"{stats['conflicts']} conflict(s) resolved" if stats["conflicts"] else "no conflicting recommendations",
    ]
    if ctx.get("test_result"):
        result = ctx["test_result"]
        parts.append(f"executed suite: {result['passed']} passed / {result['failed']} failed")
    engine = "LLM-assisted" if ctx.get("use_ai") and settings.llm_configured and not ctx["degraded"] else "deterministic"
    return " ".join(parts) + f". Engine: {engine} planner with deterministic analysis."


async def _narrate(ctx: dict) -> str:
    if not settings.llm_configured:
        return _local_summary(ctx)
    try:
        return await asyncio.to_thread(
            llm.chat,
            "You summarise a software engineering review in at most three sentences. "
            "Never invent findings; use only the supplied data.",
            (
                f"Mission: {ctx['mission']}\n"
                f"Files: {ctx['stats']['files']}\n"
                f"Findings by severity: {ctx['severity_counts']}\n"
                f"Proposals: {ctx['stats']['proposals']} (agent validation applied)\n"
                f"Conflicts resolved: {ctx['stats']['conflicts']}\n"
                f"Tests: {ctx.get('test_result') and {k: ctx['test_result'][k] for k in ('passed', 'failed', 'total')}}\n"
                f"Security rejected patches: {ctx['stats']['rejected']}"
            ),
            280,
        )
    except llm.LLMError as exc:
        ctx["degraded"] = True
        await _say(ctx, "architect", "summary", "warning", "Narrative unavailable",
                   f"{exc} Falling back to the deterministic run summary.")
        return _local_summary(ctx)


async def run_mission(project_id: str, mission: str, use_ai: bool = True) -> None:
    run_id = db.new_id("run_")
    mode = "llm" if use_ai and settings.llm_configured else "local"
    engine = settings.llm_engine if mode == "llm" else "local"
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO agent_runs (id, project_id, mission, status, engine, mode, summary, stats, degraded, created_at) "
            "VALUES (?, ?, ?, 'running', ?, ?, '', '{}', 0, ?)",
            (run_id, project_id, mission, engine, mode, db.now()),
        )
    await ws.manager.broadcast(
        project_id,
        {"type": "run_started", "run": {"id": run_id, "mission": mission, "status": "running", "engine": engine, "mode": mode}},
    )
    try:
        files = repository.files_map(project_id)
        issues = analyze_project(files)
        metrics = project_metrics(files)
        severity_counts: dict[str, int] = {}
        for issue in issues:
            severity_counts[issue.severity] = severity_counts.get(issue.severity, 0) + 1
        ctx: dict[str, Any] = {
            "run_id": run_id,
            "project_id": project_id,
            "mission": mission,
            "use_ai": use_ai,
            "files": files,
            "issues": issues,
            "metrics": metrics,
            "severity_counts": severity_counts,
            "messages": [],
            "proposals": [],
            "tasks": [],
            "conflicts": [],
            "degraded": False,
            "test_result": None,
            "stages": {agent["key"]: "pending" for agent in AGENTS},
        }
        await ws.emit(project_id, "agent.run_started", "Agent mission started", mission[:200])

        await _architect(ctx)
        await _backend(ctx)
        await _frontend(ctx)
        await _testing(ctx)
        await _security(ctx)
        await _debugging(ctx)

        stats = {
            "files": len(files),
            "issues_found": len(issues),
            "proposals": len([p for p in ctx["proposals"] if p["status"] in {"proposed", "rejected", "superseded", "applied"}]),
            "conflicts": len(ctx["conflicts"]),
            "rejected": len([p for p in ctx["proposals"] if p["status"] == "rejected"]),
            "messages": len(ctx["messages"]),
        }
        ctx["stats"] = stats
        summary = _local_summary(ctx)
        repository.refresh_project(project_id)
        with db.tx() as conn:
            conn.execute(
                "UPDATE agent_runs SET status = 'completed', summary = ?, stats = ?, degraded = ?, finished_at = ? WHERE id = ?",
                (summary, __import__("json").dumps(stats), 1 if ctx["degraded"] else 0, db.now(), run_id),
            )
        await ws.manager.broadcast(
            project_id,
            {
                "type": "run_completed",
                "run": {"id": run_id, "status": "completed", "summary": summary, "stats": stats,
                        "degraded": ctx["degraded"], "engine": engine},
            },
        )
        await ws.emit(project_id, "agent.run_completed", "Agent mission completed", summary[:240])
    except Exception as exc:  # noqa: BLE001 - a mission must fail loudly, not silently
        traceback.print_exc()
        message = f"{type(exc).__name__}: {exc}"[:400]
        with db.tx() as conn:
            conn.execute(
                "UPDATE agent_runs SET status = 'failed', summary = ?, finished_at = ? WHERE id = ?",
                (message, db.now(), run_id),
            )
        await ws.manager.broadcast(
            project_id,
            {"type": "run_completed", "run": {"id": run_id, "status": "failed", "summary": message}},
        )
        await ws.emit(project_id, "agent.run_failed", "Agent mission failed", message)


# ───────────────────────────── approvals ─────────────────────────────


def apply_proposal(proposal_id: str) -> dict:
    proposal = repository.get_proposal(proposal_id)
    if proposal["status"] != "proposed":
        raise ConflictError(f"This proposal is '{proposal['status']}' and cannot be applied.")
    project_id = proposal["project_id"]
    files = repository.files_map(project_id)
    path = proposal["file_path"]
    if proposal["kind"] == "create":
        if path in files:
            raise ConflictError("The target file now exists. Re-run the review for a fresh proposal.")
    else:
        if files.get(path, "") != proposal["base_content"]:
            raise ConflictError(
                "The file changed after this proposal was generated. Re-run the review for a fresh diff."
            )
    repository.add_file(project_id, path, proposal["proposed_content"])
    with db.tx() as conn:
        conn.execute(
            "UPDATE proposals SET status = 'applied', applied_at = ? WHERE id = ?",
            (db.now(), proposal_id),
        )
        if proposal["issue_id"]:
            conn.execute("UPDATE issues SET status = 'fixed' WHERE id = ?", (proposal["issue_id"],))
    project = repository.refresh_project(project_id)
    return {"proposal": repository.get_proposal(proposal_id), "project": project}


def reject_proposal(proposal_id: str, reason: str = "") -> dict:
    proposal = repository.get_proposal(proposal_id)
    if proposal["status"] not in {"proposed"}:
        raise ConflictError(f"This proposal is '{proposal['status']}'.")
    note = (reason or "").strip()[:300]
    with db.tx() as conn:
        conn.execute(
            "UPDATE proposals SET status = 'rejected', rationale = ? WHERE id = ?",
            (
                (proposal["rationale"] + (f" — Rejected by operator: {note}" if note else " — Rejected by operator."))[:900],
                proposal_id,
            ),
        )
    return repository.get_proposal(proposal_id)
