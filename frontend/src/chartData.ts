/** What the charts and their legends and tables share. Has no chart code, so it is always loaded. */
import { VERDICTS } from "./ui";
import type { Verdict } from "./types";

export interface Series {
  key: string;
  label: string;
  color: string;
  /** Red and green look alike to many people, so one of them also has stripes. */
  striped?: boolean;
}

export const VERDICT_ORDER: Verdict[] = ["verified", "unsupported", "unverified", "failed"];

export const DAY_SERIES: Series[] = [
  ...VERDICT_ORDER.map((key) => ({
    key,
    label: VERDICTS[key].label,
    color: VERDICTS[key].color.replace("bg-", "var(--") + ")",
    striped: key === "unsupported",
  })),
  { key: "not_evaluated", label: "Not evaluated", color: "var(--line)" },
];

export const AGENT_SERIES: Series[] = [
  { key: "claimed", label: "Claimed success", color: "var(--series-2)" },
  { key: "completed", label: "Really completed", color: "var(--series-1)" },
];

/** The server counts days in UTC, so they are shown in UTC too. */
export function formatDay(day: string): string {
  return new Date(day).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function percent(part: number, whole: number): number {
  return whole ? Math.round((100 * part) / whole) : 0;
}
