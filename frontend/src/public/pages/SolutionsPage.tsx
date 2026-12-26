import { ArrowRight, Layers, Lock, Server, ShieldCheck } from "lucide-react";

interface SolutionsPageProps {
  onNavigate: (path: string) => void;
}

const SOLUTIONS = [
  {
    title: "Private & Air-Gapped LAN Operations",
    icon: Lock,
    description:
      "Manage internal Linux and Windows machines that have no direct internet access. Store DEB, MSI, and EXE installers locally with SHA-256 verification and deploy over your internal network.",
    bullets: [
      "Offline & hybrid software repository modes",
      "Self-hosted Guacamole for browser RDP/VNC",
      "Local Ollama AI integration without cloud APIs",
    ],
  },
  {
    title: "Mixed Windows & Linux Fleet Management",
    icon: Layers,
    description:
      "Unify SSH-managed Ubuntu/Debian servers and WinRM-managed Windows 7/10/11 workstations inside one inventory, playbook library, and job execution queue.",
    bullets: [
      "Ansible INI inventory import & OS grouping",
      "Controlled Windows MSI/EXE & Linux DEB playbooks",
      "Per-host status tracking and verification",
    ],
  },
  {
    title: "Centralized Remote Access Console",
    icon: Server,
    description:
      "Replace scattered desktop clients with one audited browser workspace offering multi-tab SSH terminals, SFTP file transfers, loopback SSH tunnels, RDP, and VNC.",
    bullets: [
      "Pinned SSH host-key verification",
      "Managed SSH tunnels for localhost-only VNC",
      "Single-use hashed WebSocket terminal tickets",
    ],
  },
  {
    title: "Audited Operations & Compliance",
    icon: ShieldCheck,
    description:
      "Enforce syntax-checked playbook approvals with content-hash pinning, granular RBAC roles, secret redaction, and exportable CSV/PDF execution reports.",
    bullets: [
      "Immutable security audit trail",
      "Hash-verified playbook approval gate",
      "Automated stale job & session recovery on restart",
    ],
  },
];

export function SolutionsPage({ onNavigate }: SolutionsPageProps) {
  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-10">
      <div className="text-center space-y-3 max-w-2xl mx-auto">
        <h1 className="text-3xl sm:text-4xl font-extrabold text-nx-text">Solutions</h1>
        <p className="text-sm sm:text-base text-nx-muted">
          Built for system administrators operating self-hosted infrastructure across Linux and
          Windows environments.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {SOLUTIONS.map((sol) => {
          const Icon = sol.icon;
          return (
            <div
              key={sol.title}
              className="p-6 rounded-2xl bg-nx-surface border border-nx space-y-4"
            >
              <div className="inline-flex p-3 rounded-xl bg-blue-500/15 border border-blue-500/25 text-sky-700 dark:text-sky-400">
                <Icon size={22} />
              </div>
              <h2 className="text-lg font-bold text-nx-text">{sol.title}</h2>
              <p className="text-sm text-nx-muted leading-relaxed">{sol.description}</p>
              <ul className="space-y-1.5 text-xs text-nx-secondary">
                {sol.bullets.map((b) => (
                  <li key={b} className="flex items-center gap-2">
                    <span className="h-1.5 w-1.5 rounded-full bg-sky-400 shrink-0" />
                    {b}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>

      <div className="text-center pt-4">
        <button
          type="button"
          onClick={() => onNavigate("/login")}
          className="inline-flex items-center gap-2 px-6 py-3 rounded-full bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold"
        >
          Sign In to Console <ArrowRight size={15} />
        </button>
      </div>
    </div>
  );
}
