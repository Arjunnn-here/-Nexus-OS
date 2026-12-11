import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { cx } from "../lib/format";
import type { PreviewMeta } from "../lib/types";
import { Empty, Spinner } from "./ui";
import { Icon } from "./icons";

export function PreviewPane({ projectId, refreshToken }: { projectId: string; refreshToken: number }) {
  const [live, setLive] = useState<{running: boolean; url: string | null; logs: string} | null>(null);
  const [busy, setBusy] = useState(false);
  const [liveError, setLiveError] = useState("");
  const [showLogs, setShowLogs] = useState(false);
  useEffect(() => {
    let active = true;
    setLive(null); setLiveError("");
    const poll = () => fetch(`/api/projects/${projectId}/preview/status`).then(r => r.ok ? r.json() : null).then(d => { if (active && d) setLive(d); }).catch(() => {});
    void poll(); const timer = window.setInterval(poll, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [projectId]);
  async function control(action: "start" | "stop") {
    setBusy(true); setLiveError("");
    try {
      const r = await fetch(`/api/projects/${projectId}/preview/${action}`, {method:"POST", headers:{"X-Nexus-Preview":"1"}});
      const d = await r.json(); if (!r.ok) throw new Error(d.detail || "Preview failed");
      setLive(d); setNonce(v => v+1);
    } catch (e) { setLiveError(e instanceof Error ? e.message : "Preview failed"); } finally { setBusy(false); }
  }
  const [meta, setMeta] = useState<PreviewMeta | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const [width, setWidth] = useState<"full" | "mobile">("full");

  useEffect(() => {
    let disposed = false;
    setLoading(true);
    api
      .previewMeta(projectId)
      .then((data) => {
        if (!disposed) {
          setMeta(data);
          setError(null);
        }
      })
      .catch((caught) => {
        if (!disposed) setError(caught instanceof Error ? caught.message : "Preview unavailable.");
      })
      .finally(() => {
        if (!disposed) setLoading(false);
      });
    return () => {
      disposed = true;
    };
  }, [projectId, refreshToken]);

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#0a0c10]">
      <div className="flex items-center gap-2 border-b border-line px-2.5 py-1.5">
        <Icon name="eye" size={12} className="text-violet" />
        <span className="label">Preview</span>
        {meta?.entry && <span className="truncate font-mono text-[9.5px] text-faint">{meta.entry}</span>}
        <div className="ml-auto flex items-center gap-1">
          <button
            className={cx("btn btn-ghost btn-xs", width === "full" && "text-ink")}
            onClick={() => setWidth("full")}
            title="Desktop viewport"
          >
            <Icon name="grid" size={10} />
          </button>
          <button
            className={cx("btn btn-ghost btn-xs", width === "mobile" && "text-ink")}
            onClick={() => setWidth("mobile")}
            title="Mobile viewport"
          >
            <Icon name="menu" size={10} />
          </button>
          <button className="btn btn-ghost btn-xs" onClick={() => setNonce((value) => value + 1)} title="Reload preview">
            <Icon name="refresh" size={10} />
          </button>
          {(live?.running ? live.url : meta?.url) && (
            <a
              className="btn btn-ghost btn-xs"
              href={(live?.running ? live.url : meta?.url) ?? undefined}
              target="_blank"
              rel="noreferrer noopener"
              title="Open preview in new tab"
            >
              <Icon name="external" size={10} />
            </a>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-line p-2">
        <button className="btn btn-xs" disabled={busy} onClick={() => void control("start")}>{busy ? "Working…" : live?.running ? "Restart live" : "Start live"}</button>
        <button className="btn btn-xs" disabled={busy || !live?.running} onClick={() => void control("stop")}>Stop</button>
        <button className="btn btn-xs" onClick={() => setShowLogs(v => !v)}>Logs</button>
        <span className="text-xs">{live?.running ? "Docker live · 15 min session" : "Static preview"}</span>
      </div>
      {liveError && <p className="p-2 text-xs text-red-400">{liveError}</p>}
      {showLogs && <pre className="max-h-32 overflow-auto whitespace-pre-wrap p-2 text-xs">{live?.logs || "No runtime logs"}</pre>}
      <div className="min-h-0 flex-1 overflow-auto bg-[#06070a] p-2">
        {live?.running && live.url ? (
          <div className={cx("mx-auto h-full", width === "mobile" ? "max-w-[390px]" : "w-full")}>
            <iframe key={`${live.url}-${nonce}`} src={live.url} title="Live project preview" className="h-full min-h-[320px] w-full border border-line bg-white" sandbox="allow-scripts allow-forms" referrerPolicy="no-referrer" />
          </div>
        ) : loading ? (
          <div className="grid h-full place-items-center">
            <Spinner />
          </div>
        ) : error ? (
          <div className="grid h-full place-items-center p-4">
            <Empty icon="alert" title="Preview failed" body={error} />
          </div>
        ) : !meta?.available || !meta.url ? (
          <div className="grid h-full place-items-center p-4">
            <Empty
              icon="eye"
              title="No previewable document"
              body="Generate a web client (web/index.html) or add an HTML entry file, then reload. Server routes are not executed by the preview."
            />
          </div>
        ) : (
          <div className={cx("mx-auto h-full", width === "mobile" ? "max-w-[390px]" : "w-full")}>
            <iframe
              key={`${meta.url}-${nonce}-${refreshToken}`}
              src={`${meta.url}?v=${nonce}-${refreshToken}`}
              title="Project preview"
              className="h-full min-h-[320px] w-full border border-line bg-white"
              sandbox="allow-scripts allow-forms allow-modals allow-popups"
              referrerPolicy="no-referrer"
            />
          </div>
        )}
      </div>
      <p className="border-t border-line px-2.5 py-1.5 text-[9.5px] leading-relaxed text-faint">
        {meta?.note ?? "Static documents are served from the project snapshot with a sandboxed CSP."}
      </p>
    </div>
  );
}
