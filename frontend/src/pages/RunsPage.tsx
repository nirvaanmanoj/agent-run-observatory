import type { FormEvent } from "react";
import { useApi } from "../api";
import { Link, navigate, useLocation } from "../router";
import type { RunPage, RunSummary } from "../types";
import { Await, CLAIMS, formatDuration, formatTime, VerdictBadge, VERDICTS } from "../ui";

const FILTERS = ["search", "status", "verdict", "task_key"];

/** The filters live in the address, so a filtered list can be bookmarked and Back works. */
export function RunsPage({ project }: { project: string }) {
  const { search } = useLocation();
  const params = new URLSearchParams(search);
  const url = `/projects/${project}/runs`;
  const page = useApi<RunPage>(url + search);

  const apply = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const chosen = new URLSearchParams();
    for (const name of FILTERS) {
      const value = String(form.get(name) ?? "").trim();
      if (value) chosen.set(name, value);
    }
    navigate(chosen.size ? `${url}?${chosen}` : url);
  };
  const older = (cursor: string) => {
    const next = new URLSearchParams(search);
    next.set("cursor", cursor);
    return `${url}?${next}`;
  };
  const filtered = FILTERS.some((name) => params.has(name));

  return (
    <>
      <h1 className="text-xl font-semibold">Runs</h1>
      {/* The key resets the fields when the address changes, for example with Back. */}
      <form key={search} onSubmit={apply} className="grid grid-cols-2 items-end gap-2 lg:flex">
        <label className="col-span-2 text-sm lg:grow">
          Search task or agent
          <input
            className="field mt-1"
            name="search"
            type="search"
            maxLength={200}
            defaultValue={params.get("search") ?? ""}
          />
        </label>
        <label className="text-sm">
          Agent says
          <select className="field mt-1" name="status" defaultValue={params.get("status") ?? ""}>
            <option value="">Any</option>
            {Object.entries(CLAIMS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Verdict
          <select className="field mt-1" name="verdict" defaultValue={params.get("verdict") ?? ""}>
            <option value="">Any</option>
            {Object.entries(VERDICTS).map(([value, { label }]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Task key
          <input
            className="field mt-1"
            name="task_key"
            maxLength={100}
            defaultValue={params.get("task_key") ?? ""}
          />
        </label>
        <button className="button-primary">Apply</button>
      </form>
      <Await of={page}>
        {({ runs, next_cursor }) => (
          <>
            {runs.length ? (
              <RunTable runs={runs} base={url} />
            ) : (
              <p className="text-sm text-muted">
                {filtered ? "No runs match these filters." : "No runs yet."}
              </p>
            )}
            <div className="flex gap-4 text-sm">
              {filtered && (
                <Link to={url} className="link">
                  Clear filters
                </Link>
              )}
              {params.has("cursor") && (
                <button className="link" onClick={() => window.history.back()}>
                  ← Back
                </button>
              )}
              {next_cursor && (
                <Link to={older(next_cursor)} className="link">
                  Older runs →
                </Link>
              )}
            </div>
          </>
        )}
      </Await>
    </>
  );
}

// On a phone, the other columns move below the task so that the verdict is always visible.
const ALWAYS_SHOWN = new Set(["Task", "Verdict"]);
const WIDE_ONLY = "max-sm:hidden";

/** "base" is the address of the list, such as /projects/ID/runs. */
export function RunTable({ runs, base }: { runs: RunSummary[]; base: string }) {
  return (
    <div className="card overflow-x-auto p-0">
      <table className="w-full text-left text-sm">
        <thead className="text-muted">
          <tr>
            {["Task", "Agent says", "Verdict", "Started", "Took"].map((name) => (
              <th
                key={name}
                className={`px-4 py-2 font-normal whitespace-nowrap ${ALWAYS_SHOWN.has(name) ? "" : WIDE_ONLY}`}
              >
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id} className="border-t border-line align-top">
              <td className="px-4 py-2 sm:min-w-48">
                <Link to={`${base}/${run.id}`} className="link">
                  <span className="line-clamp-2 break-words [overflow-wrap:anywhere]">{run.task || "(no description)"}</span>
                </Link>
                <span className="text-xs break-words text-muted">{run.agent_name}</span>
                <span className="block text-xs text-muted sm:hidden">
                  Says: {CLAIMS[run.status]}
                  <br />
                  {formatTime(run.started_at)}
                </span>
              </td>
              <td className={`px-4 py-2 whitespace-nowrap ${WIDE_ONLY}`}>{CLAIMS[run.status]}</td>
              <td className="px-4 py-2">
                <VerdictBadge verdict={run.verdict} />
                {run.trace_complete === false && (
                  <span className="block text-xs text-muted">Incomplete trace</span>
                )}
              </td>
              <td className={`px-4 py-2 whitespace-nowrap ${WIDE_ONLY}`}>
                {formatTime(run.started_at)}
              </td>
              <td className={`px-4 py-2 whitespace-nowrap tabular-nums ${WIDE_ONLY}`}>
                {formatDuration(run.duration_ms)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
