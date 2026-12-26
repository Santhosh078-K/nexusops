import React from "react";
import { clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: (string | undefined | null | false)[]) {
  return twMerge(clsx(inputs));
}

export interface GlassCardProps extends React.HTMLAttributes<HTMLDivElement> {
  strong?: boolean;
  interactive?: boolean;
  padding?: "none" | "sm" | "md" | "lg";
}

const PADDING_MAP = {
  none: "",
  sm: "p-3.5",
  md: "p-5",
  lg: "p-6",
};

export function GlassCard({
  className,
  strong = false,
  interactive = false,
  padding = "md",
  children,
  ...rest
}: GlassCardProps) {
  return (
    <div
      className={cn(
        strong ? "glass-panel-strong" : "glass-panel",
        "rounded-2xl",
        interactive && "glass-card-interactive",
        PADDING_MAP[padding],
        className
      )}
      {...rest}
    >
      {children}
    </div>
  );
}

export interface GlassMetricCardProps {
  label: string;
  value: string | number;
  icon: React.ElementType;
  accent?: "blue" | "cyan" | "emerald" | "amber" | "rose" | "violet";
  subtext?: string;
  onClick?: () => void;
}

const METRIC_ACCENTS = {
  blue: {
    iconWrap: "from-sky-500/35 to-blue-600/35 border-sky-400/35 text-sky-200 shadow-sky-500/25",
    glow: "hover:border-sky-400/35",
  },
  cyan: {
    iconWrap: "from-cyan-500/35 to-teal-600/35 border-cyan-400/35 text-cyan-200 shadow-cyan-500/25",
    glow: "hover:border-cyan-400/35",
  },
  emerald: {
    iconWrap: "from-emerald-500/35 to-teal-600/35 border-emerald-400/35 text-emerald-200 shadow-emerald-500/25",
    glow: "hover:border-emerald-400/35",
  },
  amber: {
    iconWrap: "from-amber-500/35 to-orange-600/30 border-amber-400/35 text-amber-200 shadow-amber-500/25",
    glow: "hover:border-amber-400/35",
  },
  rose: {
    iconWrap: "from-rose-500/35 to-pink-600/30 border-rose-400/35 text-rose-200 shadow-rose-500/25",
    glow: "hover:border-rose-400/35",
  },
  violet: {
    iconWrap: "from-violet-500/35 to-purple-600/35 border-violet-400/35 text-violet-200 shadow-violet-500/25",
    glow: "hover:border-violet-400/35",
  },
};

export function GlassMetricCard({
  label,
  value,
  icon: Icon,
  accent = "blue",
  subtext,
  onClick,
}: GlassMetricCardProps) {
  const palette = METRIC_ACCENTS[accent];
  const Comp = onClick ? "button" : "div";
  return (
    <Comp
      onClick={onClick}
      className={cn(
        "glass-panel glass-card-interactive rounded-2xl p-4 flex items-center gap-4 text-left w-full",
        palette.glow,
        onClick && "cursor-pointer"
      )}
    >
      <div
        className={cn(
          "h-12 w-12 rounded-xl bg-gradient-to-br border shadow-lg flex items-center justify-center shrink-0",
          palette.iconWrap
        )}
      >
        <Icon size={22} strokeWidth={1.85} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-2xl font-bold tracking-tight text-white leading-none">
          {value}
        </div>
        <div className="text-xs text-slate-300/85 mt-1 truncate">{label}</div>
        {subtext && (
          <div className="text-[10px] text-emerald-300/90 mt-0.5 truncate font-medium">
            {subtext}
          </div>
        )}
      </div>
    </Comp>
  );
}

export function PageHeader({
  title,
  description,
  icon: Icon,
  badge,
  actions,
}: {
  title: string;
  description?: string;
  icon?: React.ElementType;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-5">
      <div className="flex items-start gap-3">
        {Icon && (
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-sky-500/25 to-violet-600/25 border border-sky-400/25 flex items-center justify-center text-sky-300 shrink-0">
            <Icon size={19} strokeWidth={1.8} />
          </div>
        )}
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-xl font-semibold tracking-tight text-white">{title}</h1>
            {badge}
          </div>
          {description && (
            <p className="text-xs text-slate-400 mt-0.5 max-w-2xl">{description}</p>
          )}
        </div>
      </div>
      {actions && <div className="flex items-center gap-2 flex-wrap">{actions}</div>}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  icon: Icon,
  action,
}: {
  title: string;
  description?: string;
  icon?: React.ElementType;
  action?: React.ReactNode;
}) {
  return (
    <div className="py-10 px-4 text-center flex flex-col items-center justify-center gap-2">
      {Icon && (
        <div className="h-11 w-11 rounded-2xl bg-slate-800/60 border border-slate-700/60 flex items-center justify-center text-slate-400 mb-1">
          <Icon size={20} strokeWidth={1.6} />
        </div>
      )}
      <div className="text-sm font-medium text-slate-200">{title}</div>
      {description && (
        <div className="text-xs text-slate-400 max-w-sm leading-relaxed">{description}</div>
      )}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function LoadingSkeleton({
  rows = 3,
  className,
}: {
  rows?: number;
  className?: string;
}) {
  return (
    <div className={cn("space-y-2.5", className)}>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="glass-skeleton h-10 rounded-xl w-full" />
      ))}
    </div>
  );
}
