/** The only file that imports Recharts. It is loaded when a chart is first shown. */
import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AGENT_SERIES, DAY_SERIES, formatDay, percent, type Series } from "./chartData";
import type { AgentResult, Day } from "./types";

const TICK = { fill: "var(--muted)", fontSize: 12 };
const HOVER = { fill: "var(--line)", opacity: 0.4 };

interface Hovered<Row> {
  active?: boolean;
  payload?: readonly { payload?: unknown }[];
  children: (row: Row) => ReactNode;
}

/** Always shows text, never HTML, because agent names come from traces. */
function Hint<Row>({ active, payload, children }: Hovered<Row>) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  return <div className="card p-3 text-sm shadow-lg">{children(row)}</div>;
}

function Lines({ series, value }: { series: Series[]; value: (key: string) => string | null }) {
  return series.map(({ key, label, color }) => {
    const shown = value(key);
    return (
      shown && (
        <p key={key} className="flex items-center gap-2">
          <span aria-hidden className="h-0.5 w-3" style={{ background: color }} />
          <strong className="font-semibold">{shown}</strong> <span className="text-muted">{label}</span>
        </p>
      )
    );
  });
}

export function DailyChart({ days }: { days: Day[] }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={days} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
        <defs>
          {DAY_SERIES.filter(({ striped }) => striped).map(({ key, color }) => (
            <pattern
              key={key}
              id={`stripes-${key}`}
              width="5"
              height="5"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect width="5" height="5" fill={color} />
              <rect width="1.5" height="5" fill="var(--surface)" />
            </pattern>
          ))}
        </defs>
        <CartesianGrid vertical={false} stroke="var(--line)" />
        <XAxis
          dataKey="day"
          tickFormatter={formatDay}
          tick={TICK}
          tickLine={false}
          axisLine={{ stroke: "var(--line)" }}
          minTickGap={24}
        />
        <YAxis allowDecimals={false} width={36} tick={TICK} tickLine={false} axisLine={false} />
        <Tooltip
          cursor={HOVER}
          isAnimationActive={false}
          content={({ active, payload }) => (
            <Hint<Day> active={active} payload={payload}>
              {(day) => (
                <>
                  <p className="mb-1 text-muted">{formatDay(day.day)}</p>
                  {day.total === 0 && <p>No runs</p>}
                  <Lines
                    series={DAY_SERIES}
                    value={(key) => String(day[key as keyof Day] || "") || null}
                  />
                </>
              )}
            </Hint>
          )}
        />
        {DAY_SERIES.map(({ key, label, color, striped }) => (
          <Bar
            key={key}
            dataKey={key}
            name={label}
            stackId="runs"
            fill={striped ? `url(#stripes-${key})` : color}
            stroke="var(--surface)" // a gap between the parts, not an outline
            maxBarSize={24}
            isAnimationActive={false}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function AgentsChart({ agents }: { agents: AgentResult[] }) {
  const rows = agents.map((agent) => ({
    agent,
    name: agent.agent_name,
    claimed: percent(agent.claimed, agent.runs),
    completed: percent(agent.completed, agent.runs),
  }));
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={rows} layout="vertical" barGap={2} margin={{ top: 0, right: 44, bottom: 0, left: 0 }}>
        <CartesianGrid horizontal={false} stroke="var(--line)" />
        <XAxis
          type="number"
          domain={[0, 100]}
          ticks={[0, 25, 50, 75, 100]}
          tickFormatter={(value: number) => `${value}%`}
          tick={TICK}
          tickLine={false}
          axisLine={false}
        />
        <YAxis
          type="category"
          dataKey="name"
          width={96}
          tick={{ ...TICK, fill: "var(--ink)" }}
          tickLine={false}
          axisLine={{ stroke: "var(--line)" }}
        />
        <Tooltip
          cursor={HOVER}
          isAnimationActive={false}
          content={({ active, payload }) => (
            <Hint<(typeof rows)[number]> active={active} payload={payload}>
              {({ agent }) => (
                <>
                  <p className="mb-1 text-muted">{agent.agent_name}</p>
                  <Lines
                    series={AGENT_SERIES}
                    value={(key) => `${agent[key as "claimed" | "completed"]} of ${agent.runs}`}
                  />
                </>
              )}
            </Hint>
          )}
        />
        {AGENT_SERIES.map(({ key, label, color }) => (
          <Bar
            key={key}
            dataKey={key}
            name={label}
            fill={color}
            radius={[0, 4, 4, 0]}
            maxBarSize={20}
            isAnimationActive={false}
          >
            <LabelList
              dataKey={key}
              position="right"
              formatter={(value) => `${String(value)}%`}
              fill="var(--ink)"
              fontSize={12}
            />
          </Bar>
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
