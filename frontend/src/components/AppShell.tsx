import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useParams } from "react-router-dom";
import { cx } from "../lib/format";
import type { Project } from "../lib/types";
import { useUi } from "../store/ui";
import { Icon, NexusMark, type IconName } from "./icons";
import { HealthRing, KeyHint, Toasts } from "./ui";

const NAV: { to: (id: string) => string; label: string; icon: IconName; shortcut: string }[] = [
  { to: () => "/", label: "Command center", icon: "grid", shortcut: "G C" },
  { to: (id) => `/p/${id}/studio`, label: "Code studio", icon: "code", shortcut: "G S" },
  { to: (id) => `/p/${id}/agents`, label: "Agents", icon: "agents", shortcut: "G A" },
  { to: (id) => `/p/${id}/debugger`, label: "Debugger", icon: "bug", shortcut: "G D" },
  { to: (id) => `/p/${id}/architecture`, label: "Architecture", icon: "graph", shortcut: "G R" },
  { to: (id) => `/p/${id}/delivery`, label: "Delivery", icon: "archive", shortcut: "G L" },
  { to: (id) => `/p/${id}/analytics`, label: "Analytics", icon: "chart", shortcut: "G T" },
];

export function AppShell({
  project,
  children,
  right,
}: {
  project?: Project | null;
  children: ReactNode;
  right?: ReactNode;
}) {
  const { projectId } = useParams();
  const setPalette = useUi((state) => state.setPalette);
  const [mobileNav, setMobileNav] = useState(false);
  const [$mod, setMod] = useState("Ctrl");

  useEffect(() => {
    setMod(/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl");
  }, []);

  return (
    <div className="flex h-screen w-full overflow-hidden bg-canvas">
      <aside className="hidden w-14 shrink-0 flex-col items-center border-r border-line bg-[#0a0c10] py-3 md:flex">
        <NavLink to="/" className="mb-4 grid h-8 w-8 place-items-center" aria-label="NEXUS OS home">
          <NexusMark size={22} />
        </NavLink>
        <nav className="flex flex-1 flex-col items-center gap-1" aria-label="Workspace">
          {NAV.map((item) => {
            const disabled = !projectId && item.to("") !== "/";
            return (
              <NavLink
                key={item.label}
                to={disabled ? "/" : item.to(projectId ?? "")}
                className={({ isActive }) =>
                  cx(
                    "group relative grid h-9 w-9 place-items-center rounded-sm border border-transparent text-faint transition-colors",
                    isActive && item.to(projectId ?? "") !== "/"
                      ? "border-line bg-raised text-ink"
                      : "hover:border-line hover:bg-[#12151b] hover:text-ink",
                    disabled && "pointer-events-none opacity-25",
                  )
                }
                title={item.label}
                aria-label={item.label}
              >
                <Icon name={item.icon} size={16} />
                <span className="pointer-events-none absolute left-11 z-40 hidden whitespace-nowrap border border-line bg-[#11141a] px-2 py-1 text-[10.5px] text-ink shadow-xl group-hover:block">
                  {item.label}
                  <span className="ml-2 font-mono text-[9px] text-faint">{$mod} {item.shortcut}</span>
                </span>
              </NavLink>
            );
          })}
        </nav>
        <button
          onClick={() => setPalette(true)}
          className="grid h-8 w-8 place-items-center rounded-sm border border-line text-faint transition-colors hover:text-accent"
          title={`Command palette (${$mod} K)`}
          aria-label="Open command palette"
        >
          <Icon name="search" size={14} />
        </button>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-[#0a0c10]/90 px-3 backdrop-blur md:px-4">
          <button
            className="btn btn-ghost btn-xs md:hidden"
            onClick={() => setMobileNav((value) => !value)}
            aria-label="Toggle navigation"
          >
            <Icon name="menu" size={15} />
          </button>
          <div className="flex min-w-0 items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.14em] text-faint">
            <span className="hidden sm:inline">NEXUS</span>
            <span className="hidden text-[#333a46] sm:inline">/</span>
            <span className="truncate text-ink">{project?.name ?? "Command center"}</span>
            {project?.is_sample ? (
              <span className="ml-1 hidden rounded-sm border border-warn/30 bg-warn/10 px-1.5 py-0.5 text-[8.5px] tracking-[0.12em] text-warn sm:inline">
                SAMPLE
              </span>
            ) : null}
          </div>

          <div className="ml-auto flex items-center gap-2">
            {right}
            <div className="hidden items-center gap-1.5 rounded-sm border border-line px-2 py-1 font-mono text-[10px] text-muted lg:flex">
              <Icon name="cpu" size={11} className="text-faint" />
              {project?.engine === "local-heuristic" ? "LOCAL ENGINE" : (project?.engine ?? "LOCAL ENGINE")}
            </div>
            <button
              onClick={() => setPalette(true)}
              className="group flex items-center gap-2 rounded-sm border border-line bg-raised px-2 py-1 text-[11px] text-faint transition-colors hover:border-[#333a46] hover:text-ink"
            >
              <Icon name="search" size={12} />
              <span className="hidden sm:inline">Search or jump</span>
              <span className="flex items-center gap-0.5">
                <KeyHint>{$mod}</KeyHint>
                <KeyHint>K</KeyHint>
              </span>
            </button>
            {project && <HealthRing value={project.health} size={34} />}
          </div>
        </header>

        <AnimatePresence>
          {mobileNav && (
            <motion.nav
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="overflow-hidden border-b border-line bg-[#0a0c10] md:hidden"
            >
              {NAV.map((item) => (
                <NavLink
                  key={item.label}
                  to={item.to(projectId ?? "")}
                  onClick={() => setMobileNav(false)}
                  className={({ isActive }) =>
                    cx(
                      "flex items-center gap-2 border-b border-line-soft px-4 py-2.5 text-[12.5px]",
                      isActive ? "text-ink" : "text-muted",
                    )
                  }
                >
                  <Icon name={item.icon} size={14} />
                  {item.label}
                </NavLink>
              ))}
            </motion.nav>
          )}
        </AnimatePresence>

        <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
      <Toasts />
    </div>
  );
}
