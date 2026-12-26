import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  Bot,
  Calendar,
  CheckCircle2,
  FileText,
  Monitor,
  Play,
  RefreshCw,
  Rocket,
  Settings,
  ShieldCheck,
  Sparkles,
  Terminal,
  Zap,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Cell,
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
  username?: string;
  onNavigate: (section: NavSection) => void;
  onQuickOnboard?: (os: "windows" | "linux") => void;
  onAskAi?: (prompt: string) => void;
}

export function DashboardPage({
  username = "Administrator",
  onNavigate,
  onQuickOnboard,
  onAskAi,
}: DashboardPageProps) {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [aiPrompt, setAiPrompt] = useState("");

  const loadStats = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchDashboardStats();
      setStats(data);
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

  const healthPct =
    stats.total_hosts > 0
      ? Math.round((stats.online_hosts / stats.total_hosts) * 100)
      : 0;

  const healthData = [
    { name: "Online", value: stats.online_hosts || 0, color: "#10b981" },
    { name: "Offline", value: stats.offline_hosts || 0, color: "#f59e0b" },
    {
      name: "Unknown",
      value: stats.total_hosts === 0 ? 1 : stats.unknown_hosts,
      color: "#475569",
    },
  ];

  const trendData = [
    { label: "Total", value: stats.total_hosts },
    { label: "Online", value: stats.online_hosts },
    { label: "Jobs", value: stats.successful_jobs + stats.active_jobs },
  ];

  return (
    <div className="space-y-4">
      {/* Top Hero Row: Welcome + 4 KPI Cards */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-center">
        <div className="xl:col-span-5 flex items-center justify-between">
          <div>
            <h1 className="text-xl font-bold text-white">
              Welcome back, {username}!
            </h1>
            <p className="text-xs text-slate-400 mt-0.5">
              Your infrastructure is under control
            </p>
          </div>
          <button
            onClick={loadStats}
            className="p-2 rounded-lg bg-[#0b1324] border border-slate-800 text-slate-400 hover:text-white"
            title="Refresh"
          >
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          </button>
        </div>

        <div className="xl:col-span-7 grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="p-3.5 rounded-xl bg-[#0b1324] border border-slate-800/80 flex items-center gap-3">
            <div className="p-2 rounded-lg bg-blue-500/15 text-blue-400">
              <Monitor size={18} />
            </div>
            <div>
              <div className="text-lg font-bold text-white leading-tight">{stats.total_hosts}</div>
              <div className="text-[11px] text-slate-400">Total Hosts</div>
            </div>
          </div>

          <div className="p-3.5 rounded-xl bg-[#0b1324] border border-emerald-500/20 flex items-center gap-3">
            <div className="p-2 rounded-lg bg-emerald-500/15 text-emerald-400">
              <CheckCircle2 size={18} />
            </div>
            <div>
              <div className="text-lg font-bold text-white leading-tight">{stats.online_hosts}</div>
              <div className="text-[11px] text-slate-400">Online</div>
            </div>
          </div>

          <div className="p-3.5 rounded-xl bg-[#0b1324] border border-rose-500/20 flex items-center gap-3">
            <div className="p-2 rounded-lg bg-rose-500/15 text-rose-400">
              <AlertCircle size={18} />
            </div>
            <div>
              <div className="text-lg font-bold text-white leading-tight">{stats.offline_hosts + stats.failed_jobs}</div>
              <div className="text-[11px] text-slate-400">Issues</div>
            </div>
          </div>

          <div className="p-3.5 rounded-xl bg-[#0b1324] border border-emerald-500/20 flex items-center gap-3">
            <div className="p-2 rounded-lg bg-emerald-500/15 text-emerald-400">
              <Play size={18} />
            </div>
            <div>
              <div className="text-lg font-bold text-white leading-tight">{stats.active_jobs}</div>
              <div className="text-[11px] text-slate-400">Running Jobs</div>
            </div>
          </div>
        </div>
      </div>

      {/* Middle Row: Quick Actions + AI Assistant */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80 flex flex-col justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-white mb-4">
            <Zap size={16} className="text-amber-400" />
            Quick Actions
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <button
              onClick={() => (onQuickOnboard ? onQuickOnboard("windows") : onNavigate("onboarding"))}
              className="p-4 rounded-xl bg-gradient-to-b from-blue-600/15 to-slate-900/80 border border-blue-500/25 hover:border-blue-400/60 flex flex-col items-center text-center gap-2 transition-all"
            >
              <div className="p-2.5 rounded-lg bg-sky-500/20 text-sky-400">
                <Monitor size={24} />
              </div>
              <div className="text-xs font-semibold text-white">Add Windows PC</div>
              <div className="text-[10px] text-slate-400">(Just enter name &amp; IP)</div>
            </button>

            <button
              onClick={() => (onQuickOnboard ? onQuickOnboard("linux") : onNavigate("onboarding"))}
              className="p-4 rounded-xl bg-gradient-to-b from-slate-800/40 to-slate-900/80 border border-slate-700/60 hover:border-slate-500 flex flex-col items-center text-center gap-2 transition-all"
            >
              <div className="p-2.5 rounded-lg bg-amber-500/20 text-amber-400">
                <Terminal size={24} />
              </div>
              <div className="text-xs font-semibold text-white">Add Linux PC</div>
              <div className="text-[10px] text-slate-400">(Enter SSH details)</div>
            </button>

            <button
              onClick={() => onNavigate("ai")}
              className="p-4 rounded-xl bg-gradient-to-b from-purple-600/15 to-slate-900/80 border border-purple-500/25 hover:border-purple-400/60 flex flex-col items-center text-center gap-2 transition-all"
            >
              <div className="p-2.5 rounded-lg bg-purple-500/20 text-purple-400">
                <Bot size={24} />
              </div>
              <div className="text-xs font-semibold text-white">Ask AI</div>
              <div className="text-[10px] text-slate-400">(Create &amp; Recommend)</div>
            </button>

            <button
              onClick={() => onNavigate("playbooks")}
              className="p-4 rounded-xl bg-gradient-to-b from-blue-600/15 to-slate-900/80 border border-blue-500/25 hover:border-blue-400/60 flex flex-col items-center text-center gap-2 transition-all"
            >
              <div className="p-2.5 rounded-lg bg-blue-500/20 text-blue-400">
                <Play size={24} />
              </div>
              <div className="text-xs font-semibold text-white">Run Playbook</div>
              <div className="text-[10px] text-slate-400">(Automate Tasks)</div>
            </button>
          </div>
        </div>

        {/* AI Assistant Card */}
        <div className="lg:col-span-4 p-5 rounded-xl bg-gradient-to-br from-[#0b1324] to-[#111936] border border-blue-500/25 flex flex-col justify-between space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-white flex items-center gap-1.5">
              <Bot size={15} className="text-blue-400" /> AI Assistant
            </span>
            <span className="px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              Local AI • Ollama
            </span>
          </div>

          <div className="text-center py-1">
            <div className="inline-flex p-3 rounded-2xl bg-blue-500/15 border border-blue-500/30 text-blue-400 mb-2">
              <Bot size={26} />
            </div>
            <div className="text-sm font-bold text-white">How can I help you?</div>
            <div className="text-[11px] text-slate-400">
              Create playbooks, get recommendations or troubleshoot issues.
            </div>
          </div>

          <div className="flex gap-1.5">
            <input
              value={aiPrompt}
              onChange={(e) => setAiPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  if (onAskAi) onAskAi(aiPrompt.trim());
                  else onNavigate("ai");
                }
              }}
              placeholder="e.g. Check disk usage on Linux servers..."
              className="flex-1 px-3 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
            />
            <button
              onClick={() => (onAskAi ? onAskAi(aiPrompt.trim()) : onNavigate("ai"))}
              className="p-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white"
              title="Open AI Assistant"
            >
              <ArrowRight size={14} />
            </button>
          </div>

          <div className="grid grid-cols-3 gap-1.5 text-[10px]">
            <button onClick={() => onNavigate("ai")} className="py-1.5 px-2 rounded bg-slate-900/80 border border-slate-800 text-slate-300 hover:text-white truncate">
              Recommendations
            </button>
            <button onClick={() => onNavigate("ai")} className="py-1.5 px-2 rounded bg-slate-900/80 border border-slate-800 text-slate-300 hover:text-white truncate">
              Generate Playbook
            </button>
            <button onClick={() => onNavigate("ai")} className="py-1.5 px-2 rounded bg-slate-900/80 border border-slate-800 text-slate-300 hover:text-white truncate">
              Troubleshoot
            </button>
          </div>
        </div>
      </div>

      {/* Lower Row: Infrastructure Overview + Recent Activity */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <div className="flex items-center gap-2 mb-3">
            <h3 className="text-sm font-semibold text-white">Infrastructure Overview</h3>
            <span className="text-[10px] text-emerald-400 flex items-center gap-1">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" /> Live
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-12 gap-4 items-center">
            <div className="sm:col-span-5 flex items-center gap-4">
              <div className="relative h-28 w-28 shrink-0">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={healthData} dataKey="value" innerRadius={36} outerRadius={50} stroke="none">
                      {healthData.map((entry, idx) => (
                        <Cell key={idx} fill={entry.color} />
                      ))}
                    </Pie>
                  </PieChart>
                </ResponsiveContainer>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-base font-bold text-white">{healthPct}%</span>
                  <span className="text-[10px] text-emerald-400">Healthy</span>
                </div>
              </div>
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center gap-2 text-slate-300">
                  <span className="h-2 w-2 rounded-full bg-emerald-400" /> Online <strong className="text-white">{stats.online_hosts}</strong>
                </div>
                <div className="flex items-center gap-2 text-slate-300">
                  <span className="h-2 w-2 rounded-full bg-amber-400" /> Offline <strong className="text-white">{stats.offline_hosts}</strong>
                </div>
                <div className="flex items-center gap-2 text-slate-300">
                  <span className="h-2 w-2 rounded-full bg-slate-500" /> Unknown <strong className="text-white">{stats.unknown_hosts}</strong>
                </div>
              </div>
            </div>

            <div className="sm:col-span-7 h-32">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trendData}>
                  <XAxis dataKey="label" stroke="#64748b" fontSize={10} />
                  <YAxis stroke="#64748b" fontSize={10} allowDecimals={false} />
                  <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#1e293b", fontSize: "11px" }} />
                  <Area type="monotone" dataKey="value" stroke="#10b981" fill="#10b981" fillOpacity={0.2} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        <div className="lg:col-span-5 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-semibold text-white">Recent Activity</h3>
            <button onClick={() => onNavigate("jobs")} className="text-[11px] text-blue-400 hover:text-blue-300">
              View All →
            </button>
          </div>
          {stats.recent_jobs.length === 0 ? (
            <div className="h-28 flex items-center justify-center text-xs text-slate-500">
              No recent automation activity recorded.
            </div>
          ) : (
            <div className="space-y-2">
              {stats.recent_jobs.slice(0, 4).map((job) => (
                <div key={job.id} className="flex items-center justify-between text-xs py-1.5 border-b border-slate-800/60 last:border-0">
                  <div className="flex items-center gap-2 truncate">
                    <span
                      className={`h-2 w-2 rounded-full shrink-0 ${
                        job.status === "failed"
                          ? "bg-rose-400"
                          : job.status === "completed" || job.status === "success"
                          ? "bg-emerald-400"
                          : job.status === "cancelled"
                          ? "bg-slate-400"
                          : "bg-amber-400"
                      }`}
                    />
                    <span className="text-slate-200 truncate">{job.job_name}</span>
                  </div>
                  <span className="text-[11px] text-slate-400 shrink-0 ml-2">{job.status}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Bottom Row: Smart Features + Promo Card */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80">
          <h3 className="text-sm font-semibold text-white mb-3">Smart Features</h3>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {[
              { label: "Auto Enrollment", sub: "(Win/Linux)", icon: ShieldCheck, nav: "onboarding" as NavSection },
              { label: "AI Playbook", sub: "Generator", icon: Sparkles, nav: "ai" as NavSection },
              { label: "Zabbix", sub: "Monitoring", icon: Activity, nav: "monitoring" as NavSection },
              { label: "Scheduling", sub: "& Automation", icon: Calendar, nav: "schedules" as NavSection },
              { label: "Reports", sub: "(CSV/PDF)", icon: FileText, nav: "reports" as NavSection },
              { label: "Security", sub: "& RBAC", icon: Settings, nav: "users" as NavSection },
            ].map((feat) => {
              const Icon = feat.icon;
              return (
                <button
                  key={feat.label}
                  onClick={() => onNavigate(feat.nav)}
                  className="p-3 rounded-xl bg-slate-900/70 border border-slate-800 hover:border-blue-500/40 flex flex-col items-center text-center gap-1.5 transition-colors"
                >
                  <Icon size={18} className="text-blue-400" />
                  <div className="text-[11px] font-medium text-white leading-tight">{feat.label}</div>
                  <div className="text-[10px] text-slate-400 leading-tight">{feat.sub}</div>
                </button>
              );
            })}
          </div>
        </div>

        <div className="lg:col-span-4 p-5 rounded-xl bg-gradient-to-br from-blue-700/30 via-indigo-700/20 to-[#0b1324] border border-blue-500/30 flex items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="text-sm font-bold text-white">Smarter Operations with NexusOps</div>
            <p className="text-[11px] text-slate-300">
              Onboard hosts, get AI recommendations, and automate with confidence.
            </p>
            <button
              onClick={() => onNavigate("onboarding")}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
            >
              Explore Features <ArrowRight size={13} />
            </button>
          </div>
          <div className="p-3 rounded-2xl bg-blue-500/20 text-blue-300 shrink-0">
            <Rocket size={34} />
          </div>
        </div>
      </div>
    </div>
  );
}
