import { ShieldCheck } from "lucide-react";
import { GitHubIcon } from "../components/GitHubIcon";
import { GITHUB_REPO_URL } from "../siteData";

export function AboutPage() {
  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-8">
      <div className="space-y-3">
        <h1 className="text-3xl sm:text-4xl font-extrabold text-nx-text">About NexusOps</h1>
        <p className="text-sm sm:text-base text-nx-secondary leading-relaxed">
          NexusOps is an open-source, self-hosted IT infrastructure automation platform built to
          give system administrators a single interface for managing Windows and Linux fleets with
          Ansible Core, secure remote access, software deployment, scheduling, monitoring, and
          audit reporting.
        </p>
      </div>

      <div className="p-6 rounded-2xl bg-nx-surface border border-nx space-y-4">
        <h2 className="text-lg font-bold text-nx-text flex items-center gap-2">
          <ShieldCheck size={18} className="text-sky-700 dark:text-sky-400" /> Project Principles
        </h2>
        <ul className="space-y-2 text-sm text-nx-muted">
          <li>• Self-hosted first — designed for private LAN and offline environments.</li>
          <li>• Non-destructive integration with existing Ansible inventories and playbooks.</li>
          <li>• Security-by-default: pinned SSH host keys, encrypted credentials, RBAC, and audit logs.</li>
          <li>• Transparent status reporting for optional gateways (Guacamole, Zabbix, Ollama).</li>
        </ul>
      </div>

      <a
        href={GITHUB_REPO_URL}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-nx-subtle hover:bg-nx-chip border border-nx text-sm font-semibold text-nx-text"
      >
        <GitHubIcon size={16} /> View Repository on GitHub
      </a>
    </div>
  );
}
