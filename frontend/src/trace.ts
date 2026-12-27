/** Turn the flat list of events into the rows of the trace view. */
import type { TraceEvent } from "./types";

export interface StepRow {
  type: "step";
  id: string;
  depth: number;
  kind: TraceEvent["kind"];
  name: string;
  input: unknown;
  output: unknown;
  status: "ok" | "error" | null; // null if no finish event arrived
  error: string | null;
  duration: number | null;
  sequences: number[];
}

export interface GapRow {
  type: "gap";
  first: number;
  last: number;
}

export type Row = StepRow | GapRow;

export function buildRows(events: TraceEvent[], lastSequence: number | null): Row[] {
  const rows: Row[] = [];
  const steps = new Map<string, StepRow>();
  let expected = 1;
  for (const event of [...events].sort((a, b) => a.sequence - b.sequence)) {
    if (event.sequence > expected) {
      rows.push({ type: "gap", first: expected, last: event.sequence - 1 });
    }
    expected = event.sequence + 1;
    let step = steps.get(event.step_id);
    if (!step) {
      // Look only at earlier steps, so wrong parent IDs cannot create an endless circle.
      const parent = event.parent_step_id ? steps.get(event.parent_step_id) : undefined;
      step = {
        type: "step",
        id: event.step_id,
        depth: parent ? parent.depth + 1 : 0,
        kind: event.kind,
        name: event.name,
        input: event.input,
        output: null,
        status: null,
        error: null,
        duration: null,
        sequences: [],
      };
      steps.set(event.step_id, step);
      rows.push(step);
    }
    step.sequences.push(event.sequence);
    if (event.type === "step_finished") {
      step.output = event.output;
      step.status = event.status;
      step.error = event.error;
      step.duration = event.duration_ms;
    }
  }
  if (lastSequence !== null && lastSequence >= expected) {
    rows.push({ type: "gap", first: expected, last: lastSequence });
  }
  return rows;
}
