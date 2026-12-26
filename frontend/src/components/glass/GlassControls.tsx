import React from "react";
import { LoaderCircle } from "lucide-react";
import { cn } from "./GlassCard";

export interface GlassButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  icon?: React.ElementType;
}

const VARIANT_CLASSES = {
  primary:
    "glass-pill-active text-white hover:brightness-110 active:brightness-95 border-white/20",
  secondary:
    "glass-panel text-slate-100 hover:bg-slate-800/60 hover:border-sky-400/35",
  ghost:
    "bg-transparent border border-transparent text-slate-300 hover:text-white hover:bg-slate-800/45",
  danger:
    "bg-rose-500/15 border border-rose-500/35 text-rose-300 hover:bg-rose-500/25 hover:text-rose-200",
};

const SIZE_CLASSES = {
  sm: "px-2.5 py-1.5 text-xs rounded-lg gap-1.5",
  md: "px-3.5 py-2 text-xs rounded-xl gap-2",
  lg: "px-5 py-2.5 text-sm rounded-xl gap-2",
};

export function GlassButton({
  variant = "secondary",
  size = "md",
  loading = false,
  icon: Icon,
  className,
  children,
  disabled,
  ...rest
}: GlassButtonProps) {
  return (
    <button
      disabled={disabled || loading}
      className={cn(
        "inline-flex items-center justify-center font-medium transition-all duration-150 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer",
        VARIANT_CLASSES[variant],
        SIZE_CLASSES[size],
        className
      )}
      {...rest}
    >
      {loading ? (
        <LoaderCircle size={size === "lg" ? 16 : 14} className="animate-spin" />
      ) : (
        Icon && <Icon size={size === "lg" ? 16 : 14} strokeWidth={1.85} />
      )}
      {children}
    </button>
  );
}

export interface GlassInputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  icon?: React.ElementType;
  rightSlot?: React.ReactNode;
}

export const GlassInput = React.forwardRef<HTMLInputElement, GlassInputProps>(
  ({ icon: Icon, rightSlot, className, ...rest }, ref) => (
    <div className="relative flex items-center w-full">
      {Icon && (
        <Icon
          size={15}
          className="absolute left-3 text-slate-400 pointer-events-none"
          strokeWidth={1.8}
        />
      )}
      <input
        ref={ref}
        className={cn(
          "glass-input w-full rounded-xl py-2 text-xs placeholder-slate-400/75",
          Icon ? "pl-9" : "pl-3.5",
          rightSlot ? "pr-16" : "pr-3.5",
          className
        )}
        {...rest}
      />
      {rightSlot && <div className="absolute right-2.5 flex items-center">{rightSlot}</div>}
    </div>
  )
);
GlassInput.displayName = "GlassInput";

export function GlassTable({
  headers,
  children,
  className,
}: {
  headers: React.ReactNode[];
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("glass-panel rounded-2xl overflow-hidden", className)}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-900/45 border-b border-white/10 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              {headers.map((h, idx) => (
                <th key={idx} className="px-4 py-3 font-semibold whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.06]">{children}</tbody>
        </table>
      </div>
    </div>
  );
}

export function StatusIndicator({
  status,
  label,
  pulse = false,
}: {
  status: "online" | "offline" | "warning" | "running" | "neutral" | "error";
  label?: string;
  pulse?: boolean;
}) {
  const styles = {
    online: {
      pill: "bg-emerald-500/15 border-emerald-400/30 text-emerald-300",
      dot: "bg-emerald-400",
    },
    offline: {
      pill: "bg-rose-500/15 border-rose-400/30 text-rose-300",
      dot: "bg-rose-400",
    },
    error: {
      pill: "bg-rose-500/15 border-rose-400/30 text-rose-300",
      dot: "bg-rose-400",
    },
    warning: {
      pill: "bg-amber-500/15 border-amber-400/30 text-amber-300",
      dot: "bg-amber-400",
    },
    running: {
      pill: "bg-sky-500/15 border-sky-400/30 text-sky-300",
      dot: "bg-sky-400",
    },
    neutral: {
      pill: "bg-slate-700/35 border-slate-500/30 text-slate-300",
      dot: "bg-slate-400",
    },
  };
  const cfg = styles[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border text-[11px] font-medium",
        cfg.pill
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", cfg.dot, pulse && "animate-pulse")} />
      {label ?? status}
    </span>
  );
}
