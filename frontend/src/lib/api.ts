import type {
  AgentMessage,
  AgentRun,
  Analytics,
  EventRecord,
  Execution,
  GraphResponse,
  HealthResponse,
  Issue,
  Overview,
  PreviewMeta,
  Project,
  ProjectFile,
  Proposal,
  SearchHit,
  Snapshot,
  Task,
  TerminalResponse,
  TestRun,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, init: RequestInit = {}, timeoutMs = 45_000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(path, {
      ...init,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.headers ?? {}),
      },
    });
    if (!response.ok) {
      let detail = `Request failed with HTTP ${response.status}.`;
      try {
        const payload = await response.json();
        if (typeof payload?.detail === "string") detail = payload.detail;
        else if (Array.isArray(payload?.detail)) {
          detail = payload.detail.map((item: { msg?: string }) => item.msg ?? "invalid input").join("; ");
        }
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(response.status, detail);
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError(0, "The server did not answer in time.");
    }
    throw new ApiError(0, "The NEXUS API is unreachable. Start the backend on 127.0.0.1:8000.");
  } finally {
    window.clearTimeout(timer);
  }
}

const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

/** True when the failure means the API could not answer: no connection, timeout, or a proxy/server fault. */
export function isUnreachable(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status === 0 || error.status >= 500;
}

export const api = {
  repair: (id: string, use_ai: boolean, apply: boolean) =>
    request<{ status: string; changed: string[]; before: { passed: boolean; output: string }; after?: { passed: boolean; output: string } }>(`/api/projects/${id}/repair`, json({ use_ai, apply }), 300000),

  health: () => request<HealthResponse>("/api/health"),

  listProjects: () => request<{ projects: Project[]; count: number }>("/api/projects"),

  createProject: (prompt: string, name?: string) =>
    request<{
      project: Project;
      blueprint: { name: string; kind: string; engine: string; notes: string[]; files: { path: string }[] };
      degraded: boolean;
      notes: string[];
    }>("/api/projects", json({ prompt, name: name || undefined }), 180000),

  project: (id: string) => request<{ project: Project }>(`/api/projects/${id}`),

  updateProject: (id: string, body: { name?: string; description?: string; status?: string }) =>
    request<{ project: Project }>(`/api/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  deleteProject: (id: string) => request<{ deleted: string }>(`/api/projects/${id}`, { method: "DELETE" }),

  overview: (id: string) => request<Overview>(`/api/projects/${id}/overview`),

  scan: (id: string) => request<{ issues: Issue[]; health: number }>(`/api/projects/${id}/scan`, { method: "POST" }),

  tasks: (id: string) => request<{ tasks: Task[]; summary: Record<string, number> }>(`/api/projects/${id}/tasks`),

  updateTask: (id: string, taskId: string, status: string) =>
    request<{ task: Task; project: Project }>(`/api/projects/${id}/tasks/${taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),

  files: (id: string) => request<{ files: ProjectFile[]; count: number }>(`/api/projects/${id}/files`),

  file: (id: string, fileId: string) => request<{ file: ProjectFile }>(`/api/projects/${id}/files/${fileId}`),

  createFile: (id: string, path: string, content = "") =>
    request<{ file: ProjectFile; project: Project }>(`/api/projects/${id}/files`, json({ path, content })),

  updateFile: (id: string, fileId: string, body: { path?: string; content?: string }) =>
    request<{ file: ProjectFile; project: Project }>(`/api/projects/${id}/files/${fileId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  deleteFile: (id: string, fileId: string) =>
    request<{ deleted: string; project: Project }>(`/api/projects/${id}/files/${fileId}`, { method: "DELETE" }),

  search: (id: string, q: string) =>
    request<{ results: SearchHit[]; total: number; truncated: boolean }>(
      `/api/projects/${id}/search?q=${encodeURIComponent(q)}`,
    ),

  replace: (id: string, body: { query: string; replacement: string; case_sensitive?: boolean; paths?: string[] }) =>
    request<{ changed: { path: string; replacements: number }[]; total: number }>(
      `/api/projects/${id}/search-replace`,
      json(body),
    ),

  startRun: (id: string, mission: string, use_ai = true) =>
    request<{ accepted: boolean; mission: string }>(`/api/projects/${id}/agents/runs`, json({ mission, use_ai })),

  runs: (id: string) => request<{ runs: AgentRun[] }>(`/api/projects/${id}/agents/runs`),

  run: (id: string, runId: string) =>
    request<{ run: AgentRun; messages: AgentMessage[] }>(`/api/projects/${id}/agents/runs/${runId}`),

  proposals: (id: string, status?: string) =>
    request<{ proposals: Proposal[] }>(
      `/api/projects/${id}/proposals${status ? `?status=${encodeURIComponent(status)}` : ""}`,
    ),

  applyProposal: (id: string, proposalId: string) =>
    request<{ proposal: Proposal; project: Project }>(`/api/projects/${id}/proposals/${proposalId}/apply`, {
      method: "POST",
    }),

  rejectProposal: (id: string, proposalId: string, reason = "") =>
    request<{ proposal: Proposal }>(`/api/projects/${id}/proposals/${proposalId}/reject`, json({ reason })),

  issues: (id: string, status?: string) =>
    request<{ issues: Issue[]; summary: Record<string, number>; count: number }>(
      `/api/projects/${id}/issues${status ? `?status=${status}` : ""}`,
    ),

  dismissIssue: (id: string, issueId: string) =>
    request<{ project: Project }>(`/api/projects/${id}/issues/${issueId}/dismiss`, { method: "POST" }),

  generateTests: (id: string, path: string) =>
    request<{ file: ProjectFile; cases: { name: string }[]; skipped: string[]; target: string }>(
      `/api/projects/${id}/tests/generate`,
      json({ path }),
    ),

  runTests: (id: string, timeout?: number) =>
    request<{ test_run: TestRun }>(`/api/projects/${id}/tests/run`, json({ timeout }), 60_000),

  tests: (id: string) => request<{ latest: TestRun | null; runs: TestRun[] }>(`/api/projects/${id}/tests`),

  execute: (id: string, path: string, argv: string[] = [], timeout?: number) =>
    request<{ execution: Execution }>(`/api/projects/${id}/execute`, json({ path, argv, timeout }), 60_000),

  executions: (id: string) => request<{ executions: Execution[] }>(`/api/projects/${id}/executions`),

  terminal: (id: string, command: string) =>
    request<TerminalResponse>(`/api/projects/${id}/terminal`, json({ command }), 60_000),

  previewMeta: (id: string) => request<PreviewMeta>(`/api/projects/${id}/preview/meta`),

  snapshots: (id: string) => request<{ snapshots: Snapshot[] }>(`/api/projects/${id}/snapshots`),

  createSnapshot: (id: string, label: string, message = "") =>
    request<{ snapshot: Snapshot }>(`/api/projects/${id}/snapshots`, json({ label, message })),

  restoreSnapshot: (id: string, snapshotId: string) =>
    request<{ restored_files: number; project: Project }>(
      `/api/projects/${id}/snapshots/${snapshotId}/restore`,
      { method: "POST" },
    ),

  deleteSnapshot: (id: string, snapshotId: string) =>
    request<{ deleted: string }>(`/api/projects/${id}/snapshots/${snapshotId}`, { method: "DELETE" }),

  graph: (id: string) => request<GraphResponse>(`/api/projects/${id}/graph`),

  analytics: (id: string) => request<Analytics>(`/api/projects/${id}/analytics`),

  events: (id: string) => request<{ events: EventRecord[] }>(`/api/projects/${id}/events`),

  exportUrl: (id: string) => `/api/projects/${id}/export`,
};
