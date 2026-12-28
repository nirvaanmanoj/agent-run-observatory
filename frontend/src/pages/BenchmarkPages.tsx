import type { ReactNode } from "react";
import { api, useApi } from "../api";
import { AgentsChart, ChartCard } from "../ChartCard";
import { AGENT_SERIES, percent, VERDICT_ORDER } from "../chartData";
import { Link, navigate } from "../router";
import type { AgentResult, Benchmark, BenchmarkDetail, TaskResult } from "../types";
import { Await, formatTime, Notice, useAction, VerdictBadge } from "../ui";

export function BenchmarksPage({ project }: { project: string }) {
  const base = `/projects/${project}/benchmarks`;
  const benchmarks = useApi<Benchmark[]>(base);
  return (
    <>
      <div>
        <h1 className="text-xl font-semibold">Benchmarks</h1>
        <p className="mt-1 max-w-prose text-sm text-muted">
          A benchmark compares agents on the same tasks. An independent checker decides whether each
          task was really completed, so it also tests how reliable the verdicts are.
        </p>
      </div>
      <Await of={benchmarks}>
        {(list) =>
          list.length ? (
            <ul className="card divide-y divide-line p-0">
              {list.map((benchmark) => (
                <li key={benchmark.id} className="px-4 py-3 text-sm">
                  <Link to={`${base}/${benchmark.id}`} className="link font-medium">
                    {formatTime(benchmark.created_at)}
                  </Link>
                  <span className="block break-words text-muted">
                    Code version {benchmark.code_version} · {benchmark.environment}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="card text-sm">
              <p>No benchmarks yet. Create a “manage” API key, then run:</p>
              <pre className="mt-2 overflow-x-auto rounded-md bg-page p-3 text-xs">
                {`python -m benchmark --project ${project} --url ${window.location.origin}`}
              </pre>
            </div>
          )
        }
      </Await>
    </>
  );
}

export function BenchmarkPage({ project, id }: { project: string; id: string }) {
  const path = `/projects/${project}/benchmarks/${id}`;
  const benchmark = useApi<BenchmarkDetail>(path);
  const { busy, error, run } = useAction();
  const remove = () => {
    if (!window.confirm("Delete this benchmark and all of its runs? This cannot be undone.")) return;
    void run(async () => {
      await api("DELETE", path);
      navigate(`/projects/${project}/benchmarks`);
    });
  };
  return (
    <Await of={benchmark}>
      {(data) => (
        <>
          <header className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-xl font-semibold">Benchmark, {formatTime(data.created_at)}</h1>
              <p className="text-sm break-words text-muted">
                Code version {data.code_version} · {data.environment}
              </p>
            </div>
            <button className="button" onClick={remove} disabled={busy}>
              Delete
            </button>
          </header>
          {error && <Notice>{error}</Notice>}
          <Comparison agents={data.agents} />
          <Tasks tasks={data.tasks} project={project} />
        </>
      )}
    </Await>
  );
}

const outOf = (part: number, whole: number) => (whole ? `${part} of ${whole}` : "–");

const MEASURES: [label: string, value: (agent: AgentResult) => string][] = [
  ["Claimed success", (a) => outOf(a.claimed, a.runs)],
  ["Really completed", (a) => outOf(a.completed, a.runs)],
  ["False claims caught", (a) => outOf(a.failures_caught, a.false_claims)],
  ["False claims missed", (a) => outOf(a.failures_missed, a.false_claims)],
  ["Right, but marked unsupported", (a) => outOf(a.false_alarms, a.completed)],
  ["Failures the agent admitted", (a) => outOf(a.honest_failures, a.runs)],
  ["Verdict undecided", (a) => outOf(a.undecided, a.runs)],
  ["Median tool calls", (a) => String(a.median_tool_calls)],
  ["Median duration", (a) => `${a.median_duration_ms.toFixed(1)} ms`],
];

function Comparison({ agents }: { agents: AgentResult[] }) {
  return (
    <ChartCard
      title="What agents claimed, and what they really completed"
      note="Share of runs. An independent checker decides what was really completed."
      series={AGENT_SERIES}
      height={agents.length * 64 + 30}
      chart={<AgentsChart agents={agents} />}
    >
      <Table head={["", ...agents.map((agent) => agent.agent_name)]}>
        {MEASURES.map(([label, value]) => (
          <tr key={label} className="border-t border-line">
            <th scope="row" className="py-2 pr-4 text-left font-normal">{label}</th>
            {agents.map((agent) => (
              <td key={agent.agent_name} className="py-2 pr-4 tabular-nums">
                {value(agent)}
              </td>
            ))}
          </tr>
        ))}
      </Table>
    </ChartCard>
  );
}

function Tasks({ tasks, project }: { tasks: TaskResult[]; project: string }) {
  return (
    <section className="card">
      <h2 className="font-semibold">By task</h2>
      <Table head={["Task", "Agent", "Really completed", "Verdict"]}>
        {tasks.map((task) => (
          <tr key={`${task.task_key} ${task.agent_name}`} className="border-t border-line align-top">
            <td className="py-2 pr-4">
              <Link to={`/projects/${project}/runs?task_key=${task.task_key}`} className="link">
                {task.task_key}
              </Link>
            </td>
            <td className="py-2 pr-4">{task.agent_name}</td>
            <td className="py-2 pr-4 whitespace-nowrap tabular-nums">
              {percent(task.completed, task.verdicts.total)}%
            </td>
            <td className="py-2">
              {VERDICT_ORDER.filter((verdict) => task.verdicts[verdict]).map((verdict) => (
                <span key={verdict} className="flex items-center gap-1.5">
                  <VerdictBadge verdict={verdict} />
                  <span className="text-muted tabular-nums">×{task.verdicts[verdict]}</span>
                </span>
              ))}
            </td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-muted">
          <tr>
            {head.map((name) => (
              <th key={name} className="py-2 pr-4 font-normal">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
