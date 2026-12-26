import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useTheme } from "../../theme/ThemeProvider";
import { cn } from "./GlassCard";

export interface ActivityItem {
  id: string | number;
  title: string;
  meta?: string;
  time?: string;
  tone?: "success" | "info" | "warning" | "error" | "neutral";
}

export function ActivityTimeline({
  items,
  emptyLabel = "No recent activity recorded.",
}: {
  items: ActivityItem[];
  emptyLabel?: string;
}) {
  const dotClass = {
    success: "bg-emerald-500 dark:bg-emerald-400",
    info: "bg-sky-500 dark:bg-cyan-400",
    warning: "bg-amber-500 dark:bg-amber-400",
    error: "bg-rose-500 dark:bg-rose-400",
    neutral: "bg-slate-400",
  };

  if (items.length === 0) {
    return (
      <div className="py-8 text-center text-xs text-nx-muted">{emptyLabel}</div>
    );
  }

  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li
          key={item.id}
          className="flex items-start justify-between gap-3 py-1.5 border-b border-nx-divider last:border-0"
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <span
              className={cn(
                "h-2 w-2 rounded-full mt-1.5 shrink-0",
                dotClass[item.tone ?? "neutral"]
              )}
            />
            <div className="min-w-0">
              <div className="text-xs text-nx-text truncate">{item.title}</div>
              {item.meta && (
                <div className="text-[11px] text-nx-muted truncate mt-0.5">
                  {item.meta}
                </div>
              )}
            </div>
          </div>
          {item.time && (
            <span className="text-[10px] text-nx-subtle-text shrink-0 mt-0.5">
              {item.time}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

export interface ResourceSeries {
  key: string;
  label: string;
  color: string;
}

export function ResourceChart({
  data,
  xKey = "label",
  series,
  height = 175,
  ySuffix = "",
}: {
  data: Record<string, string | number>[];
  xKey?: string;
  series: ResourceSeries[];
  height?: number;
  ySuffix?: string;
}) {
  const { isDark } = useTheme();
  const gridColor = isDark ? "rgba(148,163,184,0.14)" : "rgba(15,23,42,0.1)";
  const axisColor = isDark ? "#94a3b8" : "#475569";
  const tooltipBg = isDark ? "rgba(11, 18, 38, 0.94)" : "rgba(255, 255, 255, 0.98)";
  const tooltipBorder = isDark ? "rgba(125, 211, 252, 0.28)" : "rgba(15, 23, 42, 0.14)";
  const tooltipText = isDark ? "#f1f5f9" : "#0f172a";

  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
          <defs>
            {series.map((s) => (
              <linearGradient key={s.key} id={`grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor={s.color} stopOpacity={isDark ? 0.34 : 0.24} />
                <stop offset="95%" stopColor={s.color} stopOpacity={0.0} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke={gridColor} vertical={false} />
          <XAxis
            dataKey={xKey}
            stroke={axisColor}
            fontSize={10}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            stroke={axisColor}
            fontSize={10}
            tickLine={false}
            axisLine={false}
            allowDecimals={false}
            tickFormatter={(v) => `${v}${ySuffix}`}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: tooltipBg,
              borderColor: tooltipBorder,
              borderRadius: "12px",
              fontSize: "11px",
              color: tooltipText,
              backdropFilter: "blur(12px)",
            }}
          />
          {series.map((s) => (
            <Area
              key={s.key}
              type="monotone"
              dataKey={s.key}
              name={s.label}
              stroke={s.color}
              strokeWidth={2.2}
              fill={`url(#grad-${s.key})`}
              dot={false}
              activeDot={{ r: 4, strokeWidth: 0, fill: s.color }}
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
