export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type TaskStatus = "pending" | "running" | "done" | "blocked";

export interface SandboxStatus {
  configured_mode: string;
  tier: "guarded" | "docker" | "unavailable";
  docker_available: boolean;
  docker_version: string | null;
  docker_error: string;
  isolation_label: string;
  timeout_seconds: number;
  memory_mb: number;
  caveats: string[];
}

export interface LlmStatus {
  configured: boolean;
  engine: string;
  model?: string;
  base_url?: string;
  note?: string;
}

export interface HealthResponse {
  status: string;
  version: string;
  engine: string;
  llm: LlmStatus;
  sandbox: SandboxStatus;
  counts: { projects: number; files: number };
}

export interface Project {
  id: string;
  name: string;
  slug: string;
  description: string;
  prompt: string;
  blueprint: string;
  status: string;
  health: number;
  progress: number;
  engine: string;
  is_sample: number;
  created_at: string;
  updated_at: string;
  file_count?: number;
  issue_count?: number;
  task_summary?: Record<string, number>;
}

export interface FileRow {
  id: string;
  path: string;
  language: string;
  size: number;
  updated_at: string;
}

export interface ProjectFile extends FileRow {
  project_id: string;
  content: string;
}

export interface Task {
  id: string;
  project_id: string;
  run_id: string | null;
  title: string;
  description: string;
  agent: string;
  status: TaskStatus;
  priority: number;
  created_at: string;
  updated_at: string;
}

export interface Issue {
  id: string;
  project_id: string;
  file_path: string;
  line: number;
  column: number;
  severity: Severity;
  category: string;
  rule: string;
  title: string;
  message: string;
  root_cause: string;
  suggestion: string;
  status: string;
  created_at: string;
}

export interface Proposal {
  id: string;
  project_id: string;
  run_id: string | null;
  issue_id: string | null;
  file_path: string;
  agent: string;
  kind: "patch" | "create";
  base_content: string;
  proposed_content: string;
  diff: string;
  rationale: string;
  confidence: number;
  status: "proposed" | "applied" | "rejected" | "superseded" | "stale";
  created_at: string;
  applied_at: string | null;
}

export interface AgentRun {
  id: string;
  project_id: string;
  mission: string;
  status: "running" | "completed" | "failed";
  engine: string;
  mode: string;
  summary: string;
  stats: Record<string, number>;
  degraded: number;
  created_at: string;
  finished_at: string | null;
}

export interface AgentMessage {
  id: string;
  run_id: string;
  project_id: string;
  agent: string;
  phase: string;
  kind: "finding" | "review" | "decision" | "patch" | "test" | "summary" | "warning" | string;
  title: string;
  content: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AgentDefinition {
  key: string;
  name: string;
  focus: string;
  accent: string;
}

export interface Execution {
  id: string;
  project_id: string;
  file_path: string;
  language: string;
  status: "ok" | "error" | "timeout" | "blocked";
  exit_code: number | null;
  stdout: string;
  stderr: string;
  duration_ms: number;
  isolation: string;
  kind: string;
  blocked_reason?: string;
  truncated?: boolean;
  timed_out?: boolean;
  created_at: string;
}

export interface TestCase {
  name: string;
  status: "passed" | "failed" | "error" | "skipped" | "xfail" | "xpass";
  target?: string;
  kind?: string;
}

export interface TestRun {
  id: string;
  project_id: string;
  file_path: string;
  status: string;
  total: number;
  passed: number;
  failed: number;
  duration_ms: number;
  output: string;
  cases: TestCase[];
  isolation?: string;
  created_at: string;
}

export interface Snapshot {
  id: string;
  project_id: string;
  label: string;
  message: string;
  kind: string;
  files_count: number;
  lines_count: number;
  created_at: string;
}

export interface EventRecord {
  id: string;
  project_id: string;
  type: string;
  title: string;
  detail: string;
  created_at: string;
}

export interface Metrics {
  file_count: number;
  line_count: number;
  languages: { language: string; files: number; lines: number }[];
  has_readme: boolean;
  has_tests: boolean;
}

export interface Overview {
  project: Project;
  files: FileRow[];
  tasks: Task[];
  issues: Issue[];
  proposals: Proposal[];
  runs: AgentRun[];
  messages: AgentMessage[];
  executions: Execution[];
  events: EventRecord[];
  test_run: TestRun | null;
  metrics: Metrics;
  agents: AgentDefinition[];
  sandbox: SandboxStatus;
  llm: LlmStatus;
}

export interface GraphNode {
  id: string;
  label: string;
  kind: string;
  path?: string;
  meta?: string;
  [key: string]: unknown;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: string;
  label?: string;
}

export interface GraphSet {
  nodes: GraphNode[];
  edges: GraphEdge[];
  summary: Record<string, number>;
}

export interface GraphResponse {
  project: Project;
  dependency: GraphSet;
  api: GraphSet;
  database: GraphSet;
}

export interface Analytics {
  project: Project;
  metrics: Metrics;
  health: number;
  issues: {
    total: number;
    open: number;
    fixed: number;
    by_severity: Record<Severity, number>;
    by_category: Record<string, number>;
    hotspots: { path: string; count: number }[];
  };
  tasks: { total: number; by_status: Record<TaskStatus, number>; completion: number };
  agents: { runs: number; completed: number; failed: number; degraded: number; proposals: number; applied: number };
  execution: { total: number; by_status: Record<string, number>; avg_duration_ms: number };
  tests: {
    runs: number;
    latest: TestRun | null;
    pass_rate: number | null;
    history: { id: string; status: string; total: number; passed: number; failed: number; created_at: string }[];
  };
  snapshots: number;
  activity: { date: string; count: number }[];
}

export interface PreviewMeta {
  available: boolean;
  entry: string | null;
  url: string | null;
  assets: { scripts: string[]; styles: string[] };
  note: string;
}

export interface SearchHit {
  file_id: string;
  path: string;
  line: number;
  text: string;
}

export interface TerminalResponse {
  output: string;
  status: string;
  exit_code?: number | null;
  duration_ms?: number;
  isolation?: string;
  summary?: { total: number; passed: number; failed: number; duration_ms: number };
  execution_id?: string;
  clear?: boolean;
  command: string;
}
