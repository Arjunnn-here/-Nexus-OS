import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bars } from "../components/charts";
import { Icon } from "../components/icons";
import { Empty, HealthRing, Meter, SectionTitle, SeverityBadge, Spinner, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { cx, duration, plural, severityDot, timeAgo } from "../lib/format";
import type { Issue, Severity } from "../lib/types";
import { useWorkspace } from "../store/workspace";
import { notify } from "../store/ui";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low", "info"];

export function Debugger() {
  const { overview, projectId, mutate, refresh } = useWorkspace();
  const [params] = useSearchParams();
  const [severity, setSeverity] = useState<Severity | "all">("all");
  const [category, setCategory] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(params.get("issue"));
  const [scanning, setScanning] = useState(false);
  const [repairing, setRepairing] = useState(false);
  const [repairAI, setRepairAI] = useState(false);
  const [repairResult, setRepairResult] = useState<string | null>(null);
  const repair = async (apply: boolean) => {
    if (apply && !window.confirm("Apply a repair only if Docker tests pass? A snapshot will be created.")) return;
    setRepairing(true);
    setRepairResult(null);
    try {
      const result = await api.repair(projectId, repairAI, apply);
      setRepairResult(`${result.status}\nChanged: ${result.changed.join(", ") || "none"}\n${(result.after ?? result.before).output}`);
      await refresh(true);
    } catch (error) {
      setRepairResult(error instanceof Error ? error.message : "Repair failed");
    } finally { setRepairing(false); }
  };
  const [testing, setTesting] = useState(false);
  const [testOutput, setTestOutput] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generateTarget, setGenerateTarget] = useState<string>("");
  const [generateOpen, setGenerateOpen] = useState(false);

  const issues = overview?.issues ?? [];
  const files = overview?.files ?? [];
  const testRun = overview?.test_run ?? null;
  const pythonFiles = files.filter((file) => file.language === "python");

  const categories = useMemo(() => {
    const map = new Map<string, number>();
    for (const issue of issues) map.set(issue.category, (map.get(issue.category) ?? 0) + 1);
    return [...map.entries()].sort((a, b) => b[1] - a[1]);
  }, [issues]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return issues.filter((issue) => {
      if (severity !== "all" && issue.severity !== severity) return false;
      if (category !== "all" && issue.category !== category) return false;
      if (needle && !`${issue.title} ${issue.file_path} ${issue.rule}`.toLowerCase().includes(needle)) return false;
      return true;
    });
  }, [issues, severity, category, query]);

  const selected = issues.find((issue) => issue.id === selectedId) ?? filtered[0] ?? null;
  const severityCounts = SEVERITIES.map((level) => ({ label: level, value: issues.filter((issue) => issue.severity === level).length }));

  const scan = async () => {
    setScanning(true);
    try {
      const result = await api.scan(projectId);
      notify.success("Scan complete", `${result.issues.length} findings · health ${result.health}`);
      await refresh(true);
    } catch (error) {
      notify.error("Scan failed", error instanceof Error ? error.message : undefined);
    } finally {
      setScanning(false);
    }
  };

  const runTests = async () => {
    setTesting(true);
    setTestOutput(null);
    try {
      const result = await api.runTests(projectId);
      setTestOutput(result.test_run.output);
      notify[result.test_run.failed ? "warn" : "success"](
        `Tests ${result.test_run.status}`,
        `${result.test_run.passed}/${result.test_run.total} passed`,
      );
      await refresh(true);
    } catch (error) {
      notify.error("Test run failed", error instanceof Error ? error.message : undefined);
    } finally {
      setTesting(false);
    }
  };

  const generate = async () => {
    if (!generateTarget) return;
    setGenerating(true);
    try {
      const result = await api.generateTests(projectId, generateTarget);
      notify.success("Tests generated", `${result.cases.length} cases · ${result.file.path}`);
      setGenerateOpen(false);
      setGenerateTarget("");
      await refresh(true);
    } catch (error) {
      notify.error("Generation failed", error instanceof Error ? error.message : undefined);
    } finally {
      setGenerating(false);
    }
  };

  const dismiss = async (issue: Issue) => {
    await mutate(() => api.dismissIssue(projectId, issue.id), "Finding dismissed");
  };

  if (!overview) return null;

  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-4">
        <div>
          <p className="label">Intelligent debugger</p>
          <h1 className="mt-1.5 text-[22px] font-medium tracking-[-0.02em]">Findings</h1>
          <p className="mt-1 max-w-2xl text-[12.5px] leading-relaxed text-muted">
            Every finding is produced by deterministic rules with a precise location and a mechanical fix
            where one exists. Fixes remain proposals until a human applies them.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn" onClick={() => void scan()} disabled={scanning}>
            {scanning ? <Spinner size={11} /> : <Icon name="refresh" size={12} />} Re-scan
          </button>
          <button className="btn btn-primary" onClick={() => setGenerateOpen(true)} disabled={!pythonFiles.length}>
            <Icon name="beaker" size={12} /> Generate tests
          </button>
        </div>
      </div>

      <section className="panel mt-4 p-4">
        <SectionTitle kicker="Docker validated" title="Automatic repair" />
        <p className="mt-2 text-[12px] text-muted">Check existing tests and repair compatible Python source. Applying reruns validation and saves a snapshot; tests are not edited.</p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={repairAI} onChange={(event) => setRepairAI(event.target.checked)} disabled={repairing} /> Allow AI repair</label>
          <button className="btn" disabled={repairing} onClick={() => void repair(false)}>Validate repair</button>
          <button className="btn btn-primary" disabled={repairing} onClick={() => void repair(true)}>Validate and apply</button>
          {repairing && <Spinner size={12} />}
        </div>
        {repairResult && <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap text-[11px] text-muted">{repairResult}</pre>}
      </section>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="panel flex items-center gap-3 p-3">
          <HealthRing value={overview.project.health} size={44} />
          <div>
            <p className="label">Health</p>
            <p className="mt-1 text-[12px] text-muted">{issues.length} open findings</p>
          </div>
        </div>
        {[
          {
            label: "Critical & high",
            display: String(issues.filter((issue) => ["critical", "high"].includes(issue.severity)).length),
            ratio: issues.length
              ? (issues.filter((issue) => ["critical", "high"].includes(issue.severity)).length / issues.length) * 100
              : 0,
            tone: "#ff6a5f",
          },
          {
            label: "Patches applied",
            display: String(overview.proposals.filter((proposal) => proposal.status === "applied").length),
            ratio: overview.proposals.length
              ? (overview.proposals.filter((proposal) => proposal.status === "applied").length / overview.proposals.length) * 100
              : 0,
            tone: "#d7f45a",
          },
          {
            label: "Tests",
            display: testRun ? `${testRun.passed}/${testRun.total}` : "—",
            ratio: testRun?.total ? (testRun.passed / testRun.total) * 100 : 0,
            tone: "#9aa7ff",
          },
        ].map((stat) => (
          <div key={stat.label} className="panel p-3">
            <p className="label">{stat.label}</p>
            <p className="mt-1.5 font-mono text-[20px] leading-none" style={{ color: stat.tone }}>
              {stat.display}
            </p>
            <div className="mt-2">
              <Meter value={stat.ratio} tone={stat.tone} />
            </div>
          </div>
        ))}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <section className="panel flex min-h-[560px] flex-col">
          <div className="border-b border-line p-3">
            <div className="flex flex-wrap items-center gap-1.5">
              <button className={cx("chip", severity === "all" && "border-accent/40 text-accent")} onClick={() => setSeverity("all")}>
                all · {issues.length}
              </button>
              {SEVERITIES.map((level) => (
                <button
                  key={level}
                  onClick={() => setSeverity(level)}
                  className={cx("chip", severity === level && "text-ink")}
                  style={severity === level ? { borderColor: `${severityDot[level]}66`, color: severityDot[level] } : undefined}
                >
                  {level} · {issues.filter((issue) => issue.severity === level).length}
                </button>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <button className={cx("chip", category === "all" && "border-accent/40 text-accent")} onClick={() => setCategory("all")}>
                every rule
              </button>
              {categories.map(([name, count]) => (
                <button
                  key={name}
                  className={cx("chip", category === name && "border-violet/50 text-violet")}
                  onClick={() => setCategory(name)}
                >
                  {name} · {count}
                </button>
              ))}
              <div className="ml-auto flex items-center gap-1.5 border border-line bg-canvas px-2 py-1">
                <Icon name="search" size={10} className="text-faint" />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Filter findings"
                  className="w-36 bg-transparent font-mono text-[10.5px] placeholder:text-faint focus:outline-none"
                />
              </div>
            </div>
          </div>

          <div className="scroll-area min-h-0 flex-1">
            {filtered.map((issue) => (
              <button
                key={issue.id}
                onClick={() => setSelectedId(issue.id)}
                className={cx(
                  "flex w-full items-start gap-2.5 border-b border-line-soft px-3 py-2.5 text-left transition-colors",
                  selected?.id === issue.id ? "bg-raised" : "hover:bg-raised/50",
                )}
              >
                <SeverityBadge severity={issue.severity} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[12px] text-ink">{issue.title}</p>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-faint">
                    {issue.file_path}:{issue.line} · {issue.category}
                  </p>
                </div>
                <Icon name="chevron" size={11} className="mt-1 shrink-0 text-faint" />
              </button>
            ))}
            {!filtered.length && (
              <div className="p-4">
                <Empty icon="shield" title="No findings match" body="Adjust the filters, or re-scan after editing the project." />
              </div>
            )}
          </div>
        </section>

        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle kicker="Root cause" title={selected ? selected.title : "Select a finding"} />
            {selected ? (
              <div className="mt-3 space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={selected.severity} />
                  <span className="chip">{selected.category}</span>
                  <span className="chip">{selected.rule}</span>
                  <span className="ml-auto font-mono text-[10px] text-faint">
                    {selected.file_path}:{selected.line}:{selected.column}
                  </span>
                </div>
                <p className="text-[12px] leading-relaxed text-ink">{selected.message}</p>
                <div className="border border-line bg-canvas p-3">
                  <p className="label">Why it happens</p>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-muted">{selected.root_cause}</p>
                </div>
                <div className="border border-accent/20 bg-accent/[0.04] p-3">
                  <p className="label text-accent/80">Recommended action</p>
                  <p className="mt-1.5 text-[11.5px] leading-relaxed text-[#d8e3b8]">{selected.suggestion}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
                    detected {timeAgo(selected.created_at)}
                  </span>
                  <div className="ml-auto flex gap-1.5">
                    <button
                      className="btn btn-xs"
                      onClick={() => {
                        setGenerateTarget(selected.file_path);
                        setGenerateOpen(true);
                      }}
                      disabled={!selected.file_path.endsWith(".py")}
                      title={selected.file_path.endsWith(".py") ? "Generate tests for this module" : "Test generation supports Python only"}
                    >
                      <Icon name="beaker" size={10} /> Test this module
                    </button>
                    <button className="btn btn-ghost btn-xs" onClick={() => void dismiss(selected)}>
                      Dismiss
                    </button>
                  </div>
                </div>
                <div className="border-t border-line-soft pt-3">
                  <p className="label mb-2">Findings by severity</p>
                  <Bars data={severityCounts} height={90} />
                </div>
              </div>
            ) : (
              <Empty icon="bug" title="Nothing selected" body="Choose a finding to inspect its root cause and recommended action." />
            )}
          </section>

          <section className="panel p-4">
            <SectionTitle
              kicker="Sandboxed pytest"
              title="Test suite"
              actions={
                <button className="btn btn-xs" onClick={() => void runTests()} disabled={testing}>
                  {testing ? <Spinner size={10} /> : <Icon name="play" size={10} />} Run tests
                </button>
              }
            />
            {testRun ? (
              <div className="mt-3">
                <div className="flex flex-wrap items-center gap-3">
                  <StatusBadge status={testRun.status} />
                  <span className="font-mono text-[11px] text-muted">
                    {testRun.passed}/{testRun.total} passed · {testRun.failed} failed
                  </span>
                  <span className="ml-auto font-mono text-[10px] text-faint">{duration(testRun.duration_ms)}</span>
                </div>
                <div className="mt-2">
                  <Meter
                    value={testRun.total ? (testRun.passed / testRun.total) * 100 : 0}
                    tone={testRun.failed ? "#ff6a5f" : "#d7f45a"}
                    height={4}
                  />
                </div>
                <ul className="mt-3 max-h-52 space-y-1 overflow-auto">
                  {testRun.cases.map((testCase) => (
                    <li key={testCase.name} className="flex items-center gap-2 border-b border-line-soft py-1 last:border-0">
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{ background: testCase.status === "passed" ? "#d7f45a" : testCase.status === "failed" ? "#ff6a5f" : "#5d6470" }}
                      />
                      <span className="truncate font-mono text-[10.5px] text-muted">{testCase.name}</span>
                      <span className="ml-auto font-mono text-[9px] uppercase tracking-[0.08em] text-faint">{testCase.status}</span>
                    </li>
                  ))}
                  {!testRun.cases.length && (
                    <li className="py-2 font-mono text-[10.5px] text-faint">No individual cases parsed.</li>
                  )}
                </ul>
                <details className="mt-2 border border-line bg-[#080a0d]">
                  <summary className="cursor-pointer px-2.5 py-1.5 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint">
                    Full output
                  </summary>
                  <pre className="max-h-60 overflow-auto whitespace-pre-wrap px-2.5 pb-2 font-mono text-[10px] leading-relaxed text-[#a9b3c1]">
                    {testOutput ?? testRun.output}
                  </pre>
                </details>
              </div>
            ) : (
              <div className="mt-3">
                <Empty
                  icon="beaker"
                  title="No test run yet"
                  body={plural(pythonFiles.length, "Python module") + " available. Generate tests, then execute the suite inside the sandbox."}
                />
              </div>
            )}
          </section>
        </div>
      </div>

      {generateOpen && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4" onMouseDown={(event) => event.target === event.currentTarget && setGenerateOpen(false)}>
          <div className="w-full max-w-md border border-line bg-panel">
            <header className="flex items-center justify-between border-b border-line px-4 py-3">
              <div>
                <h2 className="text-[13px] font-medium">Generate tests</h2>
                <p className="mt-0.5 text-[11px] text-muted">AST-driven smoke tests are written to tests/test_generated_*.py</p>
              </div>
              <button className="btn btn-ghost btn-xs" onClick={() => setGenerateOpen(false)}>
                <Icon name="x" size={11} />
              </button>
            </header>
            <div className="px-4 py-4">
              <label className="block">
                <span className="label">Target module</span>
                <select
                  className="input mt-1.5 font-mono"
                  value={generateTarget}
                  onChange={(event) => setGenerateTarget(event.target.value)}
                >
                  <option value="">Select a Python module…</option>
                  {pythonFiles.map((file) => (
                    <option key={file.id} value={file.path}>
                      {file.path}
                    </option>
                  ))}
                </select>
              </label>
              <p className="mt-2 text-[10.5px] leading-relaxed text-faint">
                Generation reads public functions and builds sample arguments. Each generated case calls the real
                function inside the sandbox; a pass means the call completed without raising.
              </p>
            </div>
            <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
              <button className="btn btn-ghost" onClick={() => setGenerateOpen(false)}>Cancel</button>
              <button className="btn btn-primary" onClick={() => void generate()} disabled={!generateTarget || generating}>
                {generating ? <Spinner size={11} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="beaker" size={11} />}
                Generate
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
