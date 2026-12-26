import React from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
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
    success: "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]",
    info: "bg-cyan-400 shadow-[0_0_8px_rgba(34,211,238,0.7)]",
    warning: "bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.7)]",
    error: "bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.7)]",
    neutral: "bg-slate-400",
  };

  if (items.length === 0) {
    return (
      <div className="py-8 text-center text-xs text-slate-400">{emptyLabel}</div>
    );
  }

  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li
          key={item.id}
          className="flex items-start justify-between gap-3 py-1.5 border-b border-white/[0.06] last:border-0"
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <span
              className={cn(
                "h-2 w-2 rounded-full mt-1.5 shrink-0",
                dotClass[item.tone ?? "neutral"]
              )}
            />
            <div className="min-w-0">
              <div className="text-xs text-slate-200 truncate">{item.title}</div>
              {item.meta && (
                <div className="text-[11px] text-slate-400 truncate mt-0.5">
                  {item.meta}
                </div>
              )}
            </div>
          </div>
          {item.time && (
            <span className="text-[10px] text-slate-400 shrink-0 mt-0.5">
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
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
          <defs>
            {series.map((s) => (
              <linearGradient key={s.key} id={`grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor={s.color} stopOpacity={0.38} />
                <stop offset="95%" stopColor={s.color} stopOpacity={0.0} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" vertical={false} />
          <XAxis
            dataKey={xKey}
            stroke="#64748b"
            fontSize={10}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            stroke="#64748b"
            fontSize={10}
            tickLine={false}
            axisLine={false}
            allowDecimals={false}
            tickFormatter={(v) => `${v}${ySuffix}`}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: "rgba(9, 15, 34, 0.92)",
              borderColor: "rgba(125, 211, 252, 0.25)",
              borderRadius: "12px",
              fontSize: "11px",
              color: "#e2e8f0",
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
