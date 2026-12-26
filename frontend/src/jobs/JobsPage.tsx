import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Calendar,
  CheckCircle2,
  Clock,
  Cpu,
  Plus,
  RefreshCw,
  RotateCcw,
  Shield,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";
import { getToken } from "../services/api";
import type { User } from "../types";

interface JobsPageProps {
  user: User;
  initialTab?: "jobs" | "schedules" | "windows";
}

interface JobItem {
  id: number;
  job_name: string;
  playbook_id: number | null;
  status: string;
  priority: number;
  target_hosts: string | null;
  started_at: string | null;
  completed_at: string | null;
  execution_duration: number | null;
}

interface JobSummary {
  total_jobs: number;
  queued_jobs: number;
  running_jobs: number;
  successful_jobs: number;
  failed_jobs: number;
  cancelled_jobs: number;
  avg_execution_duration: number;
}

interface ScheduleItem {
  id: number;
  name: string;
  playbook_id: number;
  schedule_type: string;
  schedule_expression: string;
  timezone: string;
  target_group: string | null;
  enabled: boolean;
  next_run_at: string | null;
}

interface WindowItem {
  id: number;
  name: string;
  start_hour_utc: number;
  end_hour_utc: number;
  days_of_week: string;
  is_active: boolean;
}

export function JobsPage({ user, initialTab = "jobs" }: JobsPageProps) {
  const [tab, setTab] = useState<"jobs" | "schedules" | "windows">(initialTab);
  const [summary, setSummary] = useState<JobSummary | null>(null);
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [windows, setWindows] = useState<WindowItem[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const isAdmin = user.role === "administrator";
  const canOperate = isAdmin || user.role === "operator";

  const apiFetch = async (url: string, opts: RequestInit = {}) => {
    const token = getToken();
    const res = await fetch(url, {
      ...opts,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(opts.headers || {}),
      },
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Request failed");
    }
    if (res.status === 204 || res.status === 205) return null;
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = statusFilter ? `?status=${statusFilter}` : "";
      const [sumData, jobsData, schedData, winData] = await Promise.all([
        apiFetch("/api/jobs/summary"),
        apiFetch(`/api/jobs${qs}`),
        apiFetch("/api/schedules"),
        apiFetch("/api/maintenance-windows"),
      ]);
      setSummary(sumData);
      setJobs(jobsData);
      setSchedules(schedData);
      setWindows(winData);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load jobs");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <Terminal size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Job Management &amp; Scheduling</h1>
            <p className="text-xs text-nx-muted">
              Execution queue, real-time job controls, Asia/Kolkata schedules, and maintenance windows.
            </p>
          </div>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary text-xs font-medium border border-nx"
        >
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
          {error}
        </div>
      )}

      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
          {[
            { label: "Total", val: summary.total_jobs, color: "text-nx-text" },
            { label: "Queued", val: summary.queued_jobs, color: "text-amber-400" },
            { label: "Running", val: summary.running_jobs, color: "text-blue-400" },
            { label: "Success", val: summary.successful_jobs, color: "text-emerald-400" },
            { label: "Failed", val: summary.failed_jobs, color: "text-rose-400" },
            { label: "Cancelled", val: summary.cancelled_jobs, color: "text-nx-muted" },
            { label: "Avg Dur", val: `${summary.avg_execution_duration}s`, color: "text-cyan-400" },
          ].map((k) => (
            <div key={k.label} className="p-3.5 rounded-xl bg-nx-surface border border-nx">
              <div className="text-[11px] text-nx-muted">{k.label}</div>
              <div className={`text-lg font-bold mt-0.5 ${k.color}`}>{k.val}</div>
            </div>
          ))}
        </div>
      )}

      <div className="flex gap-2 border-b border-nx pb-2">
        <button
          onClick={() => setTab("jobs")}
          className={`px-4 py-2 rounded-lg text-xs font-medium ${
            tab === "jobs" ? "bg-blue-600/20 text-blue-400 border border-blue-500/30" : "text-nx-muted"
          }`}
        >
          Execution Queue ({jobs.length})
        </button>
        <button
          onClick={() => setTab("schedules")}
          className={`px-4 py-2 rounded-lg text-xs font-medium ${
            tab === "schedules" ? "bg-blue-600/20 text-blue-400 border border-blue-500/30" : "text-nx-muted"
          }`}
        >
          Schedules ({schedules.length})
        </button>
        <button
          onClick={() => setTab("windows")}
          className={`px-4 py-2 rounded-lg text-xs font-medium ${
            tab === "windows" ? "bg-blue-600/20 text-blue-400 border border-blue-500/30" : "text-nx-muted"
          }`}
        >
          Maintenance Windows ({windows.length})
        </button>
      </div>

      {tab === "jobs" && (
        <div className="space-y-3">
          <div className="flex gap-2">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-1.5 rounded-lg bg-nx-surface border border-nx text-xs text-nx-secondary"
            >
              <option value="">All Statuses</option>
              <option value="queued">Queued</option>
              <option value="running">Running</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </div>
          <div className="p-4 rounded-xl bg-nx-surface border border-nx overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-nx text-nx-muted">
                  <th className="pb-2">ID</th>
                  <th className="pb-2">Job</th>
                  <th className="pb-2">Targets</th>
                  <th className="pb-2">Status</th>
                  <th className="pb-2">Duration</th>
                  <th className="pb-2 text-right">Controls</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {loading && jobs.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-nx-muted">
                      Loading execution queue...
                    </td>
                  </tr>
                ) : jobs.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-nx-muted">
                      No jobs match this filter.
                    </td>
                  </tr>
                ) : jobs.map((j) => (
                  <tr key={j.id} className="hover:bg-nx-chip">
                    <td className="py-2.5 text-nx-secondary">#{j.id}</td>
                    <td className="py-2.5 font-medium text-nx-text">{j.job_name}</td>
                    <td className="py-2.5 text-nx-muted">{j.target_hosts || "all"}</td>
                    <td className="py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] ${
                          j.status === "completed" || j.status === "success"
                            ? "bg-emerald-500/20 text-emerald-400"
                            : j.status === "failed"
                            ? "bg-rose-500/20 text-rose-400"
                            : j.status === "running"
                            ? "bg-blue-500/20 text-blue-300"
                            : j.status === "queued"
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-nx-chip text-nx-secondary"
                        }`}
                      >
                        {j.status}
                      </span>
                    </td>
                    <td className="py-2.5 text-nx-muted">
                      {j.execution_duration != null ? `${j.execution_duration.toFixed(1)}s` : "—"}
                    </td>
                    <td className="py-2.5 text-right space-x-2">
                      {canOperate && (j.status === "queued" || j.status === "running") && (
                        <button
                          onClick={async () => {
                            try {
                              setError(null);
                              await apiFetch(`/api/jobs/${j.id}/cancel`, { method: "POST" });
                              await loadAll();
                            } catch (err) {
                              setError(err instanceof Error ? err.message : "Failed to cancel job");
                            }
                          }}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-rose-600/20 text-rose-700 dark:text-rose-300 text-[11px]"
                        >
                          <XCircle size={12} /> Cancel
                        </button>
                      )}
                      {canOperate && (j.status === "failed" || j.status === "cancelled") && (
                        <button
                          onClick={async () => {
                            try {
                              setError(null);
                              await apiFetch(`/api/jobs/${j.id}/retry`, {
                                method: "POST",
                                body: JSON.stringify({ failed_hosts_only: true }),
                              });
                              await loadAll();
                            } catch (err) {
                              setError(err instanceof Error ? err.message : "Failed to retry job");
                            }
                          }}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-amber-600/20 text-amber-700 dark:text-amber-300 text-[11px]"
                        >
                          <RotateCcw size={12} /> Retry Failed
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "schedules" && (
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          {schedules.length === 0 ? (
            <div className="py-8 text-center text-xs text-nx-muted">No schedules configured yet.</div>
          ) : (
            <div className="space-y-2">
              {schedules.map((s) => (
                <div key={s.id} className="p-3 rounded-lg bg-nx-subtle border border-nx flex items-center justify-between text-xs">
                  <div>
                    <div className="font-semibold text-nx-text">{s.name}</div>
                    <div className="text-[11px] text-nx-muted">
                      {s.schedule_type} ({s.schedule_expression}) • {s.timezone}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-[10px] ${s.enabled ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400" : "bg-slate-700 text-nx-muted"}`}>
                      {s.enabled ? "Enabled" : "Disabled"}
                    </span>
                    {canOperate && (
                      <button
                        onClick={async () => {
                          try {
                            setError(null);
                            await apiFetch(`/api/schedules/${s.id}/toggle`, { method: "POST" });
                            await loadAll();
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "Failed to toggle schedule");
                          }
                        }}
                        className="px-2 py-1 rounded bg-nx-chip text-nx-secondary text-[11px]"
                      >
                        Toggle
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "windows" && (
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex justify-between items-center">
            <h3 className="text-xs font-semibold text-nx-text">Approved Maintenance Windows (UTC)</h3>
            {isAdmin && (
              <button
                onClick={async () => {
                  const name = window.prompt("Maintenance Window Name:");
                  if (name) {
                    try {
                      setError(null);
                      await apiFetch("/api/maintenance-windows", {
                        method: "POST",
                        body: JSON.stringify({ name, start_hour_utc: 0, end_hour_utc: 6, days_of_week: "0,1,2,3,4,5,6", is_active: true }),
                      });
                      await loadAll();
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Failed to create maintenance window");
                    }
                  }
                }}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs"
              >
                <Plus size={12} /> Add Window
              </button>
            )}
          </div>
          {windows.length === 0 ? (
            <div className="py-8 text-center text-xs text-nx-muted">No maintenance windows configured yet.</div>
          ) : windows.map((w) => (
            <div key={w.id} className="p-3 rounded-lg bg-nx-subtle border border-nx flex items-center justify-between text-xs">
              <div>
                <div className="font-semibold text-nx-text">{w.name}</div>
                <div className="text-[11px] text-nx-muted">
                  Hours (UTC): {w.start_hour_utc}:00 – {w.end_hour_utc}:00
                </div>
              </div>
              {isAdmin && (
                <button
                  onClick={async () => {
                    try {
                      setError(null);
                      await apiFetch(`/api/maintenance-windows/${w.id}`, { method: "DELETE" });
                      await loadAll();
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Failed to delete maintenance window");
                    }
                  }}
                  className="p-1.5 rounded bg-nx-chip text-rose-700 dark:text-rose-400"
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
