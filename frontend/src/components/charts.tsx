import { useId } from "react";
import { cx } from "../lib/format";

function buildPath(values: number[], width: number, height: number, pad = 2) {
  if (!values.length) return { line: "", area: "" };
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const span = max - min || 1;
  const step = values.length > 1 ? (width - pad * 2) / (values.length - 1) : 0;
  const points = values.map((value, index) => {
    const x = pad + index * step;
    const y = height - pad - ((value - min) / span) * (height - pad * 2);
    return [x, y] as const;
  });
  const line = points.map(([x, y], index) => `${index === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = `${line} L${points[points.length - 1][0].toFixed(2)},${height} L${points[0][0].toFixed(2)},${height} Z`;
  return { line, area };
}

export function Spark({
  values,
  height = 34,
  tone = "#d7f45a",
  width = 120,
  className,
  fill = true,
}: {
  values: number[];
  height?: number;
  tone?: string;
  width?: number;
  className?: string;
  fill?: boolean;
}) {
  const id = useId().replace(/:/g, "");
  const { line, area } = buildPath(values.length ? values : [0, 0], width, height);
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className={cx("h-auto w-full", className)} preserveAspectRatio="none">
      <defs>
        <linearGradient id={`spark-${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={tone} stopOpacity="0.28" />
          <stop offset="100%" stopColor={tone} stopOpacity="0" />
        </linearGradient>
      </defs>
      {fill && <path d={area} fill={`url(#spark-${id})`} />}
      <path d={line} fill="none" stroke={tone} strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function AreaChart({
  values,
  labels,
  height = 160,
  tone = "#d7f45a",
  yLabel,
}: {
  values: number[];
  labels?: string[];
  height?: number;
  tone?: string;
  yLabel?: string;
}) {
  const id = useId().replace(/:/g, "");
  const width = 640;
  const max = Math.max(...values, 1);
  const { line, area } = buildPath(values, width, height - 22, 6);
  const gridLines = [0.25, 0.5, 0.75, 1];
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" preserveAspectRatio="none" role="img" aria-label={yLabel ?? "Trend"}>
        <defs>
          <linearGradient id={`area-${id}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={tone} stopOpacity="0.22" />
            <stop offset="100%" stopColor={tone} stopOpacity="0" />
          </linearGradient>
        </defs>
        {gridLines.map((ratio) => (
          <line
            key={ratio}
            x1="0"
            x2={width}
            y1={(height - 22) * ratio + 4}
            y2={(height - 22) * ratio + 4}
            stroke="#1b1f26"
            strokeWidth="1"
          />
        ))}
        <path d={area} fill={`url(#area-${id})`} />
        <path d={line} fill="none" stroke={tone} strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
      </svg>
      <div className="mt-1 flex items-center justify-between font-mono text-3xs text-faint">
        <span>{labels?.[0] ?? "start"}</span>
        <span className="text-[9px] uppercase tracking-[0.12em]">peak {max}</span>
        <span>{labels?.[labels.length - 1] ?? "now"}</span>
      </div>
    </div>
  );
}

export function Bars({
  data,
  tone = "#d7f45a",
  height = 120,
}: {
  data: { label: string; value: number; tone?: string }[];
  tone?: string;
  height?: number;
}) {
  const max = Math.max(...data.map((item) => item.value), 1);
  return (
    <div className="flex items-end gap-1.5" style={{ height }}>
      {data.map((item) => (
        <div key={item.label} className="group flex h-full flex-1 flex-col justify-end gap-1.5">
          <div
            className="w-full rounded-t-[1px] transition-opacity group-hover:opacity-80"
            style={{
              height: `${Math.max(2, (item.value / max) * 100)}%`,
              background: item.tone ?? tone,
              opacity: item.value ? 0.85 : 0.18,
            }}
            title={`${item.label}: ${item.value}`}
          />
          <span className="truncate text-center font-mono text-[8px] uppercase tracking-wide text-faint">
            {item.label}
          </span>
        </div>
      ))}
    </div>
  );
}

export function Donut({
  segments,
  size = 132,
  thickness = 12,
  centerTop,
  centerBottom,
}: {
  segments: { label: string; value: number; color: string }[];
  size?: number;
  thickness?: number;
  centerTop?: string;
  centerBottom?: string;
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0);
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;
  let cursor = 0;

  return (
    <div className="flex items-center gap-5">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90 shrink-0">
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="#1b1f26" strokeWidth={thickness} />
        {total > 0 &&
          segments.map((segment) => {
            const length = (segment.value / total) * circumference;
            const dash = `${length} ${circumference - length}`;
            const offset = -cursor;
            cursor += length;
            return (
              <circle
                key={segment.label}
                cx={size / 2}
                cy={size / 2}
                r={radius}
                fill="none"
                stroke={segment.color}
                strokeWidth={thickness}
                strokeDasharray={dash}
                strokeDashoffset={offset}
                strokeLinecap="butt"
              />
            );
          })}
      </svg>
      <div className="min-w-0 flex-1">
        {centerTop && (
          <div className="mb-2 flex items-baseline gap-1.5">
            <span className="font-mono text-[20px] font-medium text-ink">{centerTop}</span>
            {centerBottom && <span className="text-[10.5px] text-muted">{centerBottom}</span>}
          </div>
        )}
        <ul className="space-y-1.5">
          {segments.map((segment) => (
            <li key={segment.label} className="flex items-center gap-2 text-[11.5px]">
              <span className="h-1.5 w-1.5 rounded-full" style={{ background: segment.color }} />
              <span className="flex-1 capitalize text-muted">{segment.label}</span>
              <span className="font-mono text-[10.5px] text-ink">{segment.value}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function ActivityStrip({ data }: { data: { date: string; count: number }[] }) {
  const max = Math.max(...data.map((item) => item.count), 1);
  return (
    <div className="flex items-end gap-[3px]">
      {data.map((item) => (
        <div
          key={item.date}
          className="flex-1 rounded-[1px] bg-accent transition-opacity hover:opacity-100"
          style={{
            height: Math.max(3, (item.count / max) * 34),
            opacity: item.count ? 0.3 + (item.count / max) * 0.7 : 0.08,
          }}
          title={`${item.date} · ${item.count} events`}
        />
      ))}
    </div>
  );
}

export function TestStrip({ history }: { history: { passed: number; failed: number; status: string }[] }) {
  if (!history.length) return <p className="text-[11.5px] text-faint">No test runs recorded.</p>;
  return (
    <div className="flex items-center gap-1">
      {history.slice(-18).map((run, index) => (
        <span
          key={index}
          title={`${run.passed} passed · ${run.failed} failed`}
          className="h-5 w-1.5 rounded-[1px]"
          style={{ background: run.failed ? "#ff6a5f" : run.status === "passed" ? "#d7f45a" : "#3a4250" }}
        />
      ))}
    </div>
  );
}
