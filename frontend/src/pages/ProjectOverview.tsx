import { motion } from "framer-motion";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Donut, Spark } from "../components/charts";
import { Icon } from "../components/icons";
import { Empty, HealthRing, Meter, Modal, SectionTitle, SeverityBadge, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { agentTone, bytes, clockTime, cx, duration, plural, severityDot, stamp, timeAgo } from "../lib/format";
import type { Severity } from "../lib/types";
import { useWorkspace } from "../store/workspace";

const SEVERITY_ORDER: Severity[] = ["critical", "high", "medium", "low", "info"];

export function ProjectOverview() {
  const { overview, projectId, mutate, pulse } = useWorkspace();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(overview?.project.name ?? "");
  const [description, setDescription] = useState(overview?.project.description ?? "");

  if (!overview) return null;
  const { project, tasks, issues, proposals, runs, messages, test_run, metrics, files, executions } = overview;

  const done = tasks.filter((task) => task.status === "done").length;
  const severityCounts = SEVERITY_ORDER.map((severity) => ({
    label: severity,
    value: issues.filter((issue) => issue.severity === severity).length,
    color: severityDot[severity],
  }));
  const openCritical = issues.filter((issue) => ["critical", "high"].includes(issue.severity)).length;
  const latestRun = runs[0];
  const messageCounts = messages.reduce<Record<string, number>>((acc, message) => {
    acc[message.agent] = (acc[message.agent] ?? 0) + 1;
    return acc;
  }, {});
  const lastByAgent = messages.reduce<Record<string, string>>((acc, message) => {
    if (!acc[message.agent]) acc[message.agent] = message.created_at;
    return acc;
  }, {});
  const executionSpark = executions.slice().reverse().map((execution) => (execution.status === "ok" ? 1 : 0));

  const saveName = async () => {
    const result = await mutate(
      () =>
        api.updateProject(projectId, {
          name: name.trim() || project.name,
          description: description.trim(),
        }),
      "Project updated",
    );
    if (result) setRenaming(false);
  };

  return (
    <div className="mx-auto w-full max-w-[1400px] px-4 py-5 md:px-6">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line pb-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[24px] font-medium tracking-[-0.02em] text-ink">{project.name}</h1>
            {project.is_sample ? <span className="chip border-warn/30 text-warn">sample workspace</span> : null}
            <span className="chip">{project.blueprint}</span>
          </div>
          <p className="mt-1.5 max-w-2xl text-[12.5px] leading-relaxed text-muted">{project.description}</p>
          <div className="mt-2.5 flex flex-wrap items-center gap-3 font-mono text-[10px] uppercase tracking-[0.08em] text-faint">
            <span>created {stamp(project.created_at)}</span>
            <span className="text-faint">/</span>
            <span>{project.engine}</span>
            <span className="text-faint">/</span>
            <span>{plural(files.length, "file")}</span>
            <span className="text-faint">/</span>
            <span>{metrics.line_count} lines</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn btn-ghost" onClick={() => setRenaming(true)}>
            <Icon name="edit" size={12} /> Rename
          </button>
          <button
            className="btn btn-ghost"
            onClick={() => void mutate(() => api.scan(projectId), "Analysis refreshed")}
          >
            <Icon name="refresh" size={12} /> Re-scan
          </button>
          <a className="btn btn-ghost" href={api.exportUrl(projectId)}>
            <Icon name="download" size={12} /> Export
          </a>
          <Link className="btn btn-primary" to={`/p/${projectId}/studio`}>
            <Icon name="code" size={12} /> Open studio
          </Link>
        </div>
      </header>

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <section className="panel relative overflow-hidden p-4 scanlines">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="label">Mission brief</p>
                <p className="mt-2 max-w-2xl text-[13px] leading-relaxed text-ink">{project.prompt || project.description}</p>
              </div>
              <div className="text-right">
                <p className="label">Health</p>
                <div className="mt-1 flex items-center justify-end gap-2">
                  <span className="font-mono text-[24px] leading-none text-ink">{project.health}</span>
                  <HealthRing value={project.health} size={36} />
                </div>
              </div>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-4">
              {[
                { label: "Files", value: metrics.file_count, hint: bytes(files.reduce((sum, file) => sum + file.size, 0)) },
                { label: "Findings", value: issues.length, hint: `${openCritical} high or critical` },
                { label: "Proposals", value: proposals.length, hint: "awaiting review" },
                { label: "Tests", value: test_run ? `${test_run.passed}/${test_run.total}` : "—", hint: test_run ? test_run.status : "not run" },
              ].map((metric) => (
                <div key={metric.label} className="bg-panel px-3 py-2.5">
                  <p className="label">{metric.label}</p>
                  <p className="mt-1 font-mono text-[17px] leading-none text-ink">{metric.value}</p>
                  <p className="mt-1 truncate text-[10px] text-faint">{metric.hint}</p>
                </div>
              ))}
            </div>
          </section>

          <section className="panel p-4">
            <SectionTitle
              kicker="Multi-agent system"
              title="Agent roster"
              actions={
                <Link to={`/p/${projectId}/agents`} className="btn btn-ghost btn-xs">
                  Console <Icon name="arrowRight" size={11} />
                </Link>
              }
            />
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {overview.agents.map((agent) => (
                <div
                  key={agent.key}
                  className="flex items-start gap-2.5 border border-line-soft bg-canvas p-2.5 transition-colors hover:border-line"
                >
                  <span
                    className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center border font-mono text-[9px]"
                    style={{
                      color: agent.accent,
                      borderColor: `${agent.accent}44`,
                      background: `${agent.accent}10`,
                    }}
                  >
                    {agent.name.slice(0, 2).toUpperCase()}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p className="text-[12px] font-medium text-ink">{agent.name}</p>
                      <span className="ml-auto font-mono text-[9px] text-faint">
                        {messageCounts[agent.key] ?? 0} msgs
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-[10.5px] text-muted">{agent.focus}</p>
                    <p className="mt-1 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
                      {lastByAgent[agent.key] ? timeAgo(lastByAgent[agent.key]) : "idle"}
                    </p>
                  </div>
                </div>
              ))}
            </div>
            {latestRun && (
              <div className="mt-3 border border-line bg-canvas p-3">
                <div className="flex items-center gap-2">
                  <StatusBadge status={latestRun.status} />
                  <span className="truncate text-[12px] text-ink">{latestRun.mission}</span>
                  <Link to={`/p/${projectId}/agents`} className="ml-auto font-mono text-[10px] text-faint hover:text-accent">
                    {timeAgo(latestRun.created_at)}
                  </Link>
                </div>
                <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-muted">{latestRun.summary}</p>
              </div>
            )}
          </section>

          <section className="panel p-4">
            <SectionTitle
              kicker="Intelligent debugger"
              title="Priority findings"
              actions={
                <Link to={`/p/${projectId}/debugger`} className="btn btn-ghost btn-xs">
                  Review all <Icon name="arrowRight" size={11} />
                </Link>
              }
            />
            <div className="mt-3 space-y-1.5">
              {issues.slice(0, 4).map((issue) => (
                <Link
                  key={issue.id}
                  to={`/p/${projectId}/debugger?issue=${issue.id}`}
                  className="flex items-start gap-2.5 border border-line-soft bg-canvas p-2.5 transition-colors hover:border-line"
                >
                  <SeverityBadge severity={issue.severity} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12px] text-ink">{issue.title}</p>
                    <p className="mt-0.5 truncate font-mono text-[10px] text-faint">
                      {issue.file_path}:{issue.line} · {issue.rule}
                    </p>
                  </div>
                  <Icon name="chevron" size={12} className="mt-1 text-faint" />
                </Link>
              ))}
              {issues.length === 0 && (
                <Empty icon="shield" title="No open findings" body="Static analysis found nothing to report in this snapshot." />
              )}
            </div>
          </section>
        </div>

        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle kicker="Delivery" title="Task board" />
            <div className="mt-3 flex items-center justify-between">
              <span className="font-mono text-[26px] leading-none text-ink">{project.progress}%</span>
              <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-faint">
                {done}/{tasks.length} complete
              </span>
            </div>
            <div className="mt-2">
              <Meter value={project.progress} tone={project.progress >= 70 ? "#d7f45a" : "#9aa7ff"} height={4} />
            </div>
            <ul className="mt-3 space-y-1.5">
              {tasks.slice(0, 4).map((task) => (
                <li key={task.id} className="flex items-center gap-2 border-b border-line-soft pb-1.5 last:border-0">
                  <span
                    className="h-3 w-3 shrink-0 rounded-full border"
                    style={{
                      borderColor: task.status === "done" ? "#d7f45a" : "#3a4250",
                      background: task.status === "done" ? "#d7f45a" : "transparent",
                    }}
                  />
                  <span className={cx("min-w-0 flex-1 truncate text-[11.5px]", task.status === "done" ? "text-faint line-through" : "text-ink")}>
                    {task.title}
                  </span>
                  <span className="font-mono text-[9px] uppercase tracking-[0.08em] text-faint">{task.agent}</span>
                </li>
              ))}
            </ul>
            <Link to={`/p/${projectId}/delivery`} className="btn btn-ghost btn-xs mt-3 w-full">
              Delivery workspace <Icon name="arrowRight" size={11} />
            </Link>
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Quality" title="Findings by severity" />
            <div className="mt-4">
              <Donut
                segments={severityCounts.filter((segment) => segment.value > 0)}
                centerTop={String(issues.length)}
                centerBottom="open findings"
                size={118}
                thickness={10}
              />
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-line-soft pt-2 font-mono text-[9.5px] uppercase tracking-[0.08em] text-faint">
              <span>{metrics.has_tests ? "tests present" : "no tests"}</span>
              <span>{metrics.has_readme ? "readme present" : "no readme"}</span>
            </div>
          </section>

          <section className="panel p-4">
            <SectionTitle
              kicker="Sandbox"
              title="Latest execution"
              actions={
                <Link to={`/p/${projectId}/studio`} aria-label="Open execution in Studio" className="btn btn-ghost btn-xs">
                  <Icon name="terminal" size={11} />
                </Link>
              }
            />
            {executions.length ? (
              <div className="mt-3 space-y-2">
                <div className="flex items-center gap-2">
                  <StatusBadge status={executions[0].status} />
                  <span className="truncate font-mono text-[10.5px] text-muted">{executions[0].file_path}</span>
                  <span className="ml-auto font-mono text-[10px] text-faint">{duration(executions[0].duration_ms)}</span>
                </div>
                <pre className="max-h-32 overflow-auto border border-line bg-[#080a0d] p-2 font-mono text-[10px] leading-relaxed text-[#a9b3c1]">
                  {(executions[0].stdout || executions[0].stderr || "(no output)").slice(0, 1200)}
                </pre>
                <div className="flex items-center justify-between font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
                  <span>{executions[0].isolation}</span>
                  <span>{clockTime(executions[0].created_at)}</span>
                </div>
                <Spark values={executionSpark.length ? executionSpark : [0, 0]} height={26} />
              </div>
            ) : (
              <Empty icon="terminal" title="Nothing executed yet" body="Run a Python or JavaScript file from the studio to see sandbox output here." />
            )}
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Event stream" title="Recent activity" />
            <ol className="mt-3 space-y-2.5">
              {overview.events.slice(0, 7).map((event, index) => (
                <motion.li
                  key={event.id}
                  initial={{ opacity: 0, x: -4 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: index * 0.02 }}
                  className="relative border-l border-line pl-3"
                >
                  <span className="absolute -left-[3px] top-1 h-[5px] w-[5px] rounded-full bg-[#3a4250]" />
                  <p className="text-[11.5px] text-ink">{event.title}</p>
                  <p className="truncate text-[10.5px] text-muted">{event.detail}</p>
                  <p className="font-mono text-[9px] uppercase tracking-[0.08em] text-faint">{timeAgo(event.created_at)}</p>
                </motion.li>
              ))}
              {overview.events.length === 0 && <p className="text-[11.5px] text-faint">No events recorded.</p>}
            </ol>
            <span className="sr-only">Event pulse {pulse}</span>
          </section>
        </div>
      </div>

      <Modal open={renaming} onClose={() => setRenaming(false)} title="Project details" subtitle="Rename the workspace or refine its description.">
        <div className="space-y-3">
          <label className="block">
            <span className="label">Name</span>
            <input className="input mt-1.5" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
          </label>
          <label className="block">
            <span className="label">Description</span>
            <textarea
              className="textarea mt-1.5"
              rows={3}
              maxLength={600}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setRenaming(false)}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void saveName()}>Save changes</button>
        </div>
      </Modal>
    </div>
  );
}
