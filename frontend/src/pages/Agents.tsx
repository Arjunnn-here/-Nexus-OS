import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { PatchView } from "../components/CodeEditor";
import { Icon } from "../components/icons";
import { Empty, Modal, SectionTitle, Spinner, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { agentTone, clockTime, cx, timeAgo } from "../lib/format";
import type { AgentMessage, AgentRun, Proposal } from "../lib/types";
import { useWorkspace } from "../store/workspace";
import { notify } from "../store/ui";

const SUGGESTIONS = [
  "Audit the project and repair the failing tests",
  "Harden security: secrets, exception handling and validation",
  "Review architecture and propose the next delivery milestone",
];

export function Agents() {
  const { overview, projectId, refresh, liveMessages, stages, mutate } = useWorkspace();
  const [mission, setMission] = useState("");
  const [useAI, setUseAI] = useState(false);
  const [starting, setStarting] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<{ run: AgentRun; messages: AgentMessage[] } | null>(null);
  const [loadingRun, setLoadingRun] = useState(false);
  const [filter, setFilter] = useState<string>("all");
  const [reviewing, setReviewing] = useState<Proposal | null>(null);
  const [rejecting, setRejecting] = useState<Proposal | null>(null);
  const [reason, setReason] = useState("");
  const [busyProposal, setBusyProposal] = useState<string | null>(null);

  const runs = overview?.runs ?? [];
  const latestRun = runs[0] ?? null;
  const activeRun = selectedRunId ? runs.find((run) => run.id === selectedRunId) ?? runDetail?.run ?? null : latestRun;
  const running = runs.some((run) => run.status === "running");

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void refresh(true), 2600);
    return () => window.clearInterval(timer);
  }, [running, refresh]);

  useEffect(() => {
    if (!selectedRunId) {
      setRunDetail(null);
      return;
    }
    let disposed = false;
    setLoadingRun(true);
    api
      .run(projectId, selectedRunId)
      .then((data) => {
        if (!disposed) setRunDetail(data);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!disposed) setLoadingRun(false);
      });
    return () => {
      disposed = true;
    };
  }, [projectId, selectedRunId, runs.length]);

  const messages = useMemo(() => {
    const source = selectedRunId ? runDetail?.messages ?? [] : [...(overview?.messages ?? []), ...liveMessages];
    const unique = new Map<string, AgentMessage>();
    for (const message of source) unique.set(message.id, message);
    return [...unique.values()]
      .filter((message) => filter === "all" || message.agent === filter)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
  }, [selectedRunId, runDetail, overview?.messages, liveMessages, filter]);

  const proposals = overview?.proposals ?? [];
  const agents = overview?.agents ?? [];

  const stageStatus = (key: string) => {
    if (selectedRunId && activeRun && activeRun.status !== "running") return "done";
    if (stages[key]) return stages[key];
    if (!activeRun) return "pending";
    if (activeRun.status === "completed") return "done";
    const agentMessages = (overview?.messages ?? []).filter((message) => message.run_id === activeRun.id && message.agent === key);
    return agentMessages.length ? "done" : "pending";
  };

  const launch = async () => {
    const text = mission.trim();
    if (text.length < 6) {
      notify.warn("Mission too short", "Describe the objective in at least 6 characters.");
      return;
    }
    setStarting(true);
    setSelectedRunId(null);
    try {
      await api.startRun(projectId, text, useAI);
      notify.success("Mission queued", "The agent pipeline is starting.");
      setMission("");
      await refresh(true);
    } catch (error) {
      notify.error("Mission rejected", error instanceof Error ? error.message : undefined);
    } finally {
      setStarting(false);
    }
  };

  const applyProposal = async (proposal: Proposal) => {
    setBusyProposal(proposal.id);
    const result = await mutate(() => api.applyProposal(projectId, proposal.id), `Patch applied to ${proposal.file_path}`);
    if (result) setReviewing(null);
    setBusyProposal(null);
  };

  const rejectProposal = async () => {
    if (!rejecting) return;
    setBusyProposal(rejecting.id);
    const result = await mutate(() => api.rejectProposal(projectId, rejecting.id, reason), "Patch rejected");
    if (result) {
      setRejecting(null);
      setReason("");
    }
    setBusyProposal(null);
  };

  if (!overview) return null;

  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-4">
        <div>
          <p className="label">Multi-agent orchestration</p>
          <h1 className="mt-1.5 text-[22px] font-medium tracking-[-0.02em]">Agent console</h1>
          <p className="mt-1 max-w-2xl text-[12.5px] leading-relaxed text-muted">
            Six specialists plan, review each other's patches and escalate conflicts. Findings are produced
            by static analysis; agents decide what to propose, never what is true.
          </p>
        </div>
        <div className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.08em] text-faint">
          <span className={cx("h-1.5 w-1.5 rounded-full", running ? "animate-pulse2 bg-violet" : "bg-line")} />
          {running ? "mission running" : "idle"}
          <span className="text-faint">/</span>
          {overview.llm.configured ? overview.llm.model ?? "llm" : "local engine"}
        </div>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle kicker="Mission control" title="Dispatch the pipeline" />
            <label className="mt-3 flex items-center gap-2 text-[12px] text-muted"><input type="checkbox" checked={useAI} onChange={(event) => setUseAI(event.target.checked)} disabled={running || starting} /> AI planning (one model request; local review and summary)</label>
            <textarea
              value={mission}
              onChange={(event) => setMission(event.target.value)}
              rows={3}
              maxLength={2000}
              placeholder="Review the project, fix the failing test and harden credential handling…"
              className="textarea mt-3"
              onKeyDown={(event) => {
                if ((event.metaKey || event.ctrlKey) && event.key === "Enter") void launch();
              }}
            />
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              {SUGGESTIONS.map((suggestion) => (
                <button key={suggestion} className="chip hover:text-ink" onClick={() => setMission(suggestion)}>
                  {suggestion.split(" ").slice(0, 4).join(" ")}
                </button>
              ))}
              <button className="btn btn-primary btn-xs ml-auto" onClick={() => void launch()} disabled={starting || running}>
                {starting ? <Spinner size={10} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="bolt" size={11} />}
                {running ? "Pipeline busy" : "Start mission"}
              </button>
            </div>
          </section>

          <section className="panel p-4">
            <SectionTitle
              kicker="Coordination"
              title="Agent pipeline"
              actions={
                activeRun ? (
                  <span className="font-mono text-[9.5px] uppercase tracking-[0.08em] text-faint">
                    {activeRun.mode === "llm" ? "llm-assisted" : "deterministic"} · {timeAgo(activeRun.created_at)}
                  </span>
                ) : undefined
              }
            />
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {agents.map((agent, index) => {
                const status = stageStatus(agent.key);
                return (
                  <motion.div
                    key={agent.key}
                    initial={{ y: 6 }}
                    animate={{ y: 0 }}
                    transition={{ delay: index * 0.04 }}
                    className={cx(
                      "relative border p-2.5 transition-colors",
                      status === "running"
                        ? "border-violet/40 bg-violet/[0.04]"
                        : status === "done"
                          ? "border-line bg-canvas"
                          : "border-line-soft bg-canvas/60",
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <span
                        className="grid h-5 w-5 place-items-center border font-mono text-[8px]"
                        style={{ color: agent.accent, borderColor: `${agent.accent}44`, background: `${agent.accent}12` }}
                      >
                        {index + 1}
                      </span>
                      <p className="text-[12px] font-medium text-ink">{agent.name}</p>
                      <span className="ml-auto">
                        <StatusBadge status={status} />
                      </span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-[10.5px] leading-relaxed text-muted">{agent.focus}</p>
                    {status === "running" && (
                      <motion.span
                        className="absolute inset-x-0 bottom-0 h-px bg-violet"
                        animate={{ opacity: [0.3, 1, 0.3] }}
                        transition={{ duration: 1.4, repeat: Infinity }}
                      />
                    )}
                  </motion.div>
                );
              })}
            </div>
            {activeRun && (
              <div className="mt-3 border border-line bg-canvas p-3">
                <div className="flex items-center gap-2">
                  <StatusBadge status={activeRun.status} />
                  <p className="truncate text-[12px] text-ink">{activeRun.mission}</p>
                  <span className="ml-auto font-mono text-[9.5px] text-faint">
                    {activeRun.stats?.proposals ?? 0} proposals · {activeRun.stats?.issues_found ?? 0} findings
                  </span>
                </div>
                <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">{activeRun.summary || "Collecting agent reports…"}</p>
              </div>
            )}
          </section>

          <section className="panel flex min-h-[320px] flex-col p-4">
            <SectionTitle
              kicker="Transcript"
              title="Agent messages"
              actions={
                <div className="flex items-center gap-1 overflow-x-auto">
                  <button
                    className={cx("chip", filter === "all" && "border-accent/40 text-accent")}
                    onClick={() => setFilter("all")}
                  >
                    all
                  </button>
                  {agents.map((agent) => (
                    <button
                      key={agent.key}
                      className={cx("chip", filter === agent.key && "text-ink")}
                      style={filter === agent.key ? { borderColor: `${agent.accent}66`, color: agent.accent } : undefined}
                      onClick={() => setFilter(agent.key)}
                    >
                      {agent.name.slice(0, 4)}
                    </button>
                  ))}
                </div>
              }
            />
            <div tabIndex={0} role="region" aria-label="Agent messages" className="mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto pr-1" style={{ maxHeight: 460 }}>
              {loadingRun && (
                <div className="grid place-items-center py-6">
                  <Spinner />
                </div>
              )}
              <AnimatePresence initial={false}>
                {messages.map((message) => {
                  const tone = agentTone[message.agent] ?? "#8b93a2";
                  return (
                    <motion.article
                      key={message.id}
                      initial={{ opacity: 0, y: 4 }}
                      animate={{ opacity: 1, y: 0 }}
                      className="border border-line-soft bg-canvas p-2.5"
                    >
                      <div className="flex items-center gap-2">
                        <span className="h-1.5 w-1.5 rounded-full" style={{ background: tone }} />
                        <span className="font-mono text-[9.5px] uppercase tracking-[0.1em]" style={{ color: tone }}>
                          {message.agent}
                        </span>
                        <span className="chip border-line-soft text-faint">{message.kind}</span>
                        <span className="ml-auto font-mono text-[9px] text-faint">{clockTime(message.created_at)}</span>
                      </div>
                      <p className="mt-1.5 text-[12px] font-medium text-ink">{message.title}</p>
                      <p className="mt-0.5 whitespace-pre-wrap text-[11.5px] leading-relaxed text-muted">{message.content}</p>
                    </motion.article>
                  );
                })}
              </AnimatePresence>
              {!messages.length && !loadingRun && (
                <Empty
                  icon="agents"
                  title="No agent transcript"
                  body="Dispatch a mission to see planning, findings, peer review and conflict resolution stream here in real time."
                />
              )}
            </div>
          </section>
        </div>

        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle
              kicker="Human approval"
              title={`Proposals · ${proposals.length}`}
              actions={<span className="font-mono text-[9px] uppercase tracking-[0.08em] text-faint">diff gated</span>}
            />
            <div className="mt-3 space-y-2">
              {proposals.slice(0, 8).map((proposal) => (
                <div key={proposal.id} className="border border-line bg-canvas p-2.5">
                  <div className="flex items-center gap-2">
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: agentTone[proposal.agent] ?? "#8b93a2" }} />
                    <span className="truncate font-mono text-[10.5px] text-ink">{proposal.file_path}</span>
                    <span className="ml-auto chip border-line">{Math.round(proposal.confidence * 100)}%</span>
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-muted">{proposal.rationale}</p>
                  <div className="mt-2 flex items-center gap-1.5">
                    <button className="btn btn-ghost btn-xs" onClick={() => setReviewing(proposal)}>
                      <Icon name="eye" size={10} /> Diff
                    </button>
                    <button
                      className="btn btn-xs ml-auto"
                      onClick={() => void applyProposal(proposal)}
                      disabled={busyProposal === proposal.id || proposal.status !== "proposed"}
                      title={proposal.status === "proposed" ? "Apply this patch" : `Already ${proposal.status}`}
                    >
                      {busyProposal === proposal.id ? <Spinner size={9} /> : <Icon name="check" size={10} />} Apply
                    </button>
                    <button
                      className="btn btn-xs btn-danger" aria-label={`Reject patch for ${proposal.file_path}`}
                      onClick={() => {
                        setRejecting(proposal);
                        setReason("");
                      }}
                      disabled={busyProposal === proposal.id}
                    >
                      <Icon name="x" size={10} />
                    </button>
                  </div>
                </div>
              ))}
              {!proposals.length && (
                <Empty icon="shield" title="Nothing awaiting review" body="Run a mission or re-scan the project to generate patch proposals with diffs." />
              )}
            </div>
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="History" title="Mission log" />
            <div className="mt-2">
              {runs.map((run) => (
                <button
                  key={run.id}
                  onClick={() => setSelectedRunId(run.id === selectedRunId ? null : run.id)}
                  className={cx(
                    "flex w-full items-start gap-2 border-b border-line-soft py-2 text-left transition-colors last:border-0",
                    run.id === selectedRunId ? "bg-raised/60" : "hover:bg-raised/40",
                  )}
                >
                  <StatusBadge status={run.status} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[11.5px] text-ink">{run.mission}</p>
                    <p className="mt-0.5 truncate text-[10px] text-faint">
                      {timeAgo(run.created_at)} · {run.stats?.proposals ?? 0} proposals
                      {run.degraded ? " · degraded" : ""}
                    </p>
                  </div>
                  <Icon name="chevron" size={11} className="mt-1 text-faint" />
                </button>
              ))}
              {!runs.length && <p className="py-3 text-[11.5px] text-faint">No missions dispatched yet.</p>}
            </div>
          </section>
        </div>
      </div>

      <Modal
        open={reviewing !== null}
        onClose={() => setReviewing(null)}
        title={reviewing ? `Proposed change · ${reviewing.file_path}` : "Proposed change"}
        subtitle={reviewing?.rationale}
        width={1000}
      >
        {reviewing && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-[0.08em] text-faint">
              <span className="chip border-line">{reviewing.kind}</span>
              <span className="chip border-line">{reviewing.agent}</span>
              <span>confidence {Math.round(reviewing.confidence * 100)}%</span>
              <span className="ml-auto">{reviewing.status}</span>
            </div>
            <div className="h-[46vh] min-h-[280px] border border-line">
              {typeof reviewing.diff === "string" ? (
                <PatchView patch={reviewing.diff} />
              ) : (
                <div className="grid h-full place-items-center">
                  <Spinner />
                </div>
              )}
            </div>
            <div className="flex items-center justify-end gap-2">
              <button className="btn btn-ghost" onClick={() => setReviewing(null)}>Close</button>
              <button className="btn btn-danger" onClick={() => { setRejecting(reviewing); setReviewing(null); setReason(""); }}>
                Reject
              </button>
              <button
                className="btn btn-primary"
                onClick={() => void applyProposal(reviewing)}
                disabled={busyProposal === reviewing.id || reviewing.status !== "proposed"}
                title={reviewing.status === "proposed" ? "Apply this patch" : `Already ${reviewing.status}`}
              >
                {busyProposal === reviewing.id ? <Spinner size={11} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="check" size={11} />}
                Apply patch
              </button>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        open={rejecting !== null}
        onClose={() => setRejecting(null)}
        title="Reject proposal"
        subtitle="The reason is recorded in the proposal history so the pipeline can avoid repeating it."
        width={480}
      >
        <textarea
          autoFocus
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          rows={3}
          maxLength={300}
          placeholder="e.g. Rejecting: the patch changes public behaviour."
          className="textarea"
        />
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setRejecting(null)}>Cancel</button>
          <button className="btn btn-danger" onClick={() => void rejectProposal()} disabled={busyProposal !== null}>
            <Icon name="x" size={11} /> Reject proposal
          </button>
        </div>
      </Modal>
    </div>
  );
}
