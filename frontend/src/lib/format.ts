import type { Severity } from "./types";

export const cx = (...values: (string | false | null | undefined)[]) => values.filter(Boolean).join(" ");

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "—";
  const value = Date.parse(iso);
  if (Number.isNaN(value)) return "—";
  const delta = Date.now() - value;
  const minutes = Math.round(delta / 60_000);
  if (Math.abs(minutes) < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function stamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const value = Date.parse(iso);
  if (Number.isNaN(value)) return "—";
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function clockTime(iso: string): string {
  const value = Date.parse(iso);
  if (Number.isNaN(value)) return "--:--:--";
  return new Date(value).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

export function duration(ms: number): string {
  if (!ms) return "0 ms";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function compact(value: number): string {
  if (value < 1000) return String(value);
  if (value < 1_000_000) return `${(value / 1000).toFixed(value % 1000 === 0 ? 0 : 1)}k`;
  return `${(value / 1_000_000).toFixed(1)}m`;
}

export const severityTone: Record<Severity | string, string> = {
  critical: "text-danger border-danger/40 bg-danger/10",
  high: "text-[#ff9a72] border-[#5a3020] bg-[#ff9a72]/10",
  medium: "text-warn border-warn/30 bg-warn/10",
  low: "text-muted border-line bg-raised",
  info: "text-violet border-violet/30 bg-violet/10",
};

export const severityDot: Record<Severity | string, string> = {
  critical: "#ff6a5f",
  high: "#ff9a72",
  medium: "#f0b45a",
  low: "#8b93a2",
  info: "#9aa7ff",
};

export const statusTone: Record<string, string> = {
  ok: "text-accent",
  passed: "text-accent",
  completed: "text-accent",
  done: "text-accent",
  applied: "text-accent",
  running: "text-violet",
  pending: "text-warn",
  proposed: "text-violet",
  failed: "text-danger",
  error: "text-danger",
  timeout: "text-warn",
  blocked: "text-warn",
  rejected: "text-danger",
  stale: "text-faint",
};

export const agentTone: Record<string, string> = {
  architect: "#9aa7ff",
  backend: "#d7f45a",
  frontend: "#6ee7c7",
  debugging: "#ff9a72",
  security: "#ff6a5f",
  testing: "#f0b45a",
};

export const languageTone: Record<string, string> = {
  python: "#d7f45a",
  typescript: "#9aa7ff",
  javascript: "#f0b45a",
  html: "#ff9a72",
  css: "#6ee7c7",
  json: "#f0b45a",
  markdown: "#8b93a2",
  sql: "#9aa7ff",
  yaml: "#6ee7c7",
  shell: "#8b93a2",
  plaintext: "#5d6470",
};

export function fileIcon(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  const map: Record<string, string> = {
    py: "PY",
    ts: "TS",
    tsx: "TX",
    js: "JS",
    jsx: "JX",
    html: "HT",
    css: "CS",
    json: "{}",
    md: "MD",
    sql: "DB",
    yml: "YM",
    yaml: "YM",
    sh: "SH",
  };
  return map[ext] ?? "··";
}

export function lineCount(content: string): number {
  if (!content) return 0;
  return content.split("\n").length;
}

export function plural(count: number, singular: string, pluralForm?: string): string {
  return `${count} ${count === 1 ? singular : pluralForm ?? `${singular}s`}`;
}
