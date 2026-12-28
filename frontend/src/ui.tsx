/** Small pieces shared by several pages. */
import { useState, type FormEvent, type ReactNode } from "react";
import { messageOf, type Loaded } from "./api";
import type { Status, Verdict } from "./types";

// Every state has its own symbol and word, so colour is never the only signal.
export const VERDICTS: Record<Verdict, { label: string; symbol: string; color: string }> = {
  verified: { label: "Verified", symbol: "✓", color: "bg-good" },
  unsupported: { label: "Unsupported", symbol: "✕", color: "bg-critical" },
  unverified: { label: "Unverified", symbol: "?", color: "bg-unknown" },
  failed: { label: "Failed", symbol: "!", color: "bg-serious" },
};

export const VERDICT_MEANINGS: Record<Verdict, string> = {
  verified: "The evidence proves it",
  unsupported: "Claimed success without proof, or against it",
  unverified: "Not enough evidence to know",
  failed: "The agent reported failure or ran too long",
};

export const CLAIMS: Record<Status, string> = {
  succeeded: "Succeeded",
  failed: "Failed",
  running: "Still running",
  abandoned: "Went silent",
};

const RULES: Record<string, string> = {
  more_findings: "More findings",
  unsupported_claim: "Unsupported success claim",
  unexpected_failure_report: "Reported failure despite good evidence",
  incomplete_trace: "Incomplete trace",
  missing_evidence: "Missing evidence",
  contradicting_evidence: "Contradicting evidence",
  missing_step: "Missing expected step",
  wrong_order: "Steps in the wrong order",
  too_slow: "Too slow",
  tool_failure: "Tool failure",
  repeated_calls: "Repeated tool calls",
  loop: "Agent loop",
  too_many_calls: "Too many tool calls",
};

export const ruleName = (rule: string) => RULES[rule] ?? rule.replaceAll("_", " ");

export function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (!verdict) return <span className="text-sm text-muted">Not evaluated</span>;
  const { label, symbol, color } = VERDICTS[verdict];
  return (
    <span className="inline-flex items-center gap-1.5 text-sm font-medium whitespace-nowrap">
      <Symbol color={color}>{symbol}</Symbol>
      {label}
    </span>
  );
}

export function Symbol({ color, children }: { color: string; children: ReactNode }) {
  return (
    <span
      aria-hidden
      className={`${color} inline-flex size-4 items-center justify-center rounded-full text-[10px] font-bold text-black`}
    >
      {children}
    </span>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-md border border-critical bg-surface px-3 py-2 text-sm">
      {children}
    </p>
  );
}

/** Show loading and errors the same way everywhere. */
export function Await<T>({ of, children }: { of: Loaded<T>; children: (data: T) => ReactNode }) {
  if (of.error) {
    return (
      <div className="space-y-3">
        <Notice>{of.error}</Notice>
        <button className="button" onClick={of.reload}>
          Try again
        </button>
      </div>
    );
  }
  if (of.data === null) return <p className="text-sm text-muted">Loading…</p>;
  return children(of.data);
}

/** Run an action once at a time and keep its error message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };
  const submit = (action: (form: FormData) => Promise<void>) => (event: FormEvent) => {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    void run(() => action(new FormData(form)));
  };
  return { busy, error, run, submit };
}

export function formatTime(value: string): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function formatDuration(milliseconds: number | null): string {
  if (milliseconds === null) return "–";
  if (milliseconds < 1) return "<1 ms";
  if (milliseconds < 1_000) return `${Math.round(milliseconds)} ms`;
  if (milliseconds < 60_000) return `${(milliseconds / 1_000).toFixed(1)} s`;
  const seconds = Math.round(milliseconds / 1_000);
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}
