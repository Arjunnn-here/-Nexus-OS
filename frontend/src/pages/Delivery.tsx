import { useEffect, useState } from "react";
import { Icon } from "../components/icons";
import { Empty, Meter, Modal, SectionTitle, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { cx, plural, stamp, timeAgo } from "../lib/format";
import type { Snapshot, TaskStatus } from "../lib/types";
import { useWorkspace } from "../store/workspace";
import { notify } from "../store/ui";

const COLUMNS: { key: TaskStatus; label: string; accent: string }[] = [
  { key: "pending", label: "Backlog", accent: "#f0b45a" },
  { key: "running", label: "In progress", accent: "#9aa7ff" },
  { key: "blocked", label: "Blocked", accent: "#ff6a5f" },
  { key: "done", label: "Done", accent: "#d7f45a" },
];

export function Delivery() {
  const { overview, projectId, mutate, refresh } = useWorkspace();
  const [creating, setCreating] = useState(false);
  const [label, setLabel] = useState("");
  const [message, setMessage] = useState("");
  const [restoring, setRestoring] = useState<Snapshot | null>(null);
  const [deleting, setDeleting] = useState<Snapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState<string | null>(null);

  const [snapshots, setSnapshots] = useState<Snapshot[] | null>(null);
  const [snapshotsLoading, setSnapshotsLoading] = useState(false);

  const loadSnapshots = async () => {
    setSnapshotsLoading(true);
    try {
      const data = await api.snapshots(projectId);
      setSnapshots(data.snapshots);
    } catch (error) {
      notify.error("Unable to load snapshots", error instanceof Error ? error.message : undefined);
    } finally {
      setSnapshotsLoading(false);
    }
  };

  useEffect(() => {
    void loadSnapshots();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const createSnapshot = async () => {
    if (!label.trim()) return;
    setBusy(true);
    try {
      await api.createSnapshot(projectId, label.trim(), message.trim());
      notify.success("Snapshot captured", label.trim());
      setCreating(false);
      setLabel("");
      setMessage("");
      await loadSnapshots();
      await refresh(true);
    } catch (error) {
      notify.error("Snapshot failed", error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const restore = async () => {
    if (!restoring) return;
    setBusy(true);
    try {
      const result = await api.restoreSnapshot(projectId, restoring.id);
      notify.success("Snapshot restored", `${result.restored_files} files · safety snapshot captured`);
      setRestoring(null);
      await loadSnapshots();
      await refresh(true);
    } catch (error) {
      notify.error("Restore failed", error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const removeSnapshot = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await api.deleteSnapshot(projectId, deleting.id);
      notify.success("Snapshot deleted", deleting.label);
      setDeleting(null);
      await loadSnapshots();
    } catch (error) {
      notify.error("Delete failed", error instanceof Error ? error.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  const moveTask = async (taskId: string, status: TaskStatus) => {
    await mutate(() => api.updateTask(projectId, taskId, status), `Task moved to ${status}`);
  };

  if (!overview) return null;
  const tasks = overview.tasks;
  const done = tasks.filter((task) => task.status === "done").length;

  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-4">
        <div>
          <p className="label">Project management & release</p>
          <h1 className="mt-1.5 text-[22px] font-medium tracking-[-0.02em]">Delivery</h1>
          <p className="mt-1 max-w-2xl text-[12.5px] leading-relaxed text-muted">
            Move the plan forward, capture immutable snapshots and export the project as a portable archive.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn" onClick={() => setCreating(true)}>
            <Icon name="branch" size={12} /> New snapshot
          </button>
          <a className="btn btn-primary" href={api.exportUrl(projectId)}>
            <Icon name="download" size={12} /> Export ZIP
          </a>
        </div>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <section className="panel p-4">
            <SectionTitle
              kicker="Execution plan"
              title="Task board"
              actions={
                <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-faint">
                  {done}/{tasks.length} complete
                </span>
              }
            />
            <div className="mt-2">
              <Meter value={overview.project.progress} tone={overview.project.progress >= 70 ? "#d7f45a" : "#9aa7ff"} height={4} />
            </div>
            <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-4">
              {COLUMNS.map((column) => {
                const items = tasks.filter((task) => task.status === column.key);
                return (
                  <div
                    key={column.key}
                    className={cx(
                      "flex min-h-[220px] flex-col border bg-canvas transition-colors",
                      dragging ? "border-dashed border-[#333a46]" : "border-line",
                    )}
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={() => {
                      if (dragging) void moveTask(dragging, column.key);
                      setDragging(null);
                    }}
                  >
                    <div className="flex items-center gap-2 border-b border-line px-2.5 py-2">
                      <span className="h-1.5 w-1.5 rounded-full" style={{ background: column.accent }} />
                      <span className="font-mono text-[9.5px] uppercase tracking-[0.1em] text-muted">{column.label}</span>
                      <span className="ml-auto font-mono text-[9px] text-faint">{items.length}</span>
                    </div>
                    <div className="flex-1 space-y-1.5 p-1.5">
                      {items.map((task) => (
                        <div
                          key={task.id}
                          draggable
                          onDragStart={() => setDragging(task.id)}
                          onDragEnd={() => setDragging(null)}
                          className={cx(
                            "cursor-grab border border-line-soft bg-panel p-2 transition-colors hover:border-line active:cursor-grabbing",
                            dragging === task.id && "opacity-50",
                          )}
                        >
                          <p className="text-[11.5px] leading-snug text-ink">{task.title}</p>
                          {task.description && (
                            <p className="mt-1 line-clamp-2 text-[10px] leading-relaxed text-muted">{task.description}</p>
                          )}
                          <div className="mt-1.5 flex items-center gap-1.5">
                            <span className="chip border-line-soft">{task.agent}</span>
                            <select
                              value={task.status}
                              onChange={(event) => void moveTask(task.id, event.target.value as TaskStatus)}
                              className="ml-auto bg-transparent font-mono text-[9px] uppercase tracking-[0.08em] text-faint focus:outline-none"
                              aria-label={`Move ${task.title}`}
                            >
                              {COLUMNS.map((option) => (
                                <option key={option.key} value={option.key}>
                                  {option.label}
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>
                      ))}
                      {!items.length && (
                        <p className="px-1.5 py-4 text-center font-mono text-[9.5px] uppercase tracking-[0.08em] text-faint">
                          empty
                        </p>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="mt-2 text-[10px] leading-relaxed text-faint">
              Drag a card between columns, or use its selector. Progress is derived from completed tasks.
            </p>
          </section>

          <section className="panel p-4">
            <SectionTitle kicker="Portable archive" title="Export" />
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              <div className="border border-line bg-canvas p-3">
                <p className="label">Contents</p>
                <p className="mt-1.5 font-mono text-[13px] text-ink">{plural(overview.files.length, "file")}</p>
                <p className="mt-0.5 text-[10px] text-faint">Full source tree, paths preserved</p>
              </div>
              <div className="border border-line bg-canvas p-3">
                <p className="label">Manifest</p>
                <p className="mt-1.5 font-mono text-[13px] text-ink">.nexus/manifest.json</p>
                <p className="mt-0.5 text-[10px] text-faint">Project metadata, tasks, health</p>
              </div>
              <div className="border border-line bg-canvas p-3">
                <p className="label">Format</p>
                <p className="mt-1.5 font-mono text-[13px] text-ink">nexus-os.project/1</p>
                <p className="mt-0.5 text-[10px] text-faint">ZIP · deflated · UTF-8</p>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <a className="btn btn-primary btn-xs" href={api.exportUrl(projectId)}>
                <Icon name="download" size={11} /> Download archive
              </a>
              <span className="text-[10px] text-faint">
                Run locally: unzip, then <span className="font-mono">python -m pytest tests -v</span>
              </span>
            </div>
          </section>
        </div>

        <aside className="panel flex flex-col">
          <div className="border-b border-line p-4">
            <SectionTitle
              kicker="Version control"
              title={`Snapshots · ${snapshots?.length ?? 0}`}
              actions={
                <button className="btn btn-ghost btn-xs" onClick={() => void loadSnapshots()} title="Reload snapshots">
                  <Icon name="refresh" size={10} />
                </button>
              }
            />
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-muted">
              Snapshots capture every file and the task board. Restoring creates a safety snapshot first.
            </p>
          </div>
          <div className="scroll-area min-h-0 flex-1 p-2">
            {snapshotsLoading && !snapshots ? (
              <div className="grid place-items-center py-8">
                <Spinner />
              </div>
            ) : snapshots?.length ? (
              snapshots.map((snapshot) => (
                <div key={snapshot.id} className="border-b border-line-soft px-2 py-2.5 last:border-0">
                  <div className="flex items-start gap-2">
                    <span
                      className={cx(
                        "mt-1 h-1.5 w-1.5 shrink-0 rounded-full",
                        snapshot.kind === "auto" ? "bg-violet" : "bg-accent",
                      )}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[11.5px] text-ink">{snapshot.label}</p>
                      <p className="truncate text-[10px] text-muted">{snapshot.message || "—"}</p>
                      <p className="mt-1 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
                        {snapshot.files_count} files · {snapshot.lines_count} lines · {timeAgo(snapshot.created_at)}
                      </p>
                    </div>
                  </div>
                  <div className="mt-2 flex items-center gap-1 pl-3.5">
                    <button className="btn btn-ghost btn-xs" onClick={() => setRestoring(snapshot)}>
                      <Icon name="branch" size={9} /> Restore
                    </button>
                    <button
                      className="btn btn-ghost btn-xs ml-auto hover:text-danger"
                      onClick={() => setDeleting(snapshot)}
                      aria-label={`Delete snapshot ${snapshot.label}`}
                    >
                      <Icon name="trash" size={9} />
                    </button>
                  </div>
                </div>
              ))
            ) : (
              <div className="p-2">
                <Empty
                  icon="archive"
                  title="No snapshots"
                  body="Capture a snapshot before a risky refactor so you can restore the exact tree afterwards."
                  action={
                    <button className="btn btn-xs" onClick={() => setCreating(true)}>
                      <Icon name="plus" size={10} /> Capture snapshot
                    </button>
                  }
                />
              </div>
            )}
          </div>
          <div className="border-t border-line p-3 font-mono text-[9px] uppercase tracking-[0.08em] text-faint">
            Limit 50 per project · stored in SQLite
          </div>
        </aside>
      </div>

      <Modal open={creating} onClose={() => setCreating(false)} title="Capture snapshot" subtitle="A named, restorable point in the project's history." width={480}>
        <div className="space-y-3">
          <label className="block">
            <span className="label">Label</span>
            <input autoFocus className="input mt-1.5" value={label} maxLength={80} onChange={(event) => setLabel(event.target.value)} placeholder="Before schema migration" />
          </label>
          <label className="block">
            <span className="label">Message</span>
            <textarea className="textarea mt-1.5" rows={2} maxLength={300} value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Why this checkpoint matters" />
          </label>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setCreating(false)}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void createSnapshot()} disabled={busy || !label.trim()}>
            {busy ? <Spinner size={11} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="branch" size={11} />} Capture
          </button>
        </div>
      </Modal>

      <Modal
        open={restoring !== null}
        onClose={() => setRestoring(null)}
        title="Restore snapshot"
        subtitle="Every current file is replaced by the snapshot. A safety snapshot is captured automatically before the restore."
      >
        <div className="border border-line bg-canvas p-3">
          <p className="text-[12.5px] text-ink">{restoring?.label}</p>
          <p className="mt-1 text-[11px] text-muted">
            {restoring?.files_count} files · {restoring?.lines_count} lines · captured {stamp(restoring?.created_at)}
          </p>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setRestoring(null)}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void restore()} disabled={busy}>
            {busy ? <Spinner size={11} className="border-accent-ink/30 border-t-accent-ink" /> : <Icon name="branch" size={11} />} Restore snapshot
          </button>
        </div>
      </Modal>

      <Modal open={deleting !== null} onClose={() => setDeleting(null)} title="Delete snapshot" subtitle="Removing a snapshot is permanent and does not affect current files." width={420}>
        <p className="text-[12.5px] text-muted">
          Delete <span className="text-ink">{deleting?.label}</span>?
        </p>
        <div className="mt-4 flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => setDeleting(null)}>Cancel</button>
          <button className="btn btn-danger" onClick={() => void removeSnapshot()} disabled={busy}>
            <Icon name="trash" size={11} /> Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}
