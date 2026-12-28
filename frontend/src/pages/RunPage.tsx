import { useMemo, useState } from "react";
import { api, useApi } from "../api";
import { buildRows, type Row, type StepRow } from "../trace";
import type { Evaluation, Finding, RunDetail } from "../types";
import {
  Await,
  CLAIMS,
  formatDuration,
  formatTime,
  Notice,
  ruleName,
  Symbol,
  useAction,
  VerdictBadge,
} from "../ui";

export function RunPage({ project, id }: { project: string; id: string }) {
  const path = `/projects/${project}/runs/${id}`;
  const run = useApi<RunDetail>(path);
  const evaluations = useApi<Evaluation[]>(`${path}/evaluations`);
  const { busy, error, run: act } = useAction();
  const reload = () => {
    run.reload();
    evaluations.reload();
  };
  const evaluateAgain = () =>
    act(async () => {
      await api<Evaluation>("POST", `${path}/evaluations`);
      reload();
    });
  return (
    <Await of={run}>
      {(data) => (
        <>
          <header className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-xl font-semibold break-words whitespace-pre-wrap">{data.task}</h1>
              <p className="text-sm break-words text-muted">
                {data.agent_name} · {formatTime(data.started_at)} ·{" "}
                {formatDuration(data.duration_ms)}
                {data.task_key && ` · ${data.task_key}`}
              </p>
            </div>
            {data.status === "running" ? (
              <button className="button" onClick={reload}>
                Refresh
              </button>
            ) : (
              <button className="button" onClick={evaluateAgain} disabled={busy}>
                Evaluate again
              </button>
            )}
          </header>
          {error && <Notice>{error}</Notice>}
          <Await of={evaluations}>{(list) => <Result run={data} evaluations={list} />}</Await>
        </>
      )}
    </Await>
  );
}

/** The claim, the verdict, the findings and the trace. Also used by the public demo. */
export function Result({ run, evaluations }: { run: RunDetail; evaluations: Evaluation[] }) {
  const rows = useMemo(() => buildRows(run.events, run.last_sequence), [run]);
  const [chosen, setChosen] = useState<number | null>(null); // null means the latest
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const [marked, setMarked] = useState<string | null>(null);
  const evaluation = evaluations.find((item) => item.number === chosen) ?? evaluations[0];

  const toggle = (id: string) => {
    const next = new Set(open);
    if (!next.delete(id)) next.add(id);
    setOpen(next);
  };
  const show = (step: StepRow) => {
    setOpen(new Set(open).add(step.id));
    setMarked(step.id);
    document.getElementById(`step-${step.id}`)?.scrollIntoView({ block: "center" });
  };

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <section className="card min-w-0">
          <h2 className="text-sm text-muted">The agent says</h2>
          <p className="mt-1 text-lg font-semibold">{CLAIMS[run.status]}</p>
          {run.final_response && (
            <p className="mt-1 max-h-48 overflow-y-auto text-sm break-words whitespace-pre-wrap">
              {run.final_response}
            </p>
          )}
          {run.error && (
            <p className="mt-1 text-sm break-words whitespace-pre-wrap">Error: {run.error}</p>
          )}
        </section>
        <section className="card min-w-0">
          <h2 className="text-sm text-muted">The evidence says</h2>
          <p className="mt-1">
            <VerdictBadge verdict={evaluation?.verdict ?? null} />
          </p>
          {evaluation && <p className="mt-1 text-sm">{evaluation.reason}</p>}
          {evaluation && (
            <p className="mt-2 text-xs text-muted">
              {evaluation.criteria_version
                ? `Criteria version ${evaluation.criteria_version}`
                : "No criteria"}
              , rules version {evaluation.engine_version}, {formatTime(evaluation.created_at)}
            </p>
          )}
          {evaluations.length > 1 && (
            <label className="mt-2 block text-sm">
              Evaluation history
              <select
                className="field mt-1"
                value={evaluation?.number}
                onChange={(event) => setChosen(Number(event.target.value))}
              >
                {evaluations.map((item, index) => (
                  <option key={item.number} value={item.number}>
                    {`${item.number}: ${item.verdict}${index === 0 ? " (latest)" : ""}`}
                  </option>
                ))}
              </select>
            </label>
          )}
        </section>
      </div>
      {evaluation && <Findings findings={evaluation.findings} rows={rows} show={show} />}
      <section>
        <h2 className="mb-2 font-semibold">
          Trace{" "}
          <span className="text-sm font-normal text-muted">
            {run.events.length} events
            {run.trace_complete === false && ", incomplete"}
          </span>
        </h2>
        {rows.length ? (
          <ol className="card divide-y divide-line p-0">
            {rows.map((row) =>
              row.type === "gap" ? (
                <li key={`gap-${row.first}`} className="bg-page px-4 py-2 text-sm text-muted">
                  {row.first === row.last
                    ? `Event ${row.first} was never received`
                    : `Events ${row.first}–${row.last} were never received`}
                </li>
              ) : (
                <Step
                  key={row.id}
                  step={row}
                  open={open.has(row.id)}
                  marked={marked === row.id}
                  toggle={() => toggle(row.id)}
                />
              ),
            )}
          </ol>
        ) : (
          <p className="text-sm text-muted">No events were recorded.</p>
        )}
      </section>
    </>
  );
}

const SEVERITIES: Record<Finding["severity"], { symbol: string; color: string }> = {
  error: { symbol: "✕", color: "bg-critical" },
  warning: { symbol: "!", color: "bg-warning" },
  info: { symbol: "i", color: "bg-unknown" },
};

interface FindingsProps {
  findings: Finding[];
  rows: Row[];
  show: (step: StepRow) => void;
}

function Findings({ findings, rows, show }: FindingsProps) {
  const stepsOf = (finding: Finding) => {
    const wanted = new Set(finding.events.map((event) => event.sequence));
    return rows
      .filter((row) => row.type === "step")
      .filter((step) => step.sequences.some((sequence) => wanted.has(sequence)));
  };
  return (
    <section>
      <h2 className="mb-2 font-semibold">Findings</h2>
      {findings.length === 0 && <p className="text-sm text-muted">No problems found.</p>}
      <ul className="space-y-2">
        {findings.map((finding, index) => (
          <li key={index} className="card text-sm">
            <h3 className="flex items-center gap-1.5 font-medium">
              <Symbol color={SEVERITIES[finding.severity].color}>
                {SEVERITIES[finding.severity].symbol}
              </Symbol>
              <span className="sr-only">{finding.severity}: </span>
              {ruleName(finding.rule)}
            </h3>
            <p className="mt-1 break-words">{finding.message}</p>
            <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
              {stepsOf(finding).map((step) => (
                <button key={step.id} className="link" onClick={() => show(step)}>
                  {step.name} ({step.sequences.join("–")})
                </button>
              ))}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

interface StepProps {
  step: StepRow;
  open: boolean;
  marked: boolean;
  toggle: () => void;
}

function Step({ step, open, marked, toggle }: StepProps) {
  const state = { ok: "", error: "Error", none: "Never finished" }[step.status ?? "none"];
  return (
    <li
      id={`step-${step.id}`}
      className={marked ? "outline-2 -outline-offset-2 outline-accent" : undefined}
    >
      <button
        aria-expanded={open}
        onClick={toggle}
        className="flex w-full items-baseline gap-3 px-4 py-2 text-left text-sm"
      >
        <span className="w-14 shrink-0 text-xs text-muted tabular-nums">
          {step.sequences.join("–")}
        </span>
        {/* Deep nesting stops indenting, so names stay readable on a phone. */}
        <span
          className="min-w-0 grow break-words"
          style={{ paddingLeft: `${Math.min(step.depth, 6) * 0.75}rem` }}
        >
          {step.name} <span className="text-xs text-muted">{step.kind}</span>
        </span>
        {state && (
          <span className="flex shrink-0 items-center gap-1">
            <Symbol color={step.status === "error" ? "bg-critical" : "bg-warning"}>!</Symbol>
            {state}
          </span>
        )}
        <span className="shrink-0 text-muted tabular-nums">{formatDuration(step.duration)}</span>
      </button>
      {open && (
        <dl className="space-y-2 px-4 pb-3 text-sm">
          <Value name="Input" value={step.input} />
          {step.error ? (
            <Value name="Error" value={step.error} />
          ) : (
            <Value name="Output" value={step.output} />
          )}
        </dl>
      )}
    </li>
  );
}

function Value({ name, value }: { name: string; value: unknown }) {
  return (
    <div>
      <dt className="text-xs text-muted">{name}</dt>
      <dd>
        <pre className="max-h-80 overflow-auto rounded-md bg-page p-2 text-xs break-words whitespace-pre-wrap">
          {value === null
            ? "Not recorded"
            : typeof value === "string"
              ? value
              : JSON.stringify(value, null, 2)}
        </pre>
      </dd>
    </div>
  );
}
