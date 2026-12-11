import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { Project } from "../lib/types";
import { notify, useUi } from "../store/ui";
import { Icon, type IconName } from "./icons";
import { KeyHint } from "./ui";

interface Entry {
  id: string;
  label: string;
  hint: string;
  group: string;
  icon: IconName;
  run: () => void | Promise<void>;
}

export function CommandPalette() {
  const open = useUi((state) => state.paletteOpen);
  const setOpen = useUi((state) => state.setPalette);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  // The palette lives outside the route tree, so read the project id from the URL.
  const projectId = pathname.match(/^\/p\/([^/]+)/)?.[1];
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const [projects, setProjects] = useState<Project[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setCursor(0);
    api
      .listProjects()
      .then((data) => setProjects(data.projects))
      .catch(() => setProjects([]));
    window.setTimeout(() => inputRef.current?.focus(), 30);
  }, [open]);

  const entries = useMemo<Entry[]>(() => {
    const list: Entry[] = [];
    const go = (path: string) => () => navigate(path);
    const base = projectId ? `/p/${projectId}` : "";

    if (projectId) {
      list.push(
        { id: "nav-overview", label: "Project overview", hint: "Dashboard", group: "Navigate", icon: "grid", run: go(base) },
        { id: "nav-studio", label: "Code studio", hint: "Editor & terminal", group: "Navigate", icon: "code", run: go(`${base}/studio`) },
        { id: "nav-agents", label: "Agent console", hint: "Missions", group: "Navigate", icon: "agents", run: go(`${base}/agents`) },
        { id: "nav-debug", label: "Debugger", hint: "Findings & tests", group: "Navigate", icon: "bug", run: go(`${base}/debugger`) },
        { id: "nav-arch", label: "Architecture", hint: "Dependency graph", group: "Navigate", icon: "graph", run: go(`${base}/architecture`) },
        { id: "nav-delivery", label: "Delivery", hint: "Snapshots & export", group: "Navigate", icon: "archive", run: go(`${base}/delivery`) },
        { id: "nav-analytics", label: "Analytics", hint: "Signals", group: "Navigate", icon: "chart", run: go(`${base}/analytics`) },
        {
          id: "act-scan",
          label: "Re-scan project",
          hint: "Run the analyzer",
          group: "Actions",
          icon: "shield",
          run: async () => {
            try {
              const result = await api.scan(projectId);
              notify.success("Static analysis complete", `${result.issues.length} findings · health ${result.health}`);
            } catch (error) {
              notify.error("Scan failed", error instanceof Error ? error.message : undefined);
            }
          },
        },
        {
          id: "act-export",
          label: "Export project ZIP",
          hint: "Download source",
          group: "Actions",
          icon: "download",
          run: () => {
            window.location.href = api.exportUrl(projectId);
          },
        },
      );
    }

    list.push({
      id: "new-project",
      label: "New project",
      hint: "Describe a build",
      group: "Actions",
      icon: "plus",
      run: () => navigate("/?new=1"),
    });
    list.push({ id: "go-home", label: "Command center", hint: "All projects", group: "Navigate", icon: "grid", run: go("/") });

    for (const project of projects) {
      list.push({
        id: `project-${project.id}`,
        label: project.name,
        hint: `${project.file_count ?? 0} files · health ${project.health}`,
        group: "Projects",
        icon: project.is_sample ? "beaker" : "layers",
        run: go(`/p/${project.id}`),
      });
    }
    return list;
  }, [navigate, projectId, projects]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return entries.slice(0, 14);
    return entries
      .filter((entry) => `${entry.label} ${entry.hint} ${entry.group}`.toLowerCase().includes(needle))
      .slice(0, 14);
  }, [entries, query]);

  useEffect(() => {
    setCursor(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setCursor((value) => Math.min(value + 1, filtered.length - 1));
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setCursor((value) => Math.max(value - 1, 0));
      }
      if (event.key === "Enter") {
        const entry = filtered[cursor];
        if (entry) {
          event.preventDefault();
          setOpen(false);
          void entry.run();
        }
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [open, filtered, cursor, setOpen]);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-[55] flex justify-center bg-black/70 px-4 pt-[12vh] backdrop-blur-[2px]"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setOpen(false);
          }}
        >
          <motion.div
            className="h-fit w-full max-w-[600px] border border-[#2b313c] bg-[#0d1015] shadow-[0_40px_140px_-40px_rgba(0,0,0,1)]"
            initial={{ opacity: 0, y: -8, scale: 0.99 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            role="dialog"
            aria-modal="true"
            aria-label="Command palette"
          >
            <div className="flex items-center gap-2 border-b border-line px-3 py-2.5">
              <Icon name="search" size={14} className="text-faint" />
              <input
                ref={inputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search commands, projects, views…"
                className="w-full bg-transparent text-[13px] text-ink placeholder:text-faint focus:outline-none"
                aria-label="Search commands"
              />
              <KeyHint>esc</KeyHint>
            </div>
            <div className="max-h-[46vh] overflow-y-auto py-1">
              {filtered.length === 0 && (
                <p className="px-3 py-6 text-center text-[12px] text-faint">No matching commands.</p>
              )}
              {filtered.map((entry, index) => {
                const previous = filtered[index - 1];
                const showGroup = !previous || previous.group !== entry.group;
                return (
                  <div key={entry.id}>
                    {showGroup && <p className="label px-3 pb-1 pt-2.5">{entry.group}</p>}
                    <button
                      onMouseEnter={() => setCursor(index)}
                      onClick={() => {
                        setOpen(false);
                        void entry.run();
                      }}
                      className={`flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors ${
                        cursor === index ? "bg-[#171b22]" : "hover:bg-[#13171d]"
                      }`}
                    >
                      <Icon name={entry.icon} size={14} className={cursor === index ? "text-accent" : "text-faint"} />
                      <span className="flex-1 truncate text-[12.5px] text-ink">{entry.label}</span>
                      <span className="truncate font-mono text-[10px] text-faint">{entry.hint}</span>
                    </button>
                  </div>
                );
              })}
            </div>
            <div className="flex items-center gap-3 border-t border-line px-3 py-2 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint">
              <span className="flex items-center gap-1"><KeyHint>↑</KeyHint><KeyHint>↓</KeyHint> navigate</span>
              <span className="flex items-center gap-1"><KeyHint>↵</KeyHint> run</span>
              <span className="ml-auto">NEXUS command</span>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
