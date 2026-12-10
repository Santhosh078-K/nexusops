import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Cpu,
  Database,
  FileText,
  Monitor,
  Package,
  Play,
  RefreshCw,
  Server,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import {
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fetchDashboardStats } from "../services/api";
import type { DashboardStats } from "../types";
import type { NavSection } from "../layouts/AppLayout";

interface DashboardPageProps {
  onNavigate: (section: NavSection) => void;
}

export function DashboardPage({ onNavigate }: DashboardPageProps) {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>("");

  const loadStats = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchDashboardStats();
      setStats(data);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadStats();
  }, [loadStats]);

  if (loading && !stats) {
    return (
      <div className="flex items-center justify-center h-64 text-slate-400 text-sm">
        Loading infrastructure overview...
      </div>
    );
  }

  if (error || !stats) {
    return (
      <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-sm">
        Failed to load dashboard: {error || "Unknown error"}
      </div>
    );
  }

  const onlinePct =
    stats.total_hosts > 0
      ? ((stats.online_hosts / stats.total_hosts) * 100).toFixed(1)
      : "0.0";
  const offlinePct =
    stats.total_hosts > 0
      ? ((stats.offline_hosts / stats.total_hosts) * 100).toFixed(1)
      : "0.0";
  const winPct =
    stats.total_hosts > 0
      ? ((stats.windows_hosts / stats.total_hosts) * 100).toFixed(1)
      : "0.0";
  const linPct =
    stats.total_hosts > 0
      ? ((stats.linux_hosts / stats.total_hosts) * 100).toFixed(1)
      : "0.0";

  const healthData = [
    { name: "Online", value: stats.online_hosts || 0, color: "#10b981" },
    { name: "Offline", value: stats.offline_hosts || 0, color: "#f43f5e" },
    {
      name: "Unknown",
      value: stats.total_hosts === 0 ? 1 : stats.unknown_hosts,
      color: "#334155",
    },
  ];

  const distData = [
    { name: "Windows", value: stats.windows_hosts, color: "#3b82f6" },
    { name: "Linux", value: stats.linux_hosts, color: "#10b981" },
  ];

  const jobChartData = [
    {
      label: "Current",
      success: stats.successful_jobs,
      failed: stats.failed_jobs,
      running: stats.active_jobs,
    },
  ];

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-lg bg-blue-500/10 border border-blue-500/20 text-blue-400">
            <Activity size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white leading-tight">
              Dashboard
            </h1>
            <p className="text-xs text-slate-400">
              IT Infrastructure Overview &amp; Automation Control
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-[11px] text-slate-400 flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            Last Updated: {lastUpdated || "Just now"}
          </span>
          <button
            onClick={loadStats}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium transition-colors"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
            Refresh
          </button>
        </div>
      </div>

      {/* 6 KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3">
        <div className="p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-blue-500/15 text-blue-400">
            <Server size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Total Hosts</div>
            <div className="text-xl font-bold text-white">{stats.total_hosts}</div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-[#0b1324] border border-emerald-500/20 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-emerald-500/15 text-emerald-400">
            <CheckCircle2 size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Online</div>
            <div className="flex items-baseline gap-1.5">
              <span className="text-xl font-bold text-white">{stats.online_hosts}</span>
              <span className="text-[11px] text-emerald-400">{onlinePct}%</span>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-[#0b1324] border border-rose-500/20 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-rose-500/15 text-rose-400">
            <AlertCircle size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Offline</div>
            <div className="flex items-baseline gap-1.5">
              <span className="text-xl font-bold text-white">{stats.offline_hosts}</span>
              <span className="text-[11px] text-rose-400">{offlinePct}%</span>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-sky-500/15 text-sky-400">
            <Monitor size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Windows</div>
            <div className="flex items-baseline gap-1.5">
              <span className="text-xl font-bold text-white">{stats.windows_hosts}</span>
              <span className="text-[11px] text-sky-400">{winPct}%</span>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-indigo-500/15 text-indigo-400">
            <Terminal size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Linux</div>
            <div className="flex items-baseline gap-1.5">
              <span className="text-xl font-bold text-white">{stats.linux_hosts}</span>
              <span className="text-[11px] text-indigo-400">{linPct}%</span>
            </div>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-[#0b1324] border border-cyan-500/20 flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-cyan-500/15 text-cyan-400">
            <Cpu size={20} />
          </div>
          <div>
            <div className="text-[11px] text-slate-400">Active Jobs</div>
            <div className="text-xl font-bold text-white">{stats.active_jobs}</div>
          </div>
        </div>
      </div>

      {/* Middle Row: Infrastructure Health | Job Statistics | Quick Actions */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Infrastructure Health */}
        <div className="lg:col-span-4 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <h3 className="text-xs font-semibold text-slate-200 mb-3">
            Infrastructure Health
          </h3>
          <div className="flex items-center justify-around">
            <div className="relative h-32 w-32">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={healthData}
                    dataKey="value"
                    innerRadius={42}
                    outerRadius={56}
                    stroke="none"
                  >
                    {healthData.map((entry, idx) => (
                      <Cell key={idx} fill={entry.color} />
                    ))}
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-lg font-bold text-white">{onlinePct}%</span>
                <span className="text-[10px] text-emerald-400">Healthy</span>
              </div>
            </div>
            <div className="space-y-2 text-xs">
              <div className="flex items-center justify-between gap-6">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
                  Online
                </span>
                <span className="font-semibold text-white">{stats.online_hosts}</span>
              </div>
              <div className="flex items-center justify-between gap-6">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-rose-500" />
                  Offline
                </span>
                <span className="font-semibold text-white">{stats.offline_hosts}</span>
              </div>
              <div className="flex items-center justify-between gap-6">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-slate-600" />
                  Unknown
                </span>
                <span className="font-semibold text-white">{stats.unknown_hosts}</span>
              </div>
            </div>
          </div>
        </div>

        {/* Job Statistics */}
        <div className="lg:col-span-5 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-semibold text-slate-200">
              Job Statistics
            </h3>
            <div className="flex items-center gap-3 text-[11px]">
              <span className="flex items-center gap-1 text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-400" /> Success
              </span>
              <span className="flex items-center gap-1 text-rose-400">
                <span className="h-2 w-2 rounded-full bg-rose-400" /> Failed
              </span>
              <span className="flex items-center gap-1 text-blue-400">
                <span className="h-2 w-2 rounded-full bg-blue-400" /> Running
              </span>
            </div>
          </div>
          <div className="h-36">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={jobChartData}>
                <XAxis dataKey="label" stroke="#64748b" fontSize={11} />
                <YAxis stroke="#64748b" fontSize={11} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#1e293b",
                    fontSize: "12px",
                  }}
                />
                <Line type="monotone" dataKey="success" stroke="#10b981" strokeWidth={2} />
                <Line type="monotone" dataKey="failed" stroke="#f43f5e" strokeWidth={2} />
                <Line type="monotone" dataKey="running" stroke="#3b82f6" strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Quick Actions */}
        <div className="lg:col-span-3 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 flex flex-col justify-between">
          <h3 className="text-xs font-semibold text-slate-200 mb-3">
            Quick Actions
          </h3>
          <div className="grid grid-cols-3 gap-2">
            <button
              onClick={() => onNavigate("playbooks")}
              className="p-3 rounded-lg bg-blue-600/20 hover:bg-blue-600/30 border border-blue-500/30 flex flex-col items-center gap-1.5 text-[11px] font-medium text-blue-200 transition-colors"
            >
              <Play size={16} className="text-blue-400" />
              Run Playbook
            </button>
            <button
              onClick={() => onNavigate("deployments")}
              className="p-3 rounded-lg bg-sky-600/15 hover:bg-sky-600/25 border border-sky-500/25 flex flex-col items-center gap-1.5 text-[11px] font-medium text-sky-200 transition-colors"
            >
              <Package size={16} className="text-sky-400" />
              Deploy Software
            </button>
            <button
              onClick={() => onNavigate("monitoring")}
              className="p-3 rounded-lg bg-emerald-600/15 hover:bg-emerald-600/25 border border-emerald-500/25 flex flex-col items-center gap-1.5 text-[11px] font-medium text-emerald-200 transition-colors"
            >
              <ShieldCheck size={16} className="text-emerald-400" />
              Server Audit
            </button>
          </div>
          <button
            onClick={() => onNavigate("reports")}
            className="mt-2 w-full py-2 rounded-lg bg-slate-800/80 hover:bg-slate-800 border border-slate-700/80 flex items-center justify-center gap-2 text-xs font-medium text-slate-200 transition-colors"
          >
            <FileText size={14} className="text-blue-400" />
            View Reports
          </button>
        </div>
      </div>

      {/* Bottom Row: Host Distribution | Recent Jobs */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <h3 className="text-xs font-semibold text-slate-200 mb-3">
            Host Distribution
          </h3>
          {stats.total_hosts === 0 ? (
            <div className="h-36 flex items-center justify-center text-xs text-slate-500">
              No hosts in inventory yet.
            </div>
          ) : (
            <div className="flex items-center justify-around">
              <div className="relative h-32 w-32">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={distData}
                      dataKey="value"
                      innerRadius={40}
                      outerRadius={54}
                      stroke="none"
                    >
                      {distData.map((entry, idx) => (
                        <Cell key={idx} fill={entry.color} />
                      ))}
                    </Pie>
                  </PieChart>
                </ResponsiveContainer>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-lg font-bold text-white">{stats.total_hosts}</span>
                  <span className="text-[10px] text-slate-400">Total Hosts</span>
                </div>
              </div>
              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between gap-4">
                  <span className="flex items-center gap-2 text-slate-300">
                    <span className="h-2.5 w-2.5 rounded-full bg-blue-500" />
                    Windows
                  </span>
                  <span className="text-white font-semibold">
                    {stats.windows_hosts} ({winPct}%)
                  </span>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <span className="flex items-center gap-2 text-slate-300">
                    <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />
                    Linux
                  </span>
                  <span className="text-white font-semibold">
                    {stats.linux_hosts} ({linPct}%)
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="lg:col-span-8 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-semibold text-slate-200">
              Recent Jobs
            </h3>
            <button
              onClick={() => onNavigate("jobs")}
              className="text-[11px] text-blue-400 hover:text-blue-300"
            >
              View All →
            </button>
          </div>
          {stats.recent_jobs.length === 0 ? (
            <div className="h-36 flex items-center justify-center text-xs text-slate-500">
              No automation jobs executed yet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="pb-2 font-medium">Job</th>
                    <th className="pb-2 font-medium">Target</th>
                    <th className="pb-2 font-medium">Status</th>
                    <th className="pb-2 font-medium">Duration</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {stats.recent_jobs.map((job) => (
                    <tr key={job.id} className="hover:bg-slate-800/30">
                      <td className="py-2 font-medium text-slate-200">
                        #{job.id} {job.job_name}
                      </td>
                      <td className="py-2 text-slate-400">
                        {job.target_hosts || "all"}
                      </td>
                      <td className="py-2">
                        <span className="px-2 py-0.5 rounded text-[11px] bg-slate-800 text-slate-300">
                          {job.status}
                        </span>
                      </td>
                      <td className="py-2 text-slate-400">
                        {job.execution_duration != null
                          ? `${job.execution_duration.toFixed(1)}s`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Environment Overview Footer */}
      <div className="p-3.5 rounded-xl bg-[#0b1324] border border-slate-800/80 flex flex-wrap items-center justify-between gap-4 text-xs">
        <div className="flex flex-wrap items-center gap-6">
          <span className="text-slate-400 font-semibold">Environment Overview</span>
          <span className="flex items-center gap-1.5 text-slate-300">
            <Terminal size={14} className="text-rose-400" /> Ansible Core 2.20
          </span>
          <span className="flex items-center gap-1.5 text-slate-300">
            <Cpu size={14} className="text-amber-400" /> Python 3.14
          </span>
          <span className="flex items-center gap-1.5 text-slate-300">
            <Database size={14} className="text-sky-400" /> SQLite
          </span>
        </div>
        <div className="flex items-center gap-2 text-emerald-400">
          <CheckCircle2 size={14} />
          <span>All Services Running</span>
        </div>
      </div>
    </div>
  );
}
