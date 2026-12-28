import { useApi } from "../api";
import { ChartCard, DailyChart } from "../ChartCard";
import { DAY_SERIES, formatDay, VERDICT_ORDER as ORDER } from "../chartData";
import { Link } from "../router";
import type { Day, Overview, RunPage } from "../types";
import { Await, ruleName, Symbol, VERDICT_MEANINGS, VERDICTS } from "../ui";
import { RunTable } from "./RunsPage";

export function OverviewPage({ project }: { project: string }) {
  const overview = useApi<Overview>(`/projects/${project}/analytics/overview`);
  const recent = useApi<RunPage>(`/projects/${project}/runs?limit=5`);
  return (
    <Await of={overview}>
      {(data) =>
        data.runs.total === 0 ? (
          <GettingStarted project={project} />
        ) : (
          <>
            <Claims data={data} />
            <Verdicts data={data} project={project} />
            <Daily project={project} />
            <Problems data={data} />
            <section>
              <div className="mb-2 flex items-baseline justify-between">
                <h2 className="font-semibold">Recent runs</h2>
                <Link to={`/projects/${project}/runs`} className="link text-sm">
                  All runs
                </Link>
              </div>
              <Await of={recent}>{(page) => <RunTable runs={page.runs} base={`/projects/${project}/runs`} />}</Await>
            </section>
          </>
        )
      }
    </Await>
  );
}

function Claims({ data }: { data: Overview }) {
  const { total, verified } = data.claimed_success;
  return (
    <section className="card">
      <h2 className="text-sm text-muted">Success claims that the evidence proves</h2>
      <p className="mt-1 text-4xl font-semibold">
        {verified} <span className="text-xl font-normal text-muted">of {total}</span>
      </p>
      <p className="mt-1 text-sm text-muted">
        Agents reported success in {total} of {data.runs.total} stored runs.
      </p>
    </section>
  );
}

function Verdicts({ data, project }: { data: Overview; project: string }) {
  const waiting = data.runs.not_evaluated;
  return (
    <section>
      <h2 className="mb-2 font-semibold">Verdicts for all {data.runs.total} runs</h2>
      <div aria-hidden className="mb-3 flex h-2.5 gap-0.5 overflow-hidden rounded">
        {ORDER.filter((verdict) => data.runs[verdict]).map((verdict) => (
          <div
            key={verdict}
            title={`${VERDICTS[verdict].label}: ${data.runs[verdict]}`}
            className={VERDICTS[verdict].color}
            style={{ flexGrow: data.runs[verdict] }}
          />
        ))}
        {waiting > 0 && <div className="bg-line" style={{ flexGrow: waiting }} />}
      </div>
      <ul className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {ORDER.map((verdict) => (
          <li key={verdict} className="card">
            <Link to={`/projects/${project}/runs?verdict=${verdict}`} className="block">
              <span className="flex items-center gap-1.5 text-sm">
                <Symbol color={VERDICTS[verdict].color}>{VERDICTS[verdict].symbol}</Symbol>
                {VERDICTS[verdict].label}
              </span>
              <span className="mt-1 block text-2xl font-semibold">{data.runs[verdict]}</span>
              <span className="block text-xs text-muted">{VERDICT_MEANINGS[verdict]}</span>
            </Link>
          </li>
        ))}
      </ul>
      {waiting > 0 && (
        <p className="mt-2 text-sm text-muted">
          {waiting} not evaluated yet, because they are still running or went silent.
        </p>
      )}
    </section>
  );
}

function Daily({ project }: { project: string }) {
  const days = useApi<Day[]>(`/projects/${project}/analytics/daily`);
  return (
    <Await of={days}>
      {(all) => (
        <ChartCard
          title="Verdicts by day"
          note="Runs by the day they started (UTC), for the last 30 days."
          series={DAY_SERIES}
          height={220}
          chart={<DailyChart days={all} />}
        >
          <details className="mt-3 text-sm">
            <summary className="link cursor-pointer">Show as a table</summary>
            <div className="overflow-x-auto">
              <table className="mt-2 w-full text-right tabular-nums">
                <thead className="text-muted">
                  <tr>
                    <th className="py-1 text-left font-normal">Day</th>
                    {DAY_SERIES.map(({ key, label }) => (
                      <th key={key} className="py-1 pl-4 font-normal">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {all
                    .filter((day) => day.total)
                    .map((day) => (
                      <tr key={day.day} className="border-t border-line">
                        <th scope="row" className="py-1 text-left font-normal">{formatDay(day.day)}</th>
                        {DAY_SERIES.map(({ key }) => (
                          <td key={key} className="py-1 pl-4">
                            {day[key as keyof Day]}
                          </td>
                        ))}
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </details>
        </ChartCard>
      )}
    </Await>
  );
}

function Problems({ data }: { data: Overview }) {
  if (!data.problems.length) return null;
  return (
    <section>
      <h2 className="mb-2 font-semibold">Problems found</h2>
      <div className="card overflow-x-auto p-0">
        <table className="w-full text-left text-sm">
          <thead className="text-muted">
            <tr>
              <th className="px-4 py-2 font-normal">Problem</th>
              <th className="px-4 py-2 text-right font-normal">Runs affected</th>
            </tr>
          </thead>
          <tbody>
            {data.problems.map(({ rule, runs }) => (
              <tr key={rule} className="border-t border-line">
                <td className="px-4 py-2">{ruleName(rule)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{runs}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function GettingStarted({ project }: { project: string }) {
  return (
    <section className="card space-y-3 text-sm">
      <h2 className="text-base font-semibold">No runs yet</h2>
      <ol className="list-inside list-decimal space-y-1">
        <li>
          <Link to={`/projects/${project}/keys`} className="link">
            Create an API key
          </Link>{" "}
          for your agent.
        </li>
        <li>Record a run with the Python SDK:</li>
      </ol>
      <pre className="overflow-x-auto rounded-md bg-page p-3 text-xs">{EXAMPLE}</pre>
    </section>
  );
}

const EXAMPLE = `with Client(api_key="aro_...", url="${window.location.origin}") as client:
    with client.run(task="Fix the bug", agent_name="fixer") as run:
        with run.tool("run_tests") as step:
            step.output = {"passed": True}
        run.response = "Fixed"`;
