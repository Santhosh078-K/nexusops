import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  BarChart3,
  Bot,
  Calendar,
  CheckCircle2,
  Clock,
  Monitor,
  Package,
  Play,
  PlusSquare,
  RefreshCw,
  Server,
  Terminal,
  XCircle,
  Zap,
} from "lucide-react";
import { Cell, Pie, PieChart, ResponsiveContainer } from "recharts";
import { fetchDashboardStats } from "../services/api";
import type { DashboardStats } from "../types";
import type { NavSection } from "../layouts/AppLayout";
import {
  ActivityTimeline,
  GlassCard,
  GlassMetricCard,
  LoadingSkeleton,
  ResourceChart,
  StatusIndicator,
  type ActivityItem,
} from "../components/glass";

interface DashboardPageProps {
  username?: string;
  onNavigate: (section: NavSection) => void;
  onQuickOnboard?: (os: "windows" | "linux") => void;
  onAskAi?: (prompt: string) => void;
}

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good Morning";
  if (hour < 17) return "Good Afternoon";
  return "Good Evening";
}

function formatShortTime(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function formatHeaderClock(now: Date): string {
  const dateStr = now.toLocaleDateString("en-IN", {
    weekday: "short",
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
  const timeStr = now.toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
    timeZone: "Asia/Kolkata",
  });
  return `${dateStr} · ${timeStr.toUpperCase()} IST`;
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
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), 30000);
    return () => window.clearInterval(t);
  }, []);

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

  const healthPct = useMemo(() => {
    if (!stats || stats.total_hosts <= 0) return 0;
    return Math.round((stats.online_hosts / stats.total_hosts) * 100);
  }, [stats]);

  const otherHosts = useMemo(() => {
    if (!stats) return 0;
    return Math.max(0, stats.total_hosts - stats.windows_hosts - stats.linux_hosts);
  }, [stats]);

  const chartData = useMemo(() => {
    if (!stats) return [];
    return [
      { label: "Total", hosts: stats.total_hosts, jobs: stats.successful_jobs + stats.failed_jobs + stats.active_jobs },
      { label: "Online", hosts: stats.online_hosts, jobs: stats.successful_jobs },
      { label: "Linux", hosts: stats.linux_hosts, jobs: stats.active_jobs },
      { label: "Windows", hosts: stats.windows_hosts, jobs: stats.failed_jobs },
      { label: "Offline", hosts: stats.offline_hosts, jobs: 0 },
    ];
  }, [stats]);

  const activityItems: ActivityItem[] = useMemo(() => {
    if (!stats) return [];
    return stats.recent_jobs.slice(0, 5).map((j) => {
      const s = j.status.toLowerCase();
      const tone: ActivityItem["tone"] =
        s === "completed" || s === "success"
          ? "success"
          : s === "failed"
          ? "error"
          : s === "running" || s === "queued"
          ? "info"
          : "neutral";
      return {
        id: j.id,
        title: j.job_name,
        meta: j.target_hosts ? `Targets: ${j.target_hosts}` : `Status: ${j.status}`,
        time: formatShortTime(j.completed_at || j.started_at),
        tone,
      };
    });
  }, [stats]);

  if (loading && !stats) {
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="glass-panel rounded-2xl p-4 h-24 glass-skeleton" />
          ))}
        </div>
        <LoadingSkeleton rows={6} />
      </div>
    );
  }

  if (error || !stats) {
    return (
      <GlassCard className="border-rose-400/30 bg-rose-500/10 flex items-center justify-between gap-4">
        <div className="text-xs text-rose-200">
          Failed to load dashboard telemetry: {error || "Unknown error"}
        </div>
        <button
          onClick={loadStats}
          className="px-3 py-1.5 rounded-lg bg-rose-500/20 border border-rose-400/30 text-xs text-rose-100 hover:bg-rose-500/30"
        >
          Retry
        </button>
      </GlassCard>
    );
  }

  const hasIssues = stats.offline_hosts > 0 || stats.failed_jobs > 0;
  const healthData = [
    { name: "Online", value: stats.online_hosts, color: "#10b981" },
    { name: "Offline", value: stats.offline_hosts, color: "#f43f5e" },
    {
      name: "Unknown",
      value: stats.total_hosts === 0 ? 1 : stats.unknown_hosts,
      color: "#38bdf8",
    },
  ];

  return (
    <div className="space-y-5">
      {/* Greeting Header Row */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 pt-1">
        <div>
          <h1 className="text-2xl sm:text-[28px] font-semibold tracking-tight text-white">
            {getGreeting()}, {username}
          </h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-0.5">
            Here&rsquo;s what&rsquo;s happening across your infrastructure today.
          </p>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          <StatusIndicator
            status={hasIssues ? "warning" : "online"}
            pulse={!hasIssues}
            label={hasIssues ? `${stats.offline_hosts + stats.failed_jobs} Attention Needed` : "All Systems Operational"}
          />
          <div className="glass-panel rounded-xl px-3 py-1.5 text-[11px] text-slate-300 flex items-center gap-2">
            <Calendar size={13} className="text-sky-400" />
            <span>{formatHeaderClock(now)}</span>
          </div>
          <button
            onClick={loadStats}
            className="glass-panel h-8 w-8 rounded-xl flex items-center justify-center text-slate-300 hover:text-white hover:border-sky-400/35 transition-colors"
            title="Refresh dashboard"
            aria-label="Refresh dashboard"
          >
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      {/* KPI Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <GlassMetricCard
          label="Total Hosts"
          value={stats.total_hosts}
          icon={Server}
          accent="blue"
          subtext={`${stats.linux_hosts} Linux · ${stats.windows_hosts} Windows`}
          onClick={() => onNavigate("inventory")}
        />
        <GlassMetricCard
          label="Online Hosts"
          value={stats.online_hosts}
          icon={CheckCircle2}
          accent="emerald"
          subtext={stats.offline_hosts > 0 ? `${stats.offline_hosts} offline` : "No offline hosts"}
          onClick={() => onNavigate("inventory")}
        />
        <GlassMetricCard
          label="Running Jobs"
          value={stats.active_jobs}
          icon={Play}
          accent="amber"
          subtext={`${stats.successful_jobs} succeeded · ${stats.failed_jobs} failed`}
          onClick={() => onNavigate("jobs")}
        />
        <GlassMetricCard
          label="Host Availability"
          value={`${healthPct}%`}
          icon={BarChart3}
          accent="violet"
          subtext={`${stats.total_playbooks} playbooks ready`}
          onClick={() => onNavigate("monitoring")}
        />
      </div>

      {/* Middle Row: Health Donut + Operational Telemetry + Quick Actions */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Infrastructure Health Donut */}
        <GlassCard className="lg:col-span-4 flex flex-col justify-between">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-white">Infrastructure Health</h2>
            <span className="inline-flex items-center gap-1.5 text-[10px] font-medium text-emerald-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
              Live
            </span>
          </div>

          <div className="flex items-center gap-5 my-auto">
            <div className="relative h-36 w-36 shrink-0">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={healthData}
                    dataKey="value"
                    innerRadius={48}
                    outerRadius={64}
                    paddingAngle={stats.total_hosts > 0 ? 3 : 0}
                    stroke="none"
                  >
                    {healthData.map((entry, idx) => (
                      <Cell key={idx} fill={entry.color} />
                    ))}
                  </Pie>
                </PieChart>
              </ResponsiveContainer>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-xl font-bold text-white leading-none">{healthPct}%</span>
                <span className="text-[11px] text-emerald-300 mt-1">Healthy</span>
              </div>
            </div>

            <div className="space-y-3 flex-1 text-xs">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" /> Online
                </span>
                <span className="font-semibold text-white">{stats.online_hosts}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-rose-400" /> Offline
                </span>
                <span className="font-semibold text-white">{stats.offline_hosts}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-slate-300">
                  <span className="h-2.5 w-2.5 rounded-full bg-sky-400" /> Unknown
                </span>
                <span className="font-semibold text-white">{stats.unknown_hosts}</span>
              </div>
            </div>
          </div>
        </GlassCard>

        {/* Live Fleet & Job Distribution Chart (real API data) */}
        <GlassCard className="lg:col-span-5 flex flex-col">
          <div className="flex items-center justify-between mb-3 gap-2 flex-wrap">
            <div>
              <h2 className="text-sm font-semibold text-white">Fleet &amp; Job Distribution</h2>
              <p className="text-[11px] text-slate-400">Live inventory and automation counts</p>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-slate-300">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-sky-400" /> Hosts
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-violet-400" /> Jobs
              </span>
            </div>
          </div>

          <div className="mt-auto">
            <ResourceChart
              data={chartData}
              xKey="label"
              height={165}
              series={[
                { key: "hosts", label: "Hosts", color: "#38bdf8" },
                { key: "jobs", label: "Jobs", color: "#a855f7" },
              ]}
            />
          </div>
        </GlassCard>

        {/* Quick Actions 2x2 Glass Grid */}
        <GlassCard className="lg:col-span-3 flex flex-col">
          <div className="flex items-center gap-2 text-sm font-semibold text-white mb-3.5">
            <Zap size={15} className="text-sky-400" />
            Quick Actions
          </div>
          <div className="grid grid-cols-2 gap-2.5 flex-1">
            {[
              {
                label: "Add Host",
                icon: PlusSquare,
                tint: "text-cyan-300",
                onClick: () => (onQuickOnboard ? onQuickOnboard("windows") : onNavigate("onboarding")),
              },
              {
                label: "Run Playbook",
                icon: Play,
                tint: "text-violet-300",
                onClick: () => onNavigate("playbooks"),
              },
              {
                label: "Deploy App",
                icon: Package,
                tint: "text-emerald-300",
                onClick: () => onNavigate("deployments"),
              },
              {
                label: "Remote Access",
                icon: Terminal,
                tint: "text-sky-300",
                onClick: () => onNavigate("remote"),
              },
            ].map((act) => {
              const Icon = act.icon;
              return (
                <button
                  key={act.label}
                  onClick={act.onClick}
                  className="glass-panel glass-card-interactive rounded-xl p-3 flex flex-col items-center justify-center gap-2 text-center cursor-pointer"
                >
                  <div className={`p-2 rounded-lg bg-white/[0.06] border border-white/10 ${act.tint}`}>
                    <Icon size={18} strokeWidth={1.85} />
                  </div>
                  <span className="text-[11px] font-medium text-slate-200 leading-tight">
                    {act.label}
                  </span>
                </button>
              );
            })}
          </div>
        </GlassCard>
      </div>

      {/* Lower Row: Recent Jobs + Infrastructure Topology + Recent Activity */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Recent Jobs */}
        <GlassCard className="lg:col-span-4">
          <div className="flex items-center justify-between mb-3.5">
            <h2 className="text-sm font-semibold text-white">Recent Jobs</h2>
            <button
              onClick={() => onNavigate("jobs")}
              className="text-xs text-sky-400 hover:text-sky-300 transition-colors"
            >
              View All
            </button>
          </div>
          {stats.recent_jobs.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-400">
              No automation jobs have been executed yet.
            </div>
          ) : (
            <div className="space-y-2.5">
              {stats.recent_jobs.slice(0, 4).map((job) => {
                const s = job.status.toLowerCase();
                const isOk = s === "completed" || s === "success";
                const isFail = s === "failed";
                const isRun = s === "running" || s === "queued";
                return (
                  <button
                    key={job.id}
                    onClick={() => onNavigate("jobs")}
                    className="w-full text-left flex items-center justify-between gap-3 p-2.5 rounded-xl bg-white/[0.03] border border-white/[0.06] hover:border-sky-400/30 hover:bg-white/[0.06] transition-all"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div
                        className={`h-8 w-8 rounded-full flex items-center justify-center shrink-0 ${
                          isOk
                            ? "bg-emerald-500/20 text-emerald-300"
                            : isFail
                            ? "bg-rose-500/20 text-rose-300"
                            : isRun
                            ? "bg-sky-500/20 text-sky-300"
                            : "bg-slate-700/40 text-slate-300"
                        }`}
                      >
                        {isOk ? (
                          <CheckCircle2 size={15} />
                        ) : isFail ? (
                          <XCircle size={15} />
                        ) : isRun ? (
                          <Activity size={15} />
                        ) : (
                          <Clock size={15} />
                        )}
                      </div>
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-100 truncate">
                          {job.job_name}
                        </div>
                        <div className="text-[10px] text-slate-400 truncate mt-0.5">
                          {job.target_hosts || "All target hosts"}
                        </div>
                      </div>
                    </div>
                    <div className="flex flex-col items-end shrink-0 gap-1">
                      <StatusIndicator
                        status={
                          isOk ? "online" : isFail ? "error" : isRun ? "running" : "neutral"
                        }
                        label={job.status}
                      />
                      <span className="text-[10px] text-slate-400">
                        {formatShortTime(job.completed_at || job.started_at)}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </GlassCard>

        {/* Infrastructure Topology Overview */}
        <GlassCard className="lg:col-span-5 relative overflow-hidden">
          <div className="flex items-center justify-between mb-2">
            <h2 className="text-sm font-semibold text-white">Infrastructure Overview</h2>
            <button
              onClick={() => onNavigate("inventory")}
              className="text-xs text-sky-400 hover:text-sky-300 transition-colors"
            >
              Inventory
            </button>
          </div>

          <div className="relative h-52 w-full rounded-xl bg-slate-950/35 border border-white/[0.06] overflow-hidden flex items-center justify-center">
            {/* Subtle dot-grid backdrop */}
            <div
              className="absolute inset-0 opacity-30"
              style={{
                backgroundImage: "radial-gradient(rgba(125,211,252,0.35) 1px, transparent 1px)",
                backgroundSize: "18px 18px",
              }}
            />

            {/* Connecting SVG arcs */}
            <svg
              viewBox="0 0 420 200"
              className="absolute inset-0 w-full h-full pointer-events-none"
              preserveAspectRatio="none"
            >
              <defs>
                <linearGradient id="topoCyan" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.85" />
                  <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0.85" />
                </linearGradient>
              </defs>
              <path
                d="M95 55 C150 55, 165 100, 210 100"
                fill="none"
                stroke="url(#topoCyan)"
                strokeWidth="2"
              />
              <path
                d="M95 150 C150 150, 165 100, 210 100"
                fill="none"
                stroke="url(#topoCyan)"
                strokeWidth="2"
              />
              <path
                d="M210 100 C260 100, 275 80, 325 80"
                fill="none"
                stroke="url(#topoCyan)"
                strokeWidth="2"
              />
            </svg>

            {/* Central Hub */}
            <div className="relative z-10 h-16 w-16 rounded-2xl bg-gradient-to-br from-sky-500/80 to-violet-600/80 border border-white/30 shadow-[0_0_32px_rgba(99,102,241,0.55)] flex flex-col items-center justify-center">
              <Server size={24} className="text-white" />
              <span className="text-[9px] font-semibold text-white/90 mt-0.5">
                {stats.total_hosts}
              </span>
            </div>

            {/* Linux Node */}
            <div className="absolute left-4 sm:left-8 top-6 z-10 glass-panel rounded-xl px-3 py-2 flex items-center gap-2">
              <Terminal size={15} className="text-amber-300" />
              <div>
                <div className="text-xs font-bold text-white leading-none">{stats.linux_hosts}</div>
                <div className="text-[10px] text-slate-400">Linux</div>
              </div>
            </div>

            {/* Other / Unclassified Node */}
            <div className="absolute left-4 sm:left-8 bottom-6 z-10 glass-panel rounded-xl px-3 py-2 flex items-center gap-2">
              <Server size={15} className="text-violet-300" />
              <div>
                <div className="text-xs font-bold text-white leading-none">{otherHosts}</div>
                <div className="text-[10px] text-slate-400">Other</div>
              </div>
            </div>

            {/* Windows Node */}
            <div className="absolute right-4 sm:right-8 top-14 z-10 glass-panel rounded-xl px-3 py-2 flex items-center gap-2">
              <Monitor size={15} className="text-sky-300" />
              <div>
                <div className="text-xs font-bold text-white leading-none">{stats.windows_hosts}</div>
                <div className="text-[10px] text-slate-400">Windows</div>
              </div>
            </div>
          </div>
        </GlassCard>

        {/* Recent Activity Timeline */}
        <GlassCard className="lg:col-span-3">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Clock size={14} className="text-sky-400" />
              Recent Activity
            </h2>
          </div>
          <ActivityTimeline
            items={activityItems}
            emptyLabel="No recent automation activity recorded."
          />
        </GlassCard>
      </div>

      {/* Compact AI Assistant Strip (preserves existing quick-prompt workflow) */}
      <GlassCard padding="sm" className="flex flex-col sm:flex-row sm:items-center gap-3">
        <div className="flex items-center gap-2.5 shrink-0">
          <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-violet-500/30 to-sky-500/30 border border-violet-400/30 flex items-center justify-center text-violet-200">
            <Bot size={18} />
          </div>
          <div>
            <div className="text-xs font-semibold text-white">Local AI Assistant</div>
            <div className="text-[10px] text-slate-400">Ollama · Private LAN</div>
          </div>
        </div>
        <div className="flex-1 flex items-center gap-2">
          <input
            value={aiPrompt}
            onChange={(e) => setAiPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                if (onAskAi) onAskAi(aiPrompt.trim());
                else onNavigate("ai");
              }
            }}
            placeholder="Ask AI to generate a playbook or troubleshoot a failed job..."
            className="glass-input flex-1 rounded-xl px-3.5 py-2 text-xs"
          />
          <button
            onClick={() => (onAskAi ? onAskAi(aiPrompt.trim()) : onNavigate("ai"))}
            className="glass-pill-active px-3.5 py-2 rounded-xl text-xs font-medium text-white inline-flex items-center gap-1.5 hover:brightness-110 shrink-0 cursor-pointer"
          >
            Ask AI <ArrowRight size={13} />
          </button>
        </div>
      </GlassCard>
    </div>
  );
}
