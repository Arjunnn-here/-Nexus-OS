import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { cx } from "../lib/format";
import type { Execution, TerminalResponse } from "../lib/types";
import { Icon } from "./icons";

interface Line {
  id: number;
  kind: "input" | "output" | "meta" | "error" | "success";
  text: string;
}

const BANNER = [
  "NEXUS terminal · project-scoped, sandboxed",
  "Type 'help' for commands. Nothing here touches the host shell.",
];

export function Terminal({
  projectId,
  entryPath,
  onExecution,
}: {
  projectId: string;
  entryPath?: string | null;
  onExecution?: (execution: Execution) => void;
}) {
  const [lines, setLines] = useState<Line[]>(() =>
    BANNER.map((text, index) => ({ id: index, kind: "meta", text })),
  );
  const [value, setValue] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [cursor, setCursor] = useState(-1);
  const [busy, setBusy] = useState(false);
  const counter = useRef(BANNER.length);
  const scrollRef = useRef<HTMLDivElement>(null);

  const append = (kind: Line["kind"], text: string) => {
    setLines((current) => {
      const next = [...current, { id: counter.current++, kind, text }];
      return next.slice(-400);
    });
  };

  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [lines]);

  const run = async (command: string) => {
    const trimmed = command.trim();
    if (!trimmed || busy) return;
    append("input", trimmed);
    setHistory((current) => [...current, trimmed].slice(-60));
    setCursor(-1);
    setValue("");
    setBusy(true);
    try {
      const response: TerminalResponse = await api.terminal(projectId, trimmed);
      if (response.clear) {
        setLines([]);
        return;
      }
      if (response.output) {
        append(response.status === "ok" ? "output" : response.status === "error" ? "error" : "output", response.output);
      }
      if (response.summary) {
        append(
          "meta",
          `${response.summary.passed}/${response.summary.total} passed · ${response.summary.failed} failed · ${response.summary.duration_ms} ms`,
        );
      } else if (response.duration_ms !== undefined) {
        append("meta", `exit ${response.exit_code ?? "—"} · ${response.duration_ms} ms · ${response.isolation ?? "sandbox"}`);
      }
      if (response.execution_id) {
        try {
          const executions = await api.executions(projectId);
          const found = executions.executions.find((item) => item.id === response.execution_id);
          if (found && onExecution) onExecution(found);
        } catch {
          /* history refresh is best effort */
        }
      }
    } catch (error) {
      append("error", error instanceof Error ? error.message : "Command failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#080a0d]">
      <div className="flex items-center gap-2 border-b border-line px-2.5 py-1.5">
        <Icon name="terminal" size={12} className="text-accent" />
        <span className="label">Terminal</span>
        <div className="ml-auto flex items-center gap-1.5">
          {entryPath && (
            <button
              className="btn btn-ghost btn-xs"
              onClick={() => void run(`run ${entryPath}`)}
              title={`Run ${entryPath}`}
              disabled={busy}
            >
              <Icon name="play" size={9} /> Run entry
            </button>
          )}
          <button className="btn btn-ghost btn-xs" onClick={() => void run("pytest")} disabled={busy}>
            <Icon name="beaker" size={9} /> pytest
          </button>
          <button className="btn btn-ghost btn-xs" onClick={() => setLines([])} title="Clear transcript">
            <Icon name="trash" size={9} />
          </button>
        </div>
      </div>

      <div ref={scrollRef} className="scroll-area flex-1 px-2.5 py-2 font-mono text-[11px] leading-[1.55]">
        {lines.map((line) => (
          <div
            key={line.id}
            className={cx(
              "whitespace-pre-wrap break-words",
              line.kind === "input" && "mt-1 text-ink",
              line.kind === "output" && "text-[#a9b3c1]",
              line.kind === "meta" && "text-faint",
              line.kind === "error" && "text-danger",
              line.kind === "success" && "text-accent",
            )}
          >
            {line.kind === "input" && <span className="mr-1.5 text-accent">›</span>}
            {line.text}
          </div>
        ))}
        {busy && (
          <div className="mt-1 flex items-center gap-1.5 text-faint">
            <span className="h-2.5 w-1.5 animate-pulse2 bg-accent" />
            running…
          </div>
        )}
      </div>

      <form
        className="flex items-center gap-1.5 border-t border-line px-2.5 py-1.5"
        onSubmit={(event) => {
          event.preventDefault();
          void run(value);
        }}
      >
        <span className="font-mono text-[11px] text-accent">›</span>
        <input
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "ArrowUp") {
              event.preventDefault();
              if (!history.length) return;
              const next = cursor < 0 ? history.length - 1 : Math.max(0, cursor - 1);
              setCursor(next);
              setValue(history[next]);
            }
            if (event.key === "ArrowDown") {
              event.preventDefault();
              if (cursor < 0) return;
              const next = cursor + 1;
              if (next >= history.length) {
                setCursor(-1);
                setValue("");
              } else {
                setCursor(next);
                setValue(history[next]);
              }
            }
          }}
          placeholder="help · ls · cat app/store.py · run app/store.py · pytest"
          className="w-full bg-transparent font-mono text-[11px] text-ink placeholder:text-faint focus:outline-none"
          aria-label="Terminal command"
          autoComplete="off"
          spellCheck={false}
        />
        <button type="submit" className="text-faint transition-colors hover:text-accent" disabled={busy} aria-label="Run command">
          <Icon name="arrowRight" size={12} />
        </button>
      </form>
    </div>
  );
}
