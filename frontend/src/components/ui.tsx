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
    blue: "from-sky-500/25 to-blue-600/25 text-sky-300 border-sky-400/25",
    emerald: "from-emerald-500/25 to-teal-600/25 text-emerald-300 border-emerald-400/25",
    rose: "from-rose-500/25 to-pink-600/25 text-rose-300 border-rose-400/25",
    amber: "from-amber-500/25 to-orange-600/25 text-amber-300 border-amber-400/25",
  };
  return (
    <div className="glass-panel glass-card-interactive p-3.5 rounded-2xl flex items-center gap-3">
      <div
        className={`p-2.5 rounded-xl bg-gradient-to-br border ${colors[accent]}`}
      >
        <Icon size={18} strokeWidth={1.85} />
      </div>
      <div>
        <div className="text-lg font-bold text-white leading-tight">{value}</div>
        <div className="text-[11px] text-slate-400">{label}</div>
      </div>
    </div>
  );
}

export function OSIcon({ os }: { os?: string | null }) {
  const isWin = (os || "").toLowerCase().includes("win");
  return isWin ? (
    <Monitor size={15} className="text-sky-400" strokeWidth={1.75} />
  ) : (
    <Terminal size={15} className="text-amber-400" strokeWidth={1.75} />
  );
}

export function HostStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "online" || s === "available") {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/15 border border-emerald-400/25 text-emerald-300">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "offline" || s === "unavailable") {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-rose-500/15 border border-rose-400/25 text-rose-300">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-slate-700/40 border border-slate-500/30 text-slate-300">
      <AlertTriangle size={11} /> {status}
    </span>
  );
}

export function JobStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "completed" || s === "success") {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/15 border border-emerald-400/25 text-emerald-300">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "running" || s === "queued") {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-sky-500/15 border border-sky-400/25 text-sky-300">
        <LoaderCircle size={11} className={s === "running" ? "animate-spin" : ""} /> {status}
      </span>
    );
  }
  if (s === "failed") {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-rose-500/15 border border-rose-400/25 text-rose-300">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-medium bg-slate-700/40 border border-slate-500/30 text-slate-300">
      {status}
    </span>
  );
}

export function LoadingState({ message = "Loading..." }: { message?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-400">
      <LoaderCircle size={16} className="animate-spin text-sky-400" />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="py-10 text-center space-y-1">
      <div className="text-xs font-semibold text-slate-200">{title}</div>
      {description && <div className="text-[11px] text-slate-400">{description}</div>}
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-400/30 text-rose-200 text-xs flex items-center gap-2 backdrop-blur-md">
      <AlertTriangle size={14} className="shrink-0 text-rose-400" />
      <span>{message}</span>
    </div>
  );
}
