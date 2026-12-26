import {
  Activity,
  ArrowRight,
  Bot,
  Database,
  FolderSync,
  Globe,
  Monitor,
  MonitorPlay,
  Server,
  Terminal,
  Workflow,
} from "lucide-react";

const CORE_PIPELINE = [
  {
    label: "React Frontend",
    sub: "TypeScript • Vite • Tailwind",
    icon: Globe,
    border: "border-blue-500/35",
    iconCls: "text-blue-400 bg-blue-500/15",
  },
  {
    label: "FastAPI Backend",
    sub: "REST • WebSocket • RBAC",
    icon: Server,
    border: "border-sky-500/35",
    iconCls: "text-sky-400 bg-sky-500/15",
  },
  {
    label: "Database",
    sub: "SQLAlchemy 2 • SQLite",
    icon: Database,
    border: "border-cyan-500/35",
    iconCls: "text-cyan-400 bg-cyan-500/15",
  },
  {
    label: "Ansible Engine",
    sub: "ansible-runner • Playbooks",
    icon: Workflow,
    border: "border-indigo-500/35",
    iconCls: "text-indigo-400 bg-indigo-500/15",
  },
  {
    label: "Managed Infra",
    sub: "Linux (SSH) • Windows (WinRM)",
    icon: Monitor,
    border: "border-purple-500/35",
    iconCls: "text-purple-300 bg-purple-500/15",
  },
];

const INTEGRATIONS = [
  { name: "SSH", detail: "AsyncSSH terminal with pinned host keys", icon: Terminal, badge: "Implemented" },
  { name: "SFTP", detail: "Dual-pane upload/download & permissions", icon: FolderSync, badge: "Implemented" },
  { name: "VNC / Guacamole", detail: "Browser desktop & managed SSH tunneling", icon: MonitorPlay, badge: "Gateway Required" },
  { name: "RDP / Guacamole", detail: "Windows desktop with NLA & token revocation", icon: Monitor, badge: "Gateway Required" },
  { name: "Zabbix", detail: "JSON-RPC host sync & alert acknowledgement", icon: Activity, badge: "Optional Local" },
  { name: "AI (Ollama)", detail: "Self-hosted YAML drafting & error analysis", icon: Bot, badge: "Optional Local" },
];

export function ArchitectureDiagram() {
  return (
    <div className="space-y-8">
      {/* Core Flow */}
      <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-center gap-3">
        {CORE_PIPELINE.map((node, idx) => {
          const Icon = node.icon;
          return (
            <div key={node.label} className="flex flex-col lg:flex-row items-center gap-3 flex-1 min-w-0">
              <div
                className={`w-full p-4 rounded-2xl bg-nx-surface border ${node.border} text-center space-y-2 shadow-lg shadow-blue-950/30`}
              >
                <div className={`inline-flex p-2.5 rounded-xl ${node.iconCls}`}>
                  <Icon size={20} />
                </div>
                <div className="text-sm font-semibold text-nx-text">{node.label}</div>
                <div className="text-[11px] text-nx-muted">{node.sub}</div>
              </div>
              {idx < CORE_PIPELINE.length - 1 && (
                <ArrowRight
                  size={18}
                  className="text-sky-700 dark:text-sky-400/70 shrink-0 rotate-90 lg:rotate-0"
                  aria-hidden="true"
                />
              )}
            </div>
          );
        })}
      </div>

      {/* Integrations Grid */}
      <div className="space-y-3">
        <h3 className="text-center text-xs font-semibold uppercase tracking-wider text-nx-muted">
          Connected Protocols &amp; Integrations
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {INTEGRATIONS.map((item) => {
            const Icon = item.icon;
            const badgeCls =
              item.badge === "Implemented"
                ? "bg-emerald-500/15 text-emerald-400 border-emerald-500/25"
                : item.badge === "Gateway Required"
                ? "bg-amber-500/15 text-amber-300 border-amber-500/25"
                : "bg-blue-500/15 text-sky-300 border-blue-500/25";
            return (
              <div
                key={item.name}
                className="p-4 rounded-xl bg-nx-surface border border-nx flex items-start gap-3"
              >
                <div className="p-2 rounded-lg bg-blue-500/15 text-sky-700 dark:text-sky-400 shrink-0">
                  <Icon size={17} />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-nx-text">{item.name}</span>
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${badgeCls}`}>
                      {item.badge}
                    </span>
                  </div>
                  <p className="text-xs text-nx-muted">{item.detail}</p>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
