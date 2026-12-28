import { useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { Link, navigate } from "../router";
import type { DemoChoice, DemoChoices, Evaluation, RunDetail, RunSummary } from "../types";
import { Await, formatTime, Notice, useAction } from "../ui";
import { Result } from "./RunPage";
import { RunTable } from "./RunsPage";

const API = "/public/demo";

function DemoLayout({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto max-w-5xl px-4 pb-16">
      <header className="flex items-center justify-between gap-3 py-4">
        <Link to="/demo" className="font-semibold">
          Agent Run Observatory <span className="font-normal text-muted">demo</span>
        </Link>
        <Link to="/" className="button">
          Log in
        </Link>
      </header>
      <main className="space-y-6">{children}</main>
    </div>
  );
}

export function DemoPage() {
  const choices = useApi<DemoChoices>(`${API}/choices`);
  const recent = useApi<RunSummary[]>(`${API}/runs`);
  return (
    <DemoLayout>
      <div>
        <h1 className="text-2xl font-semibold">Did the agent really do it?</h1>
        <p className="mt-1 max-w-prose text-sm text-muted">
          Give one of two agents a small task. It does the work now, then says whether it
          succeeded. Compare that with what the recorded evidence shows. Both agents are scripted and
          use no AI model.
        </p>
      </div>
      <Await of={choices}>{(data) => <Choose {...data} />}</Await>
      <section>
        <h2 className="mb-2 font-semibold">Recent demo runs</h2>
        <Await of={recent}>
          {(runs) =>
            runs.length ? (
              <RunTable runs={runs} base="/demo/runs" />
            ) : (
              <p className="text-sm text-muted">No runs yet. Start the first one.</p>
            )
          }
        </Await>
      </section>
    </DemoLayout>
  );
}

function Choose({ tasks, agents }: DemoChoices) {
  const [task, setTask] = useState(tasks[0]?.key);
  const [agent, setAgent] = useState(agents.at(-1)?.key); // the careless one shows the most
  const { busy, error, run } = useAction();
  const start = () =>
    run(async () => {
      const { id } = await api<{ id: string }>("POST", `${API}/runs`, { task, agent });
      navigate(`/demo/runs/${id}`);
    });
  return (
    <section className="card space-y-4">
      <Options name="Agent" choices={agents} chosen={agent} choose={setAgent} />
      <Options name="Task" choices={tasks} chosen={task} choose={setTask} />
      {error && <Notice>{error}</Notice>}
      <button className="button-primary" onClick={() => void start()} disabled={busy}>
        {busy ? "Running…" : "Run the agent"}
      </button>
    </section>
  );
}

interface OptionsProps {
  name: string;
  choices: DemoChoice[];
  chosen: string | undefined;
  choose: (key: string) => void;
}

function Options({ name, choices, chosen, choose }: OptionsProps) {
  return (
    <fieldset>
      <legend className="mb-2 font-semibold">{name}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {choices.map(({ key, title, description }) => (
          <label
            key={key}
            className={`flex cursor-pointer gap-2 rounded-md border p-3 text-sm ${chosen === key ? "border-accent" : "border-line"}`}
          >
            <input
              type="radio"
              name={name}
              className="mt-0.5 shrink-0"
              checked={chosen === key}
              onChange={() => choose(key)}
            />
            <span>
              <span className="font-medium">{title}</span>
              <span className="block text-muted">{description}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function DemoRunPage({ id }: { id: string }) {
  const run = useApi<RunDetail>(`${API}/runs/${id}`);
  const evaluations = useApi<Evaluation[]>(`${API}/runs/${id}/evaluations`);
  return (
    <DemoLayout>
      <Link to="/demo" className="link text-sm">
        ← Try another task or agent
      </Link>
      <Await of={run}>
        {(data) => (
          <>
            <header>
              <h1 className="text-xl font-semibold break-words">{data.task}</h1>
              <p className="text-sm text-muted">
                {data.agent_name} · {formatTime(data.started_at)}
              </p>
            </header>
            <Await of={evaluations}>{(list) => <Result run={data} evaluations={list} />}</Await>
          </>
        )}
      </Await>
    </DemoLayout>
  );
}
