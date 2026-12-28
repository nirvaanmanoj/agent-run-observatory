import { Component, lazy, Suspense, type ReactNode } from "react";
import type { Series } from "./chartData";

export const DailyChart = lazy(() => import("./charts").then((m) => ({ default: m.DailyChart })));
export const AgentsChart = lazy(() => import("./charts").then((m) => ({ default: m.AgentsChart })));

/** For example, a page left open during an update can no longer load the old chart file. */
class ChartBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <p className="text-sm text-muted">
        The chart could not be shown. The table below has the same numbers. Reloading the page may
        help.
      </p>
    );
  }
}

const stripes = (color: string) =>
  `repeating-linear-gradient(135deg, ${color} 0 3px, var(--surface) 3px 4.5px)`;

interface ChartCardProps {
  title: string;
  note: string;
  series: Series[];
  height: number;
  chart: ReactNode;
  children: ReactNode; // the same numbers as a table
}

export function ChartCard({ title, note, series, height, chart, children }: ChartCardProps) {
  return (
    <section className="card">
      <h2 className="font-semibold">{title}</h2>
      <p className="text-sm text-muted">{note}</p>
      <ul className="my-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {series.map(({ key, label, color, striped }) => (
          <li key={key} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className="size-3 rounded-sm"
              style={{ background: striped ? stripes(color) : color }}
            />
            {label}
          </li>
        ))}
      </ul>
      <div style={{ height }}>
        <ChartBoundary>
          <Suspense fallback={<p className="text-sm text-muted">Loading chart…</p>}>{chart}</Suspense>
        </ChartBoundary>
      </div>
      {children}
    </section>
  );
}
