import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  LoaderCircle,
  Monitor,
  Terminal,
  XCircle,
} from "lucide-react";

export function StatCard({
  label,
  value,
  icon: Icon,
  accent = "blue",
}: {
  label: string;
  value: string | number;
  icon: React.ElementType;
  accent?: "blue" | "emerald" | "rose" | "amber";
}) {
  const colors = {
    blue: "nx-badge-info",
    emerald: "nx-badge-success",
    rose: "nx-badge-error",
    amber: "nx-badge-warn",
  };
  return (
    <div className="glass-panel glass-card-interactive p-3.5 rounded-2xl flex items-center gap-3">
      <div className={`p-2.5 rounded-xl border ${colors[accent]}`}>
        <Icon size={18} strokeWidth={1.85} />
      </div>
      <div>
        <div className="text-lg font-bold text-nx-text leading-tight">{value}</div>
        <div className="text-[11px] text-nx-muted">{label}</div>
      </div>
    </div>
  );
}

export function OSIcon({ os }: { os?: string | null }) {
  const isWin = (os || "").toLowerCase().includes("win");
  return isWin ? (
    <Monitor size={15} className="text-sky-600 dark:text-sky-400" strokeWidth={1.75} />
  ) : (
    <Terminal size={15} className="text-amber-600 dark:text-amber-400" strokeWidth={1.75} />
  );
}

export function HostStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "online" || s === "available") {
    return (
      <span className="nx-badge-success inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "offline" || s === "unavailable") {
    return (
      <span className="nx-badge-error inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="nx-badge-neutral inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
      <AlertTriangle size={11} /> {status}
    </span>
  );
}

export function JobStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "completed" || s === "success") {
    return (
      <span className="nx-badge-success inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "running" || s === "queued") {
    return (
      <span className="nx-badge-info inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
        <LoaderCircle size={11} className={s === "running" ? "animate-spin" : ""} /> {status}
      </span>
    );
  }
  if (s === "failed") {
    return (
      <span className="nx-badge-error inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="nx-badge-neutral inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] font-medium">
      {status}
    </span>
  );
}

export function LoadingState({ message = "Loading..." }: { message?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-xs text-nx-muted">
      <LoaderCircle size={16} className="animate-spin text-sky-600 dark:text-sky-400" />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="py-10 text-center space-y-1">
      <div className="text-xs font-semibold text-nx-text">{title}</div>
      {description && <div className="text-[11px] text-nx-muted">{description}</div>}
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="nx-badge-error p-3.5 rounded-xl border text-xs flex items-center gap-2 backdrop-blur-md">
      <AlertTriangle size={14} className="shrink-0" />
      <span>{message}</span>
    </div>
  );
}
