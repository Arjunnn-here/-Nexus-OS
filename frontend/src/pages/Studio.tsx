import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CodeEditor } from "../components/CodeEditor";
import { FileTree } from "../components/FileTree";
import { Icon } from "../components/icons";
import { PreviewPane } from "../components/PreviewPane";
import { Terminal } from "../components/Terminal";
import { Empty, Modal, SeverityBadge, Spinner, StatusBadge } from "../components/ui";
import { api } from "../lib/api";
import { cx, duration, fileIcon, plural, timeAgo } from "../lib/format";
import type { Execution, FileRow, Issue, ProjectFile } from "../lib/types";
import { useWorkspace } from "../store/workspace";
import { notify } from "../store/ui";

type Tab = {
  id: string;
  path: string;
  language: string;
  content: string;
  saved: string;
};

type Dock = "terminal" | "output" | "problems";

function DragHandle({
  axis,
  onDelta,
  className,
}: {
  axis: "x" | "y";
  onDelta: (delta: number) => void;
  className?: string;
}) {
  const last = useRef(0);
  return (
    <div
      role="separator"
      aria-orientation={axis === "x" ? "vertical" : "horizontal"}
      className={cx(
        "group relative z-10 shrink-0 bg-line-soft transition-colors hover:bg-accent/40",
        axis === "x" ? "w-[3px] cursor-col-resize" : "h-[3px] cursor-row-resize",
        className,
      )}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        last.current = axis === "x" ? event.clientX : event.clientY;
      }}
      onPointerMove={(event) => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
        const current = axis === "x" ? event.clientX : event.clientY;
        onDelta(current - last.current);
        last.current = current;
      }}
      onPointerUp={(event) => event.currentTarget.releasePointerCapture(event.pointerId)}
    >
      <span
        className={cx(
          "absolute bg-[#333a46] opacity-0 transition-opacity group-hover:opacity-100",
          axis === "x" ? "inset-y-1/3 left-[1px] w-px" : "inset-x-1/3 top-[1px] h-px",
        )}
      />
    </div>
  );
}

export function Studio() {
  const { overview, projectId, refresh, pulse } = useWorkspace();
  const files = overview?.files ?? [];
  const [tabs, setTabs] = useState<Tab[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [treeWidth, setTreeWidth] = useState(228);
  const [dockHeight, setDockHeight] = useState(210);
  const [dock, setDock] = useState<Dock>("terminal");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewWidth, setPreviewWidth] = useState(420);
  const [loadingFile, setLoadingFile] = useState(false);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newPath, setNewPath] = useState("app/");
  const [renameTarget, setRenameTarget] = useState<FileRow | null>(null);
  const [renamePath, setRenamePath] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<FileRow | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<{ file_id: string; path: string; line: number; text: string }[]>([]);
  const [replaceTerm, setReplaceTerm] = useState("");
  const [replacing, setReplacing] = useState(false);

  const active = tabs.find((tab) => tab.id === activeId) ?? null;
  const dirty = active ? active.content !== active.saved : false;

  const openFile = useCallback(async (row: FileRow) => {
    setTabs((current) => {
      if (current.some((tab) => tab.id === row.id)) {
        setActiveId(row.id);
        return current;
      }
      return current;
    });
    const existing = tabs.find((tab) => tab.id === row.id);
    if (existing) {
      setActiveId(row.id);
      return;
    }
    setLoadingFile(true);
    try {
      const { file } = await api.file(projectId, row.id);
      setTabs((current) =>
        current.some((tab) => tab.id === file.id)
          ? current
          : [...current, { id: file.id, path: file.path, language: file.language, content: file.content, saved: file.content }],
      );
      setActiveId(file.id);
    } catch (error) {
      notify.error("Unable to open file", error instanceof Error ? error.message : undefined);
    } finally {
      setLoadingFile(false);
    }
  }, [projectId, tabs]);

  useEffect(() => {
    if (!activeId && tabs.length === 0 && files.length > 0) {
      const preferred =
        files.find((file) => file.path === "app/store.py") ??
        files.find((file) => file.language === "python") ??
        files[0];
      void openFile(preferred);
    }
  }, [activeId, files, openFile, tabs.length]);

  const closeTab = (id: string, force = false) => {
    const tab = tabs.find((item) => item.id === id);
    if (!tab) return;
    if (!force && tab.content !== tab.saved) {
      if (!window.confirm(`Discard unsaved changes in ${tab.path}?`)) return;
    }
    setTabs((current) => {
      const next = current.filter((item) => item.id !== id);
      if (activeId === id) setActiveId(next[next.length - 1]?.id ?? null);
      return next;
    });
  };

  const save = useCallback(async () => {
    if (!active || !dirty || saving) return;
    setSaving(true);
    try {
      const result = await api.updateFile(projectId, active.id, { content: active.content });
      setTabs((current) =>
        current.map((tab) =>
          tab.id === active.id ? { ...tab, saved: result.file.content, path: result.file.path, language: result.file.language } : tab,
        ),
      );
      notify.success("File saved", active.path);
      await refresh(true);
    } catch (error) {
      notify.error("Save failed", error instanceof Error ? error.message : undefined);
    } finally {
      setSaving(false);
    }
  }, [active, dirty, projectId, refresh, saving]);

  const run = useCallback(async () => {
    if (!active || running) return;
    setRunning(true);
    setDock("output");
    try {
      const result = await api.execute(projectId, active.path);
      setExecution(result.execution);
      if (result.execution.status === "ok") notify.success("Executed", `${active.path} · ${duration(result.execution.duration_ms)}`);
      else notify.warn(`Execution ${result.execution.status}`, result.execution.blocked_reason || `${active.path} exited ${result.execution.exit_code}`);
      await refresh(true);
    } catch (error) {
      notify.error("Execution failed", error instanceof Error ? error.message : undefined);
    } finally {
      setRunning(false);
    }
  }, [active, projectId, refresh, running]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      if (mod && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void save();
      }
      if (mod && event.key === "Enter") {
        event.preventDefault();
        void run();
      }
      if (mod && event.shiftKey && event.key.toLowerCase() === "f") {
        event.preventDefault();
        setSearchOpen(true);
      }
      if (event.key === "Escape" && searchOpen) setSearchOpen(false);
    };
    // Capture phase: Monaco consumes Ctrl+S while the editor has focus, so the
    // shortcut only works if we intercept it before the editor sees it.
    window.addEventListener("keydown", handler, true);
    return () => window.removeEventListener("keydown", handler, true);
  }, [save, run, searchOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    const handle = window.setTimeout(() => {
      if (searchQuery.trim().length < 2) {
        setSearchHits([]);
        return;
      }
      api
        .search(projectId, searchQuery.trim())
        .then((data) => setSearchHits(data.results.slice(0, 40)))
        .catch(() => setSearchHits([]));
    }, 260);
    return () => window.clearTimeout(handle);
  }, [searchQuery, searchOpen, projectId]);

  const replaceAll = async () => {
    if (searchQuery.trim().length < 2 || replacing) return;
    setReplacing(true);
    try {
      const result = await api.replace(projectId, { query: searchQuery, replacement: replaceTerm });
      notify.success(
        "Replace complete",
        `${plural(result.total, "replacement")} across ${plural(result.changed.length, "file")}`,
      );
      setSearchOpen(false);
      // Open tabs hold a stale copy now; refetch them so saving never reverts the change.
      const reloaded = await Promise.all(
        tabs.map(async (tab) => {
          if (tab.content !== tab.saved) return tab;
          try {
            const { file } = await api.file(projectId, tab.id);
            return { ...tab, path: file.path, language: file.language, content: file.content, saved: file.content };
          } catch {
            return null;
          }
        }),
      );
      setTabs(reloaded.filter((tab): tab is Tab => Boolean(tab)));
      await refresh(true);
    } catch (error) {
      notify.error("Replace failed", error instanceof Error ? error.message : undefined);
    } finally {
      setReplacing(false);
    }
  };

  const createFile = async () => {
    const path = newPath.trim();
    if (!path) return;
    try {
      const result = await api.createFile(projectId, path, "");
      setNewFileOpen(false);
      setNewPath("app/");
      await refresh(true);
      setTabs((current) => [
        ...current,
        { id: result.file.id, path: result.file.path, language: result.file.language, content: "", saved: "" },
      ]);
      setActiveId(result.file.id);
      notify.success("File created", result.file.path);
    } catch (error) {
      notify.error("Could not create file", error instanceof Error ? error.message : undefined);
    }
  };

  const renameFile = async () => {
    if (!renameTarget) return;
    try {
      const result = await api.updateFile(projectId, renameTarget.id, { path: renamePath.trim() });
      setTabs((current) =>
        current.map((tab) =>
          tab.id === renameTarget.id ? { ...tab, path: result.file.path, language: result.file.language } : tab,
        ),
      );
      setRenameTarget(null);
      notify.success("File renamed", result.file.path);
      await refresh(true);
    } catch (error) {
      notify.error("Rename failed", error instanceof Error ? error.message : undefined);
    }
  };

  const deleteFile = async () => {
    if (!deleteTarget) return;
    try {
      await api.deleteFile(projectId, deleteTarget.id);
      closeTab(deleteTarget.id, true);
      setDeleteTarget(null);
      notify.success("File deleted", deleteTarget.path);
      await refresh(true);
    } catch (error) {
      notify.error("Delete failed", error instanceof Error ? error.message : undefined);
    }
  };

  const activeIssues: Issue[] = useMemo(() => {
    if (!overview) return [];
    return overview.issues.filter((issue) => !active || issue.file_path === active.path);
  }, [overview, active]);

  if (!overview) return null;

  return (
    <div className="flex h-[calc(100vh-3rem)] min-h-0 flex-col">
      <h1 className="sr-only">Studio — {overview.project.name}</h1>
      <div className="flex h-9 shrink-0 items-center gap-1.5 border-b border-line bg-[#0a0c10] px-2">
        <button className="btn btn-ghost btn-xs" onClick={() => setNewFileOpen(true)}>
          <Icon name="plus" size={11} /> New file
        </button>
        <button className="btn btn-ghost btn-xs" onClick={() => setSearchOpen(true)}>
          <Icon name="search" size={11} /> Find
        </button>
        <div className="mx-1 h-4 w-px bg-line" />
        <button className="btn btn-ghost btn-xs" onClick={() => void save()} disabled={!dirty || saving}>
          {saving ? <Spinner size={10} /> : <Icon name="save" size={11} />} Save
        </button>
        <button className="btn btn-ghost btn-xs" onClick={() => void run()} disabled={!active || running}>
          {running ? <Spinner size={10} /> : <Icon name="play" size={11} />} Run
        </button>
        <div className="ml-auto flex items-center gap-1.5">
          <button
            className={cx("btn btn-ghost btn-xs", previewOpen && "text-violet")}
            onClick={() => setPreviewOpen((value) => !value)}
            title="Toggle live preview"
          >
            <Icon name="eye" size={11} /> Preview
          </button>
          <span className="hidden font-mono text-[9.5px] uppercase tracking-[0.08em] text-faint lg:inline">
            {plural(files.length, "file")} · {overview.test_run ? `tests ${overview.test_run.passed}/${overview.test_run.total}` : "untested"}
          </span>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
        <div className="hidden shrink-0 md:block" style={{ width: treeWidth }}>
          <FileTree
            files={files}
            activePath={active?.path ?? null}
            onOpen={(file) => void openFile(file)}
            onCreate={() => setNewFileOpen(true)}
            onDelete={(file) => setDeleteTarget(file)}
            onRename={(file) => {
              setRenameTarget(file);
              setRenamePath(file.path);
            }}
          />
        </div>
        <DragHandle
          axis="x"
          className="hidden md:block"
          onDelta={(delta) => setTreeWidth((value) => Math.max(170, Math.min(380, value + delta)))}
        />

        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex h-8 shrink-0 items-stretch overflow-x-auto border-b border-line bg-[#0a0c10]">
            {tabs.map((tab) => {
              const isActive = tab.id === activeId;
              const isDirty = tab.content !== tab.saved;
              return (
                <div
                  key={tab.id}
                  className={cx(
                    "group flex max-w-[220px] shrink-0 items-center gap-1.5 border-r border-line px-2.5 text-[11.5px] transition-colors",
                    isActive ? "bg-[#101317] text-ink" : "text-muted hover:bg-[#0d1015]",
                  )}
                >
                  <button onClick={() => setActiveId(tab.id)} className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono text-[8px] text-faint">{fileIcon(tab.path)}</span>
                    <span className="truncate">{tab.path.split("/").pop()}</span>
                    {isDirty && <span className="h-1.5 w-1.5 rounded-full bg-accent" title="Unsaved changes" />}
                  </button>
                  <button
                    onClick={() => closeTab(tab.id)}
                    className="ml-1 text-faint opacity-0 transition-opacity hover:text-ink group-hover:opacity-100"
                    aria-label={`Close ${tab.path}`}
                  >
                    <Icon name="x" size={10} />
                  </button>
                </div>
              );
            })}
            {tabs.length === 0 && (
              <span className="flex items-center px-3 font-mono text-[10px] uppercase tracking-[0.1em] text-faint">
                Select a file
              </span>
            )}
            <div className="ml-auto flex shrink-0 items-center gap-2 px-2.5 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
              {active && (
                <>
                  <span>{active.language}</span>
                  <span>{active.content.split("\n").length} lines</span>
                  <span className={dirty ? "text-accent" : ""}>{dirty ? "modified" : "saved"}</span>
                </>
              )}
            </div>
          </div>

          <div className="flex min-h-0 flex-1">
            <div className="flex min-w-0 flex-1 flex-col">
              <div className="relative min-h-0 flex-1 bg-[#0b0d11]">
                {active ? (
                  <CodeEditor
                    value={active.content}
                    language={active.language}
                    onChange={(value) =>
                      setTabs((current) => current.map((tab) => (tab.id === active.id ? { ...tab, content: value } : tab)))
                    }
                  />
                ) : loadingFile ? (
                  <div className="grid h-full place-items-center">
                    <Spinner />
                  </div>
                ) : (
                  <div className="grid h-full place-items-center p-6">
                    <Empty
                      icon="code"
                      title="Open a file to edit"
                      body="Files live in SQLite and are materialised only inside the execution sandbox. Save with Ctrl/Cmd+S, run with Ctrl/Cmd+Enter."
                      action={
                        <button className="btn btn-primary btn-xs" onClick={() => setNewFileOpen(true)}>
                          <Icon name="plus" size={11} /> Create a file
                        </button>
                      }
                    />
                  </div>
                )}
                {active?.path.endsWith(".ts") && (
                  <div className="absolute bottom-2 right-3 border border-warn/30 bg-[#1a150c] px-2 py-1 font-mono text-[9.5px] text-warn">
                    TypeScript runs only after compilation — the sandbox rejects direct .ts execution.
                  </div>
                )}
              </div>

              <DragHandle axis="y" onDelta={(delta) => setDockHeight((value) => Math.max(120, Math.min(480, value - delta)))} />

              <div className="flex shrink-0 flex-col border-t border-line" style={{ height: dockHeight }}>
                <div className="flex h-7 shrink-0 items-center gap-1 border-b border-line bg-[#0a0c10] px-1.5">
                  {(
                    [
                      { key: "terminal", label: "Terminal", icon: "terminal" },
                      { key: "output", label: "Output", icon: "play" },
                      { key: "problems", label: `Problems${activeIssues.length ? ` (${activeIssues.length})` : ""}`, icon: "alert" },
                    ] as { key: Dock; label: string; icon: "terminal" | "play" | "alert" }[]
                  ).map((item) => (
                    <button
                      key={item.key}
                      onClick={() => setDock(item.key)}
                      className={cx(
                        "flex h-full items-center gap-1.5 border-b px-2 font-mono text-[9.5px] uppercase tracking-[0.1em] transition-colors",
                        dock === item.key
                          ? "border-accent text-ink"
                          : "border-transparent text-faint hover:text-muted",
                      )}
                    >
                      <Icon name={item.icon} size={10} />
                      {item.label}
                    </button>
                  ))}
                  <span className="ml-auto pr-1 font-mono text-[9px] text-faint">{overview.sandbox.tier}</span>
                </div>
                <div className={cx("min-h-0 flex-1", dock === "terminal" ? "block" : "hidden")}>
                  <Terminal projectId={projectId} entryPath={active?.path} onExecution={(result) => setExecution(result)} />
                </div>
                <div className={cx("min-h-0 flex-1 overflow-auto bg-[#080a0d] p-2.5", dock === "output" ? "block" : "hidden")}>
                  {execution ? (
                    <div className="space-y-2 font-mono text-[11px]">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge status={execution.status} />
                        <span className="text-muted">{execution.file_path}</span>
                        <span className="text-faint">exit {execution.exit_code ?? "—"}</span>
                        <span className="text-faint">{duration(execution.duration_ms)}</span>
                        <span className="ml-auto text-[9px] uppercase tracking-[0.08em] text-faint">{execution.isolation}</span>
                      </div>
                      {execution.blocked_reason && <p className="text-warn">{execution.blocked_reason}</p>}
                      <pre className="whitespace-pre-wrap break-words border border-line bg-[#0b0d11] p-2 text-[#a9b3c1]">
                        {execution.stdout || "(no stdout)"}
                      </pre>
                      {execution.stderr && (
                        <pre className="whitespace-pre-wrap break-words border border-danger/20 bg-[#160e0d] p-2 text-[#ff9a8f]">
                          {execution.stderr}
                        </pre>
                      )}
                    </div>
                  ) : (
                    <div className="flex h-full items-center justify-center">
                      <p className="font-mono text-[10.5px] text-faint">Run a file to capture stdout, stderr and timing.</p>
                    </div>
                  )}
                </div>
                <div className={cx("min-h-0 flex-1 overflow-auto p-2", dock === "problems" ? "block" : "hidden")}>
                  {activeIssues.length ? (
                    <ul className="space-y-1">
                      {activeIssues.map((issue) => (
                        <li key={issue.id} className="flex items-start gap-2 border-b border-line-soft px-1 py-1.5">
                          <SeverityBadge severity={issue.severity} />
                          <span className="flex-1 text-[11.5px] text-ink">{issue.title}</span>
                          <span className="font-mono text-[10px] text-faint">
                            {issue.file_path}:{issue.line}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="flex h-full items-center justify-center">
                      <p className="font-mono text-[10.5px] text-faint">
                        {active ? "No open findings for this file." : "Open a file to filter findings."}
                      </p>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {previewOpen && (
              <>
                <DragHandle
                  axis="x"
                  onDelta={(delta) => setPreviewWidth((value) => Math.max(300, Math.min(760, value - delta)))}
                />
                <div className="hidden shrink-0 lg:block" style={{ width: previewWidth }}>
                  <PreviewPane projectId={projectId} refreshToken={pulse} />
                </div>
              </>
            )}
          </div>
        </div>
      </div>

      <div className="flex h-6 shrink-0 items-center gap-3 border-t border-line bg-[#0a0c10] px-2.5 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
        <span className="flex items-center gap-1 text-muted">
          <Icon name="branch" size={9} /> genesis
        </span>
        <span>{active?.path ?? "no file"}</span>
        <span className="ml-auto">{overview.sandbox.isolation_label}</span>
        <span>utf-8</span>
      </div>

      <Modal open={newFileOpen} onClose={() => setNewFileOpen(false)} title="New file" subtitle="Relative POSIX path. Traversal, absolute paths and binary types are rejected.">
        <label className="block">
          <span className="label">Path</span>
          <input
            autoFocus
            className="input mt-1.5 font-mono"
            value={newPath}
            onChange={(event) => setNewPath(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void createFile()}
            placeholder="app/utils.py"
          />
        </label>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setNewFileOpen(false)}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void createFile()}>Create file</button>
        </div>
      </Modal>

      <Modal open={renameTarget !== null} onClose={() => setRenameTarget(null)} title="Rename file" subtitle="The path is re-validated and existing files are never overwritten.">
        <label className="block">
          <span className="label">Path</span>
          <input
            autoFocus
            className="input mt-1.5 font-mono"
            value={renamePath}
            onChange={(event) => setRenamePath(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && void renameFile()}
          />
        </label>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setRenameTarget(null)}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void renameFile()}>Rename</button>
        </div>
      </Modal>

      <Modal open={deleteTarget !== null} onClose={() => setDeleteTarget(null)} title="Delete file" subtitle="The file is removed from the project snapshot. Snapshots can restore it.">
        <p className="text-[12.5px] text-muted">
          Delete <span className="font-mono text-ink">{deleteTarget?.path}</span>?
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setDeleteTarget(null)}>Cancel</button>
          <button className="btn btn-danger" onClick={() => void deleteFile()}>
            <Icon name="trash" size={11} /> Delete
          </button>
        </div>
      </Modal>

      <Modal open={searchOpen} onClose={() => setSearchOpen(false)} title="Find in project" subtitle="Searches the stored snapshot. Results open the file at the reported line." width={640}>
        <div className="flex items-center gap-2 border border-line bg-canvas px-2.5 py-1.5">
          <Icon name="search" size={12} className="text-faint" />
          <input
            autoFocus
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            placeholder="Search every file…"
            className="w-full bg-transparent font-mono text-[11.5px] focus:outline-none"
          />
          <span className="font-mono text-[9px] text-faint">{searchHits.length} matches</span>
        </div>
        <div className="mt-2 flex items-center gap-2 border border-line bg-canvas px-2.5 py-1.5">
          <Icon name="refresh" size={12} className="text-faint" />
          <input
            value={replaceTerm}
            onChange={(event) => setReplaceTerm(event.target.value)}
            placeholder="Replace with…"
            className="w-full bg-transparent font-mono text-[11.5px] focus:outline-none"
            aria-label="Replacement text"
          />
          <button
            className="btn btn-xs btn-ghost whitespace-nowrap"
            onClick={() => void replaceAll()}
            disabled={searchQuery.trim().length < 2 || replacing}
          >
            {replacing ? <Spinner size={10} /> : "Replace all"}
          </button>
        </div>
        <div className="mt-2 max-h-[45vh] overflow-auto">
          {searchHits.map((hit) => (
            <button
              key={`${hit.file_id}-${hit.line}`}
              className="flex w-full items-start gap-2 border-b border-line-soft px-1 py-1.5 text-left hover:bg-raised"
              onClick={() => {
                const row = files.find((file) => file.id === hit.file_id);
                if (row) void openFile(row);
                setSearchOpen(false);
              }}
            >
              <span className="shrink-0 font-mono text-[10px] text-faint">
                {hit.path}:{hit.line}
              </span>
              <span className="truncate font-mono text-[10.5px] text-muted">{hit.text}</span>
            </button>
          ))}
          {searchQuery.trim().length >= 2 && searchHits.length === 0 && (
            <p className="py-6 text-center font-mono text-[10.5px] text-faint">No matches.</p>
          )}
        </div>
      </Modal>
    </div>
  );
}
