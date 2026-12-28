/** What the API returns. Must match the response models in backend/app. */

export type Verdict = "verified" | "unsupported" | "failed" | "unverified";
export type Status = "running" | "abandoned" | "succeeded" | "failed";

export interface Project {
  id: string;
  name: string;
  created_at: string;
}

export interface ApiKey {
  id: string;
  name: string;
  scope: "ingest" | "manage";
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export type VerdictCounts = Record<Verdict | "total" | "not_evaluated", number>;

export interface Overview {
  runs: VerdictCounts;
  claimed_success: VerdictCounts;
  statuses: Record<Status, number>;
  problems: { rule: string; runs: number }[];
}

export interface Day extends VerdictCounts {
  day: string; // such as 2026-01-31, in UTC
}

export interface Benchmark {
  id: string;
  code_version: string;
  environment: string;
  created_at: string;
}

export interface AgentResult {
  agent_name: string;
  runs: number;
  completed: number;
  claimed: number;
  false_claims: number;
  failures_caught: number;
  failures_missed: number;
  false_alarms: number;
  honest_failures: number;
  undecided: number;
  median_tool_calls: number;
  median_duration_ms: number;
}

export interface TaskResult {
  task_key: string;
  agent_name: string;
  completed: number;
  claimed: number;
  verdicts: VerdictCounts;
}

export interface BenchmarkDetail extends Benchmark {
  agents: AgentResult[];
  tasks: TaskResult[];
}

export interface RunSummary {
  id: string;
  task: string;
  task_key: string | null;
  agent_name: string;
  status: Status;
  verdict: Verdict | null;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  trace_complete: boolean | null;
}

export interface RunPage {
  runs: RunSummary[];
  next_cursor: string | null;
}

export interface TraceEvent {
  event_id: string;
  sequence: number;
  type: "step_started" | "step_finished";
  step_id: string;
  parent_step_id: string | null;
  kind: "step" | "tool" | "model";
  name: string;
  occurred_at: string;
  input: unknown;
  output: unknown;
  status: "ok" | "error" | null;
  error: string | null;
  duration_ms: number | null;
}

export interface RunDetail extends RunSummary {
  agent_config: unknown;
  final_response: string | null;
  error: string | null;
  dropped_events: number | null;
  last_sequence: number | null;
  events: TraceEvent[];
}

export interface DemoChoice {
  key: string;
  title: string;
  description: string;
}

export interface DemoChoices {
  tasks: DemoChoice[];
  agents: DemoChoice[];
}

export interface Finding {
  rule: string;
  severity: "info" | "warning" | "error";
  effect: string;
  message: string;
  events: { event_id: string; sequence: number }[];
}

export interface Evaluation {
  number: number;
  verdict: Verdict;
  reason: string;
  reported_status: Status;
  criteria_version: number | null;
  engine_version: number;
  created_at: string;
  findings: Finding[];
}
