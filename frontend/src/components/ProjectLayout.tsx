import { Link, Navigate, Outlet, useParams } from "react-router-dom";
import { cx } from "../lib/format";
import { useWorkspace, WorkspaceProvider } from "../store/workspace";
import { AppShell } from "./AppShell";
import { Icon } from "./icons";
import { Spinner } from "./ui";

function LiveBadge() {
  const { connected, offline, lastEvent } = useWorkspace();
  return (
    <span
      className="hidden items-center gap-1.5 rounded-sm border border-line px-2 py-1 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint sm:flex"
      title={lastEvent ? `Last event: ${lastEvent.title}` : "Project event stream"}
    >
      <span
        className={cx(
          "h-1.5 w-1.5 rounded-full",
          offline ? "bg-danger" : connected ? "bg-accent" : "bg-warn",
        )}
      />
      {offline ? "offline" : connected ? "live" : "reconnecting"}
    </span>
  );
}

export function ProjectLayout() {
  const { projectId } = useParams();
  if (!projectId) return <Navigate to="/" replace />;
  return (
    <WorkspaceProvider projectId={projectId}>
      <ProjectShell />
    </WorkspaceProvider>
  );
}

function ProjectShell() {
  const { overview, loading, error, refresh, offline } = useWorkspace();

  if (!overview) {
    return (
      <div className="grid h-screen place-items-center bg-canvas">
        {loading ? (
          <div className="flex flex-col items-center gap-3">
            <h1 className="sr-only">Loading project workspace</h1>
            <Spinner size={18} />
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-faint">Loading workspace</p>
          </div>
        ) : (
          <div className="w-full max-w-md border border-line bg-panel p-6 text-center">
            <span className="mx-auto grid h-9 w-9 place-items-center border border-danger/30 bg-danger/10 text-danger">
              <Icon name="alert" size={16} />
            </span>
            <h1 className="mt-3 text-[15px] font-medium">Workspace unavailable</h1>
            <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted">{error}</p>
            {offline && (
              <p className="mt-2 font-mono text-[10.5px] leading-relaxed text-faint">
                uvicorn app.main:app --port 8000
              </p>
            )}
            <div className="mt-4 flex justify-center gap-2">
              <button className="btn" onClick={() => void refresh()}>
                <Icon name="refresh" size={12} /> Retry
              </button>
              <Link className="btn btn-ghost" to="/">
                Command center
              </Link>
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <AppShell project={overview.project} right={<LiveBadge />}>
      <Outlet />
    </AppShell>
  );
}
