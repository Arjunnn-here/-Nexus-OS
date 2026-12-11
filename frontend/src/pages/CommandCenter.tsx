import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AppShell } from "../components/AppShell";
import { Icon } from "../components/icons";
import { Empty, HealthRing, Meter, Modal, Spinner } from "../components/ui";
import { api, ApiError, isUnreachable } from "../lib/api";
import { cx, plural, timeAgo } from "../lib/format";
import type { HealthResponse, Project } from "../lib/types";
import { notify } from "../store/ui";

const EXAMPLES = [
  "Build a habit tracker web app with streaks, search and a SQLite API",
  "Create a CLI for expense logging with monthly summaries and tests",
  "A REST service for a bug tracker with severity, status and comments",
];

export function CommandCenter() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Project | null>(null);
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const composerRef = useRef<HTMLTextAreaElement>(null);

  const load = async () => {
    try {
      const [list, status] = await Promise.all([api.listProjects(), api.health()]);
      setProjects(list.projects);
      setHealth(status);
      setOffline(false);
    } catch (caught) {
      const unreachable = isUnreachable(caught);
      setOffline(unreachable);
      if (!unreachable && caught instanceof ApiError) {
        notify.error("Unable to load workspace", caught.detail);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (params.get("new") === "1") {
      setParams({}, { replace: true });
      window.setTimeout(() => composerRef.current?.focus(), 80);
    }
  }, [params, setParams]);

  const generate = async () => {
    if (prompt.trim().length < 8) {
      setError("Describe the project in at least 8 characters.");
      return;
    }
    setBusy(true);
    setError(null);
    setPhase("Planning file tree");
    const phases = [
      "Planning file tree",
      "Generating persistence layer",
      "Writing interface",
      "Running static analysis",
      "Capturing genesis snapshot",
    ];
    let index = 0;
    const ticker = window.setInterval(() => {
      index = Math.min(index + 1, phases.length - 1);
      setPhase(phases[index]);
    }, 900);
    try {
      const result = await api.createProject(prompt.trim(), name.trim() || undefined);
      notify.success("Project generated", `${result.blueprint.files.length} files · ${result.blueprint.engine}`);
      navigate(`/p/${result.project.id}`);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.detail : "Generation failed.");
    } finally {
      window.clearInterval(ticker);
      setBusy(false);
      setPhase("");
    }
  };

  const remove = async (project: Project) => {
    try {
      await api.deleteProject(project.id);
      setPendingDelete(null);
      notify.success("Project deleted", project.name);
      await load();
    } catch (caught) {
      notify.error("Delete failed", caught instanceof ApiError ? caught.detail : undefined);
    }
  };

  const totals = projects.reduce(
    (acc, project) => ({
      files: acc.files + (project.file_count ?? 0),
      issues: acc.issues + (project.issue_count ?? 0),
    }),
    { files: 0, issues: 0 },
  );

  return (
    <AppShell
      right={
        <span className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.1em] text-faint">
          <span className={cx("h-1.5 w-1.5 rounded-full", offline ? "bg-danger" : "bg-accent")} />
          {offline ? "API offline" : "API online"}
        </span>
      }
    >
      <div className="mx-auto w-full max-w-[1320px] px-4 py-6 md:px-7 md:py-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="label">NEXUS OS · WORKSPACE</p>
            <h1 className="mt-2 text-[26px] font-medium tracking-[-0.02em] text-ink md:text-[30px]">
              Command center
            </h1>
            <p className="mt-1.5 max-w-lg text-[13px] leading-relaxed text-muted">
              Describe a system, then coordinate six specialist agents across generation, review,
              sandboxed execution and release.
            </p>
          </div>
          <dl className="flex items-center gap-5">
            {[
              { label: "Projects", value: projects.length },
              { label: "Files", value: totals.files },
              { label: "Open findings", value: totals.issues },
            ].map((stat) => (
              <div key={stat.label}>
                <dt className="label">{stat.label}</dt>
                <dd className="stat mt-1.5">{String(stat.value).padStart(2, "0")}</dd>
              </div>
            ))}
          </dl>
        </div>

        <div className="mt-7 grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <section className="panel relative overflow-hidden p-4 md:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-5 w-5 place-items-center border border-accent/30 bg-accent/10 text-accent">
                <Icon name="wand" size={11} />
              </span>
              <h2 className="text-[12px] font-medium uppercase tracking-[0.14em] text-muted">New mission</h2>
              <span className="ml-auto font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint">
                {health?.engine ?? "local-heuristic"}
              </span>
            </div>

            <label className="mt-4 block">
              <span className="label">Project brief</span>
              <textarea
                ref={composerRef}
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                onKeyDown={(event) => {
                  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") void generate();
                }}
                rows={5}
                maxLength={2000}
                placeholder="Build a project tracker with SQLite persistence, a FastAPI surface and a dependency-light web client…"
                className="textarea mt-1.5 min-h-[118px] text-[13px]"
                aria-describedby="composer-hint"
              />
            </label>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  onClick={() => setPrompt(example)}
                  className="chip border-line text-faint transition-colors hover:border-[#333a46] hover:text-ink"
                  title={example}
                >
                  <Icon name="spark" size={9} />
                  {example.split(" ").slice(0, 3).join(" ")}
                </button>
              ))}
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_auto]">
              <label className="block">
                <span className="label">Project name · optional</span>
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={64}
                  placeholder="Derived from the brief"
                  className="input mt-1.5"
                />
              </label>
              <button
                onClick={() => void generate()}
                disabled={busy}
                className="btn btn-primary h-[34px] self-end px-4"
              >
                {busy ? <Spinner size={12} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="bolt" size={13} />}
                {busy ? "Generating" : "Generate project"}
              </button>
            </div>

            <AnimatePresence>
              {(busy || error) && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  className="overflow-hidden"
                >
                  {busy ? (
                    <div className="mt-3 flex items-center gap-2 border border-line bg-canvas px-2.5 py-2">
                      <span className="relative h-1 w-16 overflow-hidden rounded-full bg-line">
                        <span className="absolute inset-y-0 w-1/2 animate-sweep bg-accent" />
                      </span>
                      <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-muted">{phase}…</span>
                    </div>
                  ) : (
                    <p className="mt-3 border border-danger/30 bg-danger/10 px-2.5 py-2 text-[11.5px] text-danger" role="alert">
                      {error}
                    </p>
                  )}
                </motion.div>
              )}
            </AnimatePresence>

            <p id="composer-hint" className="mt-3 text-[11px] leading-relaxed text-faint">
              The local planner writes runnable Python, SQLite persistence, pytest coverage and a browser
              client. {health?.llm.configured ? `LLM assist is enabled (${health.llm.model ?? "configured model"}).` : "No LLM key configured, so planning and analysis use the deterministic engine."}
            </p>
          </section>

          <section className="panel flex flex-col p-4 md:p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-[12px] font-medium uppercase tracking-[0.14em] text-muted">Runtime</h2>
              <span className="chip border-line">{health?.version ?? "—"}</span>
            </div>
            <div className="mt-3 space-y-3">
              <div className="border border-line bg-canvas p-3">
                <div className="flex items-center gap-2">
                  <Icon name="shield" size={13} className="text-accent" />
                  <p className="text-[12px] font-medium">Execution isolation</p>
                  <span
                    className={cx(
                      "ml-auto chip",
                      health?.sandbox.tier === "docker" ? "border-accent/40 text-accent" : "border-warn/40 text-warn",
                    )}
                  >
                    {health?.sandbox.tier ?? "unknown"}
                  </span>
                </div>
                <p className="mt-2 font-mono text-[10.5px] leading-relaxed text-muted">
                  {health?.sandbox.isolation_label ?? "Probing runtime…"}
                </p>
                {health?.sandbox.caveats.map((caveat) => (
                  <p key={caveat} className="mt-2 border-t border-line-soft pt-2 text-[10.5px] leading-relaxed text-faint">
                    {caveat}
                  </p>
                ))}
              </div>
              <div className="border border-line bg-canvas p-3">
                <div className="flex items-center gap-2">
                  <Icon name="cpu" size={13} className="text-violet" />
                  <p className="text-[12px] font-medium">Intelligence</p>
                  <span className="ml-auto chip border-line">{health?.llm.configured ? "LLM" : "heuristic"}</span>
                </div>
                <p className="mt-2 text-[11px] leading-relaxed text-muted">
                  {health?.llm.configured
                    ? `Planning and narrative use ${health.llm.model ?? "the configured model"}. Findings still come from static analysis.`
                    : "Deterministic planner plus AST analysis. No findings are invented, and the UI labels this mode."}
                </p>
              </div>
            </div>
            <div className="mt-auto flex items-center justify-between border-t border-line-soft pt-3 text-[10.5px] text-faint">
              <span className="font-mono uppercase tracking-[0.1em]">
                {health?.counts.projects ?? 0} projects · {health?.counts.files ?? 0} files
              </span>
              <button onClick={() => void load()} className="btn btn-ghost btn-xs">
                <Icon name="refresh" size={11} /> Refresh
              </button>
            </div>
          </section>
        </div>

        <div className="mt-8 flex items-end justify-between">
          <div>
            <p className="label">Workspace index</p>
            <h2 className="mt-1 text-[16px] font-medium">Projects</h2>
          </div>
          {loading && <Spinner />}
        </div>

        {!loading && projects.length === 0 ? (
          <div className="mt-4">
            <Empty
              icon="layers"
              title={offline ? "Backend not reachable" : "No projects yet"}
              body={
                offline
                  ? "Start the FastAPI service with `uvicorn app.main:app --port 8000` inside nexus-os/backend, then refresh."
                  : "Write a brief above and generate the first workspace. The sample project is seeded automatically when available."
              }
            />
          </div>
        ) : (
          <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {projects.map((project, index) => {
              const tasks = project.task_summary ?? {};
              const done = tasks.done ?? 0;
              const totalTasks = Object.values(tasks).reduce((sum, value) => sum + value, 0);
              return (
                <motion.article
                  key={project.id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: index * 0.03, duration: 0.3 }}
                  className="group panel relative flex flex-col p-4 transition-colors hover:border-[#333a46]"
                >
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <Link
                          to={`/p/${project.id}`}
                          className="truncate text-[14px] font-medium text-ink hover:text-accent"
                        >
                          {project.name}
                        </Link>
                        {project.is_sample ? (
                          <span className="chip border-warn/30 text-warn">sample</span>
                        ) : null}
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-muted">
                        {project.description || project.prompt}
                      </p>
                    </div>
                    <HealthRing value={project.health} size={38} />
                  </div>

                  <div className="mt-4 grid grid-cols-3 gap-2 border-y border-line-soft py-2.5 font-mono text-[10px] uppercase tracking-[0.08em] text-faint">
                    <span>
                      <span className="block text-[13px] normal-case tracking-normal text-ink">{project.file_count ?? 0}</span>
                      files
                    </span>
                    <span>
                      <span className="block text-[13px] normal-case tracking-normal text-ink">{project.issue_count ?? 0}</span>
                      findings
                    </span>
                    <span>
                      <span className="block text-[13px] normal-case tracking-normal text-ink">{project.blueprint}</span>
                      type
                    </span>
                  </div>

                  <div className="mt-3">
                    <div className="mb-1.5 flex items-center justify-between text-[10.5px] text-muted">
                      <span>Delivery</span>
                      <span className="font-mono text-faint">
                        {done}/{totalTasks || 0} tasks
                      </span>
                    </div>
                    <Meter value={project.progress} tone={project.progress >= 70 ? "#d7f45a" : "#9aa7ff"} />
                  </div>

                  <div className="mt-3 flex items-center gap-2">
                    <span className="font-mono text-[10px] text-faint">{timeAgo(project.updated_at)}</span>
                    <div className="ml-auto flex items-center gap-1">
                      <Link to={`/p/${project.id}/studio`} className="btn btn-ghost btn-xs" title="Open code studio">
                        <Icon name="code" size={11} />
                      </Link>
                      <button
                        onClick={() => setPendingDelete(project)}
                        className="btn btn-ghost btn-xs hover:text-danger"
                        title="Delete project"
                        aria-label={`Delete ${project.name}`}
                      >
                        <Icon name="trash" size={11} />
                      </button>
                      <Link to={`/p/${project.id}`} className="btn btn-xs">
                        Open <Icon name="arrowRight" size={11} />
                      </Link>
                    </div>
                  </div>
                </motion.article>
              );
            })}
          </div>
        )}

        <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 font-mono text-[10px] uppercase tracking-[0.1em] text-faint">
          <span>{plural(projects.length, "project")} · persisted in SQLite</span>
          <span>NEXUS OS · autonomous engineering workspace</span>
        </div>
      </div>

      <Modal
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete project"
        subtitle="This removes the project, its files, snapshots, findings and execution history. It cannot be undone."
        width={460}
      >
        <p className="text-[12.5px] text-muted">
          Delete <span className="text-ink">{pendingDelete?.name}</span> and all of its data?
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setPendingDelete(null)}>
            Cancel
          </button>
          <button
            className="btn btn-danger"
            onClick={() => pendingDelete && void remove(pendingDelete)}
          >
            <Icon name="trash" size={12} /> Delete project
          </button>
        </div>
      </Modal>
    </AppShell>
  );
}
