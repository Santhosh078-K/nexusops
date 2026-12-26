import { ShieldCheck } from "lucide-react";
import { ArchitectureDiagram } from "../components/ArchitectureDiagram";

const SECURITY_PILLARS = [
  {
    title: "Pinned SSH Host Keys",
    detail: "Remote terminals, SFTP, SSH tunnels, and VNC SSH tunnels verify the server SHA-256 fingerprint during the AsyncSSH handshake.",
  },
  {
    title: "Encrypted Credentials at Rest",
    detail: "SSH passwords, private keys, RDP/VNC passwords, and vault secrets use Fernet/MultiFernet encryption and are never returned by APIs.",
  },
  {
    title: "Validated Playbook Execution",
    detail: "Playbooks require passing Ansible syntax-check and matching SHA-256 content hashes before approval and execution.",
  },
  {
    title: "Single-Use WebSocket Tickets",
    detail: "Terminal WebSockets consume hashed database tickets atomically with Origin validation and per-user session limits.",
  },
];

export function ArchitecturePage() {
  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-14">
      <div className="text-center space-y-3 max-w-2xl mx-auto">
        <h1 className="text-3xl sm:text-4xl font-extrabold text-nx-text">System Architecture</h1>
        <p className="text-sm sm:text-base text-nx-muted">
          How NexusOps connects the browser console, FastAPI control plane, Ansible Core engine,
          and remote access gateways.
        </p>
      </div>

      <ArchitectureDiagram />

      <div className="space-y-6">
        <h2 className="text-xl font-bold text-nx-text text-center">Core Security &amp; Reliability Design</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {SECURITY_PILLARS.map((p) => (
            <div key={p.title} className="p-5 rounded-2xl bg-nx-surface border border-nx space-y-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
                <ShieldCheck size={16} className="text-emerald-700 dark:text-emerald-400" />
                {p.title}
              </div>
              <p className="text-xs text-nx-muted leading-relaxed">{p.detail}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
