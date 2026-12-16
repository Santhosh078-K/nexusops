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
    blue: "bg-blue-500/15 text-blue-400 border-slate-800/80",
    emerald: "bg-emerald-500/15 text-emerald-400 border-emerald-500/20",
    rose: "bg-rose-500/15 text-rose-400 border-rose-500/20",
    amber: "bg-amber-500/15 text-amber-400 border-amber-500/20",
  };
  return (
    <div className={`p-3.5 rounded-xl bg-[#0b1324] border flex items-center gap-3 ${colors[accent].split(" ").slice(2).join(" ")}`}>
      <div className={`p-2 rounded-lg ${colors[accent].split(" ").slice(0, 2).join(" ")}`}>
        <Icon size={18} strokeWidth={1.75} />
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
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-400">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "offline" || s === "unavailable") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-rose-500/15 text-rose-400">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-slate-800 text-slate-400">
      <AlertTriangle size={11} /> {status}
    </span>
  );
}

export function JobStatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === "completed" || s === "success") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-400">
        <CheckCircle2 size={11} /> {status}
      </span>
    );
  }
  if (s === "running" || s === "queued") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-blue-500/15 text-blue-400">
        <LoaderCircle size={11} className={s === "running" ? "animate-spin" : ""} /> {status}
      </span>
    );
  }
  if (s === "failed") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-rose-500/15 text-rose-400">
        <XCircle size={11} /> {status}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-medium bg-slate-800 text-slate-300">
      {status}
    </span>
  );
}

export function LoadingState({ message = "Loading..." }: { message?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-400">
      <LoaderCircle size={16} className="animate-spin text-blue-400" />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="py-10 text-center space-y-1">
      <div className="text-xs font-semibold text-slate-300">{title}</div>
      {description && <div className="text-[11px] text-slate-500">{description}</div>}
    </div>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
      <AlertTriangle size={14} className="shrink-0" />
      <span>{message}</span>
    </div>
  );
}
