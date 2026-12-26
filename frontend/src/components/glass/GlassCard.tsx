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
        "rounded-2xl text-nx-text",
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
    iconWrap: "bg-sky-500/15 border-sky-500/30 text-sky-600 dark:text-sky-300",
    glow: "hover:border-sky-500/40",
  },
  cyan: {
    iconWrap: "bg-cyan-500/15 border-cyan-500/30 text-cyan-700 dark:text-cyan-300",
    glow: "hover:border-cyan-500/40",
  },
  emerald: {
    iconWrap: "bg-emerald-500/15 border-emerald-500/30 text-emerald-700 dark:text-emerald-300",
    glow: "hover:border-emerald-500/40",
  },
  amber: {
    iconWrap: "bg-amber-500/15 border-amber-500/30 text-amber-700 dark:text-amber-300",
    glow: "hover:border-amber-500/40",
  },
  rose: {
    iconWrap: "bg-rose-500/15 border-rose-500/30 text-rose-700 dark:text-rose-300",
    glow: "hover:border-rose-500/40",
  },
  violet: {
    iconWrap: "bg-violet-500/15 border-violet-500/30 text-violet-700 dark:text-violet-300",
    glow: "hover:border-violet-500/40",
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
          "h-12 w-12 rounded-xl border flex items-center justify-center shrink-0",
          palette.iconWrap
        )}
      >
        <Icon size={22} strokeWidth={1.85} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-2xl font-bold tracking-tight text-nx-text leading-none">
          {value}
        </div>
        <div className="text-xs text-nx-secondary mt-1 truncate">{label}</div>
        {subtext && (
          <div className="text-[10px] text-emerald-700 dark:text-emerald-300 mt-0.5 truncate font-medium">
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
          <div className="h-10 w-10 rounded-xl bg-sky-500/15 border border-sky-500/25 flex items-center justify-center text-sky-600 dark:text-sky-300 shrink-0">
            <Icon size={19} strokeWidth={1.8} />
          </div>
        )}
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-xl font-semibold tracking-tight text-nx-text">{title}</h1>
            {badge}
          </div>
          {description && (
            <p className="text-xs text-nx-muted mt-0.5 max-w-2xl">{description}</p>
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
        <div className="h-11 w-11 rounded-2xl bg-nx-chip border border-nx-border flex items-center justify-center text-nx-muted mb-1">
          <Icon size={20} strokeWidth={1.6} />
        </div>
      )}
      <div className="text-sm font-medium text-nx-text">{title}</div>
      {description && (
        <div className="text-xs text-nx-muted max-w-sm leading-relaxed">{description}</div>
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
