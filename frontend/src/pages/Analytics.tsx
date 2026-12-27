import { useCallback, useEffect, useState } from "react";
import { ActivityStrip, AreaChart, Bars, Donut, Spark, TestStrip } from "../components/charts";
import { Icon } from "../components/icons";
import { Empty, HealthRing, Meter, SectionTitle, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { compact, cx, duration, severityDot, timeAgo } from "../lib/format";
import type { Analytics as AnalyticsData, Severity } from "../lib/types";
import { useWorkspace } from "../store/workspace";

const SEVERITY_ORDER: Severity[] = ["critical", "high", "medium", "low", "info"];

export function Analytics() {
  const { projectId, pulse, overview } = useWorkspace();
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const result = await api.analytics(projectId);
      setData(result);
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load analytics.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load, pulse]);

  if (loading && !data) {
    return (
      <div className="grid h-[60vh] place-items-center">
        <h1 className="sr-only">Analytics</h1>
        <Spinner size={18} />
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="mx-auto max-w-2xl px-4 py-10">
        <h1 className="sr-only">Analytics</h1>
        <Empty
          icon="alert"
          title="Analytics unavailable"
          body={error}
          action={
            <button className="btn btn-xs" onClick={() => void load()}>
              <Icon name="refresh" size={11} /> Retry
            </button>
          }
        />
      </div>
    );
  }

  if (!data) return <h1 className="sr-only">Analytics</h1>;

  const severitySegments = SEVERITY_ORDER.map((level) => ({
    label: level,
    value: data.issues.by_severity[level] ?? 0,
    color: severityDot[level],
  })).filter((segment) => segment.value > 0);

  const languageData = data.metrics.languages.map((entry, index) => ({
    label: entry.language.slice(0, 4),
    value: entry.lines,
    tone: ["#d7f45a", "#9aa7ff", "#6ee7c7", "#f0b45a", "#ff9a72", "#8b93a2", "#5d6470"][index % 7],
  }));

  const taskData = (["done", "running", "pending", "blocked"] as const).map((status) => ({
    label: status.slice(0, 4),
    value: data.tasks.by_status[status] ?? 0,
    tone: status === "done" ? "#d7f45a" : status === "running" ? "#9aa7ff" : status === "pending" ? "#f0b45a" : "#ff6a5f",
  }));

  const latest = data.tests.latest;
  const testSpark = data.tests.history.map((run) => (run.total ? (run.passed / run.total) * 100 : 0));

  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-4">
        <div>
          <p className="label">Engineering signals</p>
          <h1 className="mt-1.5 text-[22px] font-medium tracking-[-0.02em]">Analytics</h1>
          <p className="mt-1 max-w-2xl text-[12.5px] leading-relaxed text-muted">
            Health, quality, execution and delivery telemetry computed from the stored snapshot. Health is a
            weighted deduction from open findings, not a test score.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <p className="label">Updated</p>
            <p className="mt-1 font-mono text-[10.5px] text-muted">{timeAgo(overview?.project.updated_at)}</p>
          </div>
          <button className="btn btn-xs" onClick={() => void load()}>
            <Icon name="refresh" size={11} /> Refresh
          </button>
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="panel flex items-center gap-4 p-4">
          <HealthRing value={data.health} size={54} />
          <div>
            <p className="label">Project health</p>
            <p className="mt-1 font-mono text-[19px] leading-none text-ink">{data.health}/100</p>
            <p className="mt-1 text-[10.5px] text-faint">{data.issues.open} open · {data.issues.fixed} fixed</p>
          </div>
        </div>
        <div className="panel p-4">
          <p className="label">Test pass rate</p>
          <p className="mt-1.5 font-mono text-[24px] leading-none text-ink">
            {data.tests.pass_rate === null ? "—" : `${data.tests.pass_rate}%`}
          </p>
          <p className="mt-1 text-[10.5px] text-faint">
            {latest ? `${latest.passed}/${latest.total} on ${timeAgo(latest.created_at)}` : "suite not executed"}
          </p>
          <div className="mt-2">
            <Meter value={data.tests.pass_rate ?? 0} tone={latest?.failed ? "#ff6a5f" : "#d7f45a"} />
          </div>
          <div className="mt-2">
            <TestStrip history={data.tests.history} />
          </div>
        </div>
        <div className="panel p-4">
          <p className="label">Patches applied</p>
          <p className="mt-1.5 font-mono text-[24px] leading-none text-ink">
            {data.agents.applied}
            <span className="ml-1 text-[12px] text-faint">/ {data.agents.proposals}</span>
          </p>
          <p className="mt-1 text-[10.5px] text-faint">
            {data.agents.runs} missions · {data.agents.degraded} degraded
          </p>
          <div className="mt-2 flex items-center gap-1">
            {Array.from({ length: Math.min(data.agents.proposals, 18) }).map((_, index) => (
              <span
                key={index}
                className="h-4 w-1.5 rounded-[1px]"
                style={{ background: index < data.agents.applied ? "#d7f45a" : "#2a303a" }}
              />
            ))}
            {!data.agents.proposals && <span className="text-[10.5px] text-faint">No proposals yet</span>}
          </div>
        </div>
        <div className="panel p-4">
          <p className="label">Sandbox executions</p>
          <p className="mt-1.5 font-mono text-[24px] leading-none text-ink">{data.execution.total}</p>
          <p className="mt-1 text-[10.5px] text-faint">
            avg {duration(data.execution.avg_duration_ms)} · {data.execution.by_status.error ?? 0} failed
          </p>
          <div className="mt-2 flex flex-wrap gap-1">
            {Object.entries(data.execution.by_status).map(([status, count]) => (
              <span key={status} className="chip border-line-soft">
                {status} {count}
              </span>
            ))}
            {!data.execution.total && <span className="text-[10.5px] text-faint">Nothing executed</span>}
          </div>
        </div>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle
              kicker="Last 14 days"
              title="Workspace activity"
              actions={
                <span className="font-mono text-[9.5px] uppercase tracking-[0.08em] text-faint">
                  {data.activity.reduce((sum, day) => sum + day.count, 0)} events
                </span>
              }
            />
            <div className="mt-3">
              <AreaChart
                values={data.activity.map((day) => day.count)}
                labels={data.activity.map((day) => day.date.slice(5))}
                height={150}
                tone="#d7f45a"
                yLabel="Events per day"
              />
            </div>
            <div className="mt-3 flex items-end justify-between gap-4 border-t border-line-soft pt-3">
              <div className="flex-1">
                <p className="label mb-1.5">Daily cadence</p>
                <ActivityStrip data={data.activity} />
              </div>
              <div className="text-right">
                <p className="label">Snapshots</p>
                <p className="mt-1 font-mono text-[15px] text-ink">{data.snapshots}</p>
              </div>
            </div>
          </section>

          <div className="grid gap-4 md:grid-cols-2">
            <section className="panel p-4">
              <SectionTitle kicker="Composition" title="Lines by language" />
              {languageData.length ? (
                <>
                  <div className="mt-4">
                    <Bars data={languageData} height={120} />
                  </div>
                  <ul className="mt-3 space-y-1.5">
                    {data.metrics.languages.map((entry, index) => (
                      <li key={entry.language} className="flex items-center gap-2 text-[11px]">
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ background: ["#d7f45a", "#9aa7ff", "#6ee7c7", "#f0b45a", "#ff9a72"][index % 5] }}
                        />
                        <span className="capitalize text-muted">{entry.language}</span>
                        <span className="ml-auto font-mono text-[10px] text-faint">
                          {entry.files} files · {compact(entry.lines)} lines
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="mt-4 text-[11.5px] text-faint">No files in this snapshot.</p>
              )}
            </section>

            <section className="panel p-4">
              <SectionTitle kicker="Quality" title="Finding mix" />
              {severitySegments.length ? (
                <div className="mt-4">
                  <Donut segments={severitySegments} centerTop={String(data.issues.open)} centerBottom="open" size={120} thickness={11} />
                </div>
              ) : (
                <p className="mt-4 text-[11.5px] text-faint">No open findings.</p>
              )}
              <div className="mt-3 space-y-1.5 border-t border-line-soft pt-3">
                {Object.entries(data.issues.by_category).slice(0, 5).map(([category, count]) => (
                  <div key={category} className="flex items-center gap-2">
                    <span className="text-[10.5px] capitalize text-muted">{category}</span>
                    <span className="ml-auto font-mono text-[10px] text-faint">{count}</span>
                  </div>
                ))}
                {!Object.keys(data.issues.by_category).length && <p className="text-[10.5px] text-faint">Nothing to categorise.</p>}
              </div>
            </section>
          </div>

          <section className="panel p-4">
            <SectionTitle kicker="Concentration" title="Finding hotspots" />
            {data.issues.hotspots.length ? (
              <div className="mt-2">
                {data.issues.hotspots.map((hotspot) => {
                  const max = Math.max(...data.issues.hotspots.map((item) => item.count), 1);
                  return (
                    <div key={hotspot.path} className="grid grid-cols-[minmax(0,1fr)_90px_28px] items-center gap-2 border-b border-line-soft py-1.5 last:border-0">
                      <span className="truncate font-mono text-[10.5px] text-muted">{hotspot.path || "(project)"}</span>
                      <div className="h-1.5 bg-line">
                        <div className="h-full bg-[#ff9a72]" style={{ width: `${(hotspot.count / max) * 100}%` }} />
                      </div>
                      <span className="text-right font-mono text-[10px] text-faint">{hotspot.count}</span>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="mt-3 text-[11.5px] text-faint">No concentration of findings.</p>
            )}
          </section>
        </div>

        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle kicker="Delivery" title="Task distribution" />
            <div className="mt-3">
              <Bars data={taskData} height={110} />
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-line-soft pt-2.5">
              <span className="text-[11px] text-muted">Completion</span>
              <span className="font-mono text-[11px] text-ink">{data.tasks.completion}%</span>
            </div>
            <div className="mt-1.5">
              <Meter value={data.tasks.completion} tone={data.tasks.completion >= 70 ? "#d7f45a" : "#9aa7ff"} />
            </div>
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Tests" title="Suite velocity" />
            {latest ? (
              <>
                <div className="mt-2 flex items-center justify-between">
                  <span className={cx("font-mono text-[12px]", latest.failed ? "text-danger" : "text-accent")}>
                    {latest.passed}/{latest.total} passing
                  </span>
                  <span className="font-mono text-[10px] text-faint">{duration(latest.duration_ms)}</span>
                </div>
                <div className="mt-3">
                  <Spark values={testSpark.length ? testSpark : [0]} tone={latest.failed ? "#ff6a5f" : "#d7f45a"} height={40} />
                </div>
                <ul className="mt-2 space-y-1">
                  {(latest.cases ?? []).slice(0, 8).map((testCase) => (
                    <li key={testCase.name} className="flex items-center gap-2">
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{ background: testCase.status === "passed" ? "#d7f45a" : testCase.status === "failed" ? "#ff6a5f" : "#5d6470" }}
                      />
                      <span className="truncate font-mono text-[10px] text-muted">{testCase.name.split("::").pop()}</span>
                      <span className="ml-auto font-mono text-[9px] uppercase text-faint">{testCase.status}</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p className="mt-3 text-[11.5px] text-faint">Run the suite from the debugger to populate this panel.</p>
            )}
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Agents" title="Mission outcome" />
            <div className="mt-3 space-y-2">
              {[
                { label: "Completed", value: data.agents.completed, tone: "#d7f45a" },
                { label: "Failed", value: data.agents.failed, tone: "#ff6a5f" },
                { label: "Degraded", value: data.agents.degraded, tone: "#f0b45a" },
                { label: "Proposals", value: data.agents.proposals, tone: "#9aa7ff" },
              ].map((row) => (
                <div key={row.label} className="flex items-center gap-2">
                  <span className="h-1.5 w-1.5 rounded-full" style={{ background: row.tone }} />
                  <span className="text-[11px] text-muted">{row.label}</span>
                  <span className="ml-auto font-mono text-[11px] text-ink">{row.value}</span>
                </div>
              ))}
            </div>
            <p className="mt-3 border-t border-line-soft pt-2 text-[10px] leading-relaxed text-faint">
              Degraded runs mean the optional LLM was unavailable; the deterministic pipeline still completed.
            </p>
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Repository" title="Snapshot facts" />
            <dl className="mt-2 space-y-2 font-mono text-[10.5px]">
              {[
                ["Files", data.metrics.file_count],
                ["Lines", data.metrics.line_count],
                ["Tests", data.metrics.has_tests ? "present" : "missing"],
                ["README", data.metrics.has_readme ? "present" : "missing"],
              ].map(([label, value]) => (
                <div key={String(label)} className="flex items-center justify-between border-b border-line-soft pb-1.5 last:border-0">
                  <dt className="uppercase tracking-[0.08em] text-faint">{label}</dt>
                  <dd className="text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-[10px] leading-relaxed text-faint">
              Data reflects the last scan and persisted runs — not a live filesystem.
            </p>
          </section>
        </div>
      </div>
    </div>
  );
}
