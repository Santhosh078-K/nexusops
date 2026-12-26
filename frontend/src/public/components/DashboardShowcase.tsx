import { useState } from "react";
import {
  Activity,
  CheckCircle2,
  FileBarChart,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  LayoutDashboard,
  Monitor,
  MonitorPlay,
  Play,
  Server,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { DashboardPreview } from "./DashboardPreview";

type ShowcaseTab = "dashboard" | "inventory" | "playbooks" | "remote" | "reports";

const SHOWCASE_TABS: {
  id: ShowcaseTab;
  label: string;
  icon: typeof LayoutDashboard;
  caption: string;
}[] = [
  {
    id: "dashboard",
    label: "Main Dashboard",
    icon: LayoutDashboard,
    caption: "Real-time fleet health, KPI counters, recent activity, and quick onboarding actions.",
  },
  {
    id: "inventory",
    label: "Inventory Management",
    icon: Server,
    caption: "Searchable Linux & Windows hosts with INI import, OS groups, and async connectivity polling.",
  },
  {
    id: "playbooks",
    label: "Playbook Execution",
    icon: FileCode2,
    caption: "YAML validation, Ansible syntax-check, content-hash approval, and guided execution.",
  },
  {
    id: "remote",
    label: "Remote Access",
    icon: Terminal,
    caption: "Unified SSH terminal, dual-pane SFTP, loopback SSH tunnels, Windows RDP, and VNC desktop.",
  },
  {
    id: "reports",
    label: "Monitoring & Reports",
    icon: FileBarChart,
    caption: "Zabbix alerts integration alongside filtered UTF-8 CSV and PDF execution exports.",
  },
];

export function DashboardShowcase() {
  const [active, setActive] = useState<ShowcaseTab>("dashboard");
  const currentTab = SHOWCASE_TABS.find((t) => t.id === active)!;

  return (
    <div className="space-y-6">
      {/* Tab Controls */}
      <div className="flex flex-wrap justify-center gap-2">
        {SHOWCASE_TABS.map((tab) => {
          const Icon = tab.icon;
          const isActive = tab.id === active;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActive(tab.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-medium border transition-all ${
                isActive
                  ? "bg-blue-600/20 border-blue-400/50 text-sky-300 shadow-sm shadow-blue-500/20"
                  : "bg-nx-surface border-nx text-nx-muted hover:text-nx-text hover:border-nx"
              }`}
            >
              <Icon size={14} />
              {tab.label}
            </button>
          );
        })}
      </div>

      <p className="text-center text-sm text-nx-muted max-w-2xl mx-auto">
        {currentTab.caption}{" "}
        <span className="text-xs text-nx-subtle-text">(Sample UI preview data)</span>
      </p>

      {/* Active Preview Panel */}
      <div className="max-w-5xl mx-auto">
        {active === "dashboard" && <DashboardPreview />}

        {active === "inventory" && (
          <div className="rounded-2xl border border-blue-400/25 bg-nx-subtle p-5 shadow-2xl space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-nx pb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
                <Server size={16} className="text-blue-700 dark:text-blue-400" /> Inventory Management
              </div>
              <span className="text-[11px] text-sky-700 dark:text-sky-300 bg-blue-500/10 border border-blue-400/25 px-2.5 py-0.5 rounded-full">
                Sample Preview
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-nx-muted border-b border-nx">
                  <tr>
                    <th className="pb-2.5 pr-4">Hostname</th>
                    <th className="pb-2.5 pr-4">IP Address</th>
                    <th className="pb-2.5 pr-4">OS</th>
                    <th className="pb-2.5 pr-4">Protocol</th>
                    <th className="pb-2.5 pr-4">Group</th>
                    <th className="pb-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-divider">
                  {[
                    ["web-prod-01", "10.0.1.11", "Ubuntu 24.04", "SSH", "Linux Servers", "Online"],
                    ["db-core-02", "10.0.1.24", "Debian 12", "SSH", "Databases", "Online"],
                    ["win-app-01", "10.0.2.15", "Windows 11", "WinRM", "Windows 11", "Online"],
                    ["branch-pc-04", "10.0.2.48", "Windows 10", "WinRM", "Workstations", "Offline"],
                  ].map(([hn, ip, os, proto, grp, st]) => (
                    <tr key={hn}>
                      <td className="py-3 pr-4 font-medium text-nx-text">{hn}</td>
                      <td className="py-3 pr-4 font-mono text-nx-secondary">{ip}</td>
                      <td className="py-3 pr-4 text-nx-secondary">{os}</td>
                      <td className="py-3 pr-4 text-sky-700 dark:text-sky-400">{proto}</td>
                      <td className="py-3 pr-4 text-nx-muted">{grp}</td>
                      <td className="py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${
                            st === "Online"
                              ? "bg-emerald-500/15 text-emerald-400"
                              : "bg-rose-500/15 text-rose-400"
                          }`}
                        >
                          {st}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {active === "playbooks" && (
          <div className="rounded-2xl border border-blue-400/25 bg-nx-subtle p-5 shadow-2xl space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-nx pb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
                <FileCode2 size={16} className="text-cyan-700 dark:text-cyan-400" /> linux_system_info_audit.yml
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 size={12} /> Syntax Valid
                </span>
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-blue-500/15 text-sky-700 dark:text-sky-300">
                  <ShieldCheck size={12} /> Hash Approved
                </span>
                <span className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-blue-600 text-white font-medium">
                  <Play size={11} /> Execute
                </span>
              </div>
            </div>
            <pre className="p-4 rounded-xl bg-nx-code border border-nx text-xs font-mono text-nx-code-text overflow-x-auto leading-relaxed">
{`---
- name: Linux System Information Audit (Read-Only)
  hosts: all
  gather_facts: true
  tasks:
    - name: Report OS, kernel, and memory facts
      ansible.builtin.debug:
        msg:
          hostname: "{{ ansible_facts['hostname'] }}"
          os: "{{ ansible_facts['distribution'] }} {{ ansible_facts['distribution_version'] }}"
          kernel: "{{ ansible_facts['kernel'] }}"
          memory_mb: "{{ ansible_facts['memtotal_mb'] }}"`}
            </pre>
          </div>
        )}

        {active === "remote" && (
          <div className="rounded-2xl border border-blue-400/25 bg-nx-subtle p-5 shadow-2xl space-y-4">
            <div className="flex flex-wrap items-center gap-2 border-b border-nx pb-3 text-xs">
              <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600/20 border border-blue-400/40 text-sky-700 dark:text-sky-300 font-medium">
                <Terminal size={13} /> SSH Terminal
              </span>
              <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary">
                <FolderOpen size={13} /> SFTP Files
              </span>
              <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary">
                <Monitor size={13} /> Windows RDP
              </span>
              <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary">
                <MonitorPlay size={13} /> VNC Desktop
              </span>
            </div>
            <div className="rounded-xl bg-nx-subtle border border-nx p-4 font-mono text-xs space-y-1.5 text-nx-secondary">
              <div className="text-sky-700 dark:text-sky-400">[NexusOps] Connected to web-prod-01 (10.0.1.11:22) as opsuser.</div>
              <div className="text-emerald-700 dark:text-emerald-400">[Security] Host key SHA-256 fingerprint verified and pinned.</div>
              <div>
                <span className="text-emerald-700 dark:text-emerald-400">opsuser@web-prod-01</span>:<span className="text-sky-700 dark:text-sky-400">~</span>$ uptime
              </div>
              <div className="text-nx-secondary"> 06:22:14 up 42 days, 11:08,  1 user,  load average: 0.14, 0.18, 0.21</div>
              <div>
                <span className="text-emerald-700 dark:text-emerald-400">opsuser@web-prod-01</span>:<span className="text-sky-700 dark:text-sky-400">~</span>$ <span className="inline-block w-2 h-3.5 bg-sky-400 align-middle" />
              </div>
            </div>
          </div>
        )}

        {active === "reports" && (
          <div className="rounded-2xl border border-blue-400/25 bg-nx-subtle p-5 shadow-2xl space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-nx pb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
                <Activity size={16} className="text-cyan-700 dark:text-cyan-400" /> Monitoring &amp; Export Center
              </div>
              <div className="flex items-center gap-2 text-[11px]">
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600/20 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                  <FileSpreadsheet size={12} /> Export CSV
                </span>
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-600/20 border border-blue-500/30 text-sky-700 dark:text-sky-300">
                  <FileText size={12} /> Export PDF
                </span>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              {[
                { label: "Total Runs", value: "148", cls: "text-nx-text" },
                { label: "Successful", value: "141", cls: "text-emerald-400" },
                { label: "Failed", value: "7", cls: "text-rose-400" },
                { label: "Success Rate", value: "95.3%", cls: "text-sky-400" },
              ].map((stat) => (
                <div key={stat.label} className="p-3.5 rounded-xl bg-nx-surface border border-nx">
                  <div className="text-[11px] text-nx-muted">{stat.label}</div>
                  <div className={`text-xl font-bold mt-1 ${stat.cls}`}>{stat.value}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
