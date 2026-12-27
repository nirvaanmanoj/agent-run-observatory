import { expect, test } from "vitest";
import { matchRoute } from "./router";
import { buildRows, type Row } from "./trace";
import type { TraceEvent } from "./types";

function event(sequence: number, step: string, changes: Partial<TraceEvent> = {}): TraceEvent {
  return {
    event_id: `e${sequence}`,
    sequence,
    type: "step_started",
    step_id: step,
    parent_step_id: null,
    kind: "tool",
    name: step,
    occurred_at: "2026-01-01T00:00:00Z",
    input: null,
    output: null,
    status: null,
    error: null,
    duration_ms: null,
    ...changes,
  };
}

const finish = { type: "step_finished", status: "ok", duration_ms: 5 } as const;
const brief = (rows: Row[]) =>
  rows.map((row) =>
    row.type === "gap"
      ? `gap ${row.first}-${row.last}`
      : `${row.name} ${row.depth} ${row.sequences.join(",")} ${row.status}`,
  );

test("steps are nested and ordered by sequence", () => {
  const events = [
    event(4, "plan", finish),
    event(2, "read", { parent_step_id: "plan" }),
    event(1, "plan"),
    event(3, "read", { ...finish, parent_step_id: "plan" }),
  ];
  expect(brief(buildRows(events, 4))).toEqual(["plan 0 1,4 ok", "read 1 2,3 ok"]);
});

test("every lost event is shown as a gap", () => {
  const events = [event(2, "a"), event(5, "b", finish)];
  expect(brief(buildRows(events, 7))).toEqual([
    "gap 1-1",
    "a 0 2 null",
    "gap 3-4",
    "b 0 5 ok",
    "gap 6-7",
  ]);
  expect(brief(buildRows([], 3))).toEqual(["gap 1-3"]);
  expect(buildRows([], null)).toEqual([]);
});

test("wrong parent IDs cannot cause an endless circle", () => {
  const events = [event(1, "a", { parent_step_id: "b" }), event(2, "b", { parent_step_id: "a" })];
  expect(brief(buildRows(events, 2))).toEqual(["a 0 1 null", "b 1 2 null"]);
});

test("only real IDs match a route", () => {
  const id = "11111111-2222-3333-4444-555555555555";
  expect(matchRoute(`/projects/${id}/runs/${id}`)).toEqual({ page: "run", project: id, run: id });
  expect(matchRoute(`/projects/${id}`)).toEqual({ page: "overview", project: id });
  for (const path of ["/projects/..", `/projects/${id}/keys/${id}`, `/projects/${id}/x`, "/x"]) {
    expect(matchRoute(path)).toEqual({ page: "notFound" });
  }
});
