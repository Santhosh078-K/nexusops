import {
  Activity,
  CalendarClock,
  CheckCircle2,
  FileBarChart,
  FileCode2,
  LayoutDashboard,
  Package,
  Play,
  Server,
  Settings,
  ShieldCheck,
  Terminal,
  TrendingUp,
} from "lucide-react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

const HEALTH_DATA = [
  { name: "Online", value: 18, color: "#10b981" },
  { name: "Offline", value: 6, color: "#ef4444" },
];

const SIDEBAR_ITEMS = [
  { label: "Dashboard", icon: LayoutDashboard, active: true },
  { label: "Inventory", icon: Server, active: false },
  { label: "Playbooks", icon: FileCode2, active: false },
  { label: "Deployments", icon: Package, active: false },
  { label: "Remote Access", icon: Terminal, active: false },
  { label: "Monitoring", icon: Activity, active: false },
  { label: "Reports", icon: FileBarChart, active: false },
  { label: "Schedules", icon: CalendarClock, active: false },
  { label: "Audit Logs", icon: ShieldCheck, active: false },
  { label: "Settings", icon: Settings, active: false },
];

const RECENT_ACTIVITY = [
  { title: "Playbook executed successfully", time: "2 min ago", tone: "bg-amber-400" },
  { title: "New host added: web-server-01", time: "5 min ago", tone: "bg-emerald-400" },
  { title: "Deployment completed", time: "8 min ago", tone: "bg-emerald-400" },
  { title: "Backup verified (SHA-256)", time: "12 min ago", tone: "bg-sky-400" },
];

const LATEST_JOBS = [
  { name: "linux_system_info_audit", target: "web-prod-01", status: "Completed", cls: "text-emerald-400 bg-emerald-500/15" },
  { name: "deploy_chrome_msi", target: "win-fleet", status: "Running", cls: "text-amber-300 bg-amber-500/15" },
  { name: "disk_space_audit", target: "db-core-02", status: "Completed", cls: "text-emerald-400 bg-emerald-500/15" },
];

const SAMPLE_HOSTS = [
  { name: "web-prod-01", os: "Ubuntu 24.04", online: true },
  { name: "db-core-02", os: "Debian 12", online: true },
  { name: "win-app-01", os: "Windows 11", online: true },
  { name: "branch-pc-04", os: "Windows 10", online: false },
];

interface DashboardPreviewProps {
  compact?: boolean;
}

export function DashboardPreview({ compact = false }: DashboardPreviewProps) {
  return (
    <div className="relative">
      {/* Subtle outer glow matching reference image */}
      <div
        className="pointer-events-none absolute -inset-3 rounded-3xl bg-gradient-to-tr from-blue-600/20 via-cyan-500/10 to-purple-600/20 blur-2xl"
        aria-hidden="true"
      />

      {/* Preview Window Frame */}
      <div className="relative rounded-2xl border border-blue-400/25 bg-nx-subtle shadow-2xl shadow-blue-950/60 overflow-hidden">
        {/* Subtle disclaimer strip distinguishing marketing preview from live console */}
        <div className="flex items-center justify-between px-3.5 py-2 border-b border-nx bg-nx-subtle">
          <div className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500/70" />
            <span className="h-2.5 w-2.5 rounded-full bg-amber-400/70" />
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/70" />
            <span className="ml-2 text-[10px] font-medium text-nx-muted hidden sm:inline">
              NexusOps Console Preview
            </span>
          </div>
          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-blue-500/10 border border-blue-400/25 text-[10px] font-medium text-sky-700 dark:text-sky-300">
            <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
            Sample Preview Data
          </span>
        </div>

        <div className="flex min-w-0">
          {/* Realistic Sidebar */}
          <aside className="hidden sm:flex w-36 md:w-40 shrink-0 flex-col border-r border-nx bg-nx-subtle p-2.5 space-y-3">
            <div className="flex items-center gap-2 px-1.5 pt-0.5">
              <div className="h-6 w-6 rounded-md bg-gradient-to-br from-blue-500 to-purple-600 flex items-center justify-center text-white shrink-0">
                <ShieldCheck size={13} />
              </div>
              <span className="text-xs font-bold text-nx-text truncate">
                Nexus<span className="text-sky-700 dark:text-sky-400">Ops</span>
              </span>
            </div>

            <div className="space-y-0.5">
              {SIDEBAR_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.label}
                    className={`flex items-center gap-2 px-2 py-1.5 rounded-md text-[10px] font-medium ${
                      item.active
                        ? "bg-blue-600 text-white shadow-sm shadow-blue-600/30"
                        : "text-nx-muted"
                    }`}
                  >
                    <Icon size={12} className="shrink-0" />
                    <span className="truncate">{item.label}</span>
                  </div>
                );
              })}
            </div>
          </aside>

          {/* Main Dashboard Area */}
          <div className="flex-1 min-w-0 p-3 sm:p-4 space-y-3 bg-nx-surface">
            {/* Top Bar */}
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold text-nx-text">Dashboard</div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-500/10 border border-emerald-500/25 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  All Systems Operational
                </span>
                <span className="h-6 w-6 rounded-full bg-blue-600/30 border border-blue-400/30 text-[10px] font-semibold text-sky-200 flex items-center justify-center">
                  SK
                </span>
              </div>
            </div>

            {/* 4 Metric Cards */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
              <div className="p-2.5 rounded-xl bg-nx-surface border border-nx flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-blue-500/20 text-blue-700 dark:text-blue-400 shrink-0">
                  <Server size={14} />
                </div>
                <div className="min-w-0">
                  <div className="text-base font-bold text-nx-text leading-tight">24</div>
                  <div className="text-[10px] text-nx-muted truncate">Total Hosts</div>
                </div>
              </div>

              <div className="p-2.5 rounded-xl bg-nx-surface border border-emerald-500/20 flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 shrink-0">
                  <CheckCircle2 size={14} />
                </div>
                <div className="min-w-0">
                  <div className="text-base font-bold text-nx-text leading-tight">18</div>
                  <div className="text-[10px] text-nx-muted truncate">Online</div>
                </div>
              </div>

              <div className="p-2.5 rounded-xl bg-nx-surface border border-amber-500/20 flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-amber-500/20 text-amber-700 dark:text-amber-400 shrink-0">
                  <Play size={14} />
                </div>
                <div className="min-w-0">
                  <div className="text-base font-bold text-nx-text leading-tight">6</div>
                  <div className="text-[10px] text-nx-muted truncate">Running Jobs</div>
                </div>
              </div>

              <div className="p-2.5 rounded-xl bg-nx-surface border border-purple-500/20 flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-purple-500/20 text-purple-700 dark:text-purple-300 shrink-0">
                  <TrendingUp size={14} />
                </div>
                <div className="min-w-0">
                  <div className="text-base font-bold text-nx-text leading-tight">99.9%</div>
                  <div className="text-[10px] text-nx-muted truncate">Uptime</div>
                </div>
              </div>
            </div>

            {/* Chart + Recent Activity */}
            <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
              <div className="md:col-span-5 p-3 rounded-xl bg-nx-surface border border-nx space-y-2">
                <div className="text-[11px] font-semibold text-nx-text">Infrastructure Overview</div>
                <div className="flex items-center gap-3">
                  <div className="relative h-24 w-24 shrink-0">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={HEALTH_DATA}
                          dataKey="value"
                          innerRadius={29}
                          outerRadius={42}
                          stroke="none"
                          startAngle={90}
                          endAngle={-270}
                        >
                          {HEALTH_DATA.map((entry) => (
                            <Cell key={entry.name} fill={entry.color} />
                          ))}
                        </Pie>
                        <Tooltip
                          contentStyle={{
                            backgroundColor: "var(--nx-chart-tooltip-bg)",
                            borderColor: "var(--nx-chart-tooltip-border)",
                            color: "var(--nx-chart-tooltip-text)",
                            borderRadius: "8px",
                            fontSize: "10px",
                          }}
                        />
                      </PieChart>
                    </ResponsiveContainer>
                    <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                      <span className="text-sm font-bold text-nx-text leading-none">75%</span>
                      <span className="text-[9px] text-emerald-700 dark:text-emerald-400 mt-0.5">Online</span>
                    </div>
                  </div>
                  <div className="space-y-1.5 text-[10px] min-w-0">
                    <div className="flex items-center gap-2 text-nx-secondary">
                      <span className="h-2 w-2 rounded-full bg-emerald-400 shrink-0" />
                      Online <strong className="text-nx-text ml-auto">18</strong>
                    </div>
                    <div className="flex items-center gap-2 text-nx-secondary">
                      <span className="h-2 w-2 rounded-full bg-rose-500 shrink-0" />
                      Offline <strong className="text-nx-text ml-auto">6</strong>
                    </div>
                  </div>
                </div>
              </div>

              <div className="md:col-span-7 p-3 rounded-xl bg-nx-surface border border-nx space-y-2">
                <div className="text-[11px] font-semibold text-nx-text">Recent Activity</div>
                <div className="space-y-1.5">
                  {RECENT_ACTIVITY.map((act) => (
                    <div
                      key={act.title}
                      className="flex items-center justify-between gap-2 text-[10px] py-1 border-b border-nx last:border-0"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={`h-2 w-2 rounded-full shrink-0 ${act.tone}`} />
                        <span className="text-nx-secondary truncate">{act.title}</span>
                      </div>
                      <span className="text-nx-subtle-text shrink-0">{act.time}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Latest Jobs + Host Status Indicators */}
            {!compact && (
              <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5">
                <div className="md:col-span-7 p-3 rounded-xl bg-nx-surface border border-nx space-y-2">
                  <div className="text-[11px] font-semibold text-nx-text">Latest Automation Jobs</div>
                  <div className="space-y-1.5">
                    {LATEST_JOBS.map((job) => (
                      <div
                        key={job.name}
                        className="flex items-center justify-between gap-2 text-[10px]"
                      >
                        <div className="min-w-0">
                          <span className="font-mono text-nx-secondary truncate block">{job.name}</span>
                        </div>
                        <span className="text-nx-subtle-text hidden sm:inline shrink-0">{job.target}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[9px] font-medium shrink-0 ${job.cls}`}>
                          {job.status}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="md:col-span-5 p-3 rounded-xl bg-nx-surface border border-nx space-y-2">
                  <div className="text-[11px] font-semibold text-nx-text">Host Status</div>
                  <div className="space-y-1.5">
                    {SAMPLE_HOSTS.map((h) => (
                      <div key={h.name} className="flex items-center justify-between gap-2 text-[10px]">
                        <span className="font-mono text-nx-secondary truncate">{h.name}</span>
                        <span
                          className={`inline-flex items-center gap-1 text-[9px] font-medium shrink-0 ${
                            h.online ? "text-emerald-400" : "text-rose-400"
                          }`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              h.online ? "bg-emerald-400" : "bg-rose-400"
                            }`}
                          />
                          {h.online ? "Online" : "Offline"}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
