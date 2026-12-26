import {
  Activity,
  Bot,
  CalendarClock,
  CheckCircle2,
  FileBarChart,
  FileCode2,
  FolderSync,
  LineChart,
  Monitor,
  MonitorPlay,
  Package,
  Play,
  Server,
  ShieldCheck,
  Terminal,
  Workflow,
} from "lucide-react";
import type { ElementType } from "react";

export const GITHUB_REPO_URL = "https://github.com/Santhosh078-K/nexusops";

export type PublicPath =
  | "/"
  | "/features"
  | "/solutions"
  | "/architecture"
  | "/documentation"
  | "/about"
  | "/login";

export const PUBLIC_NAV_ITEMS: { label: string; path: PublicPath }[] = [
  { label: "Home", path: "/" },
  { label: "Features", path: "/features" },
  { label: "Solutions", path: "/solutions" },
  { label: "Architecture", path: "/architecture" },
  { label: "Documentation", path: "/documentation" },
  { label: "About", path: "/about" },
];

export interface FeatureItem {
  id: string;
  title: string;
  description: string;
  category: "automation" | "remote" | "operations" | "security";
  status: "Available" | "Gateway Required" | "Optional Local";
  icon: ElementType;
  accent: string;
}

export const FEATURES: FeatureItem[] = [
  {
    id: "inventory",
    title: "Infrastructure Inventory",
    description:
      "Organize Windows and Linux hosts, import Ansible INI inventories, track groups, OS facts, and run connectivity checks.",
    category: "operations",
    status: "Available",
    icon: Server,
    accent: "text-blue-400 bg-blue-500/15 border-blue-500/25",
  },
  {
    id: "ansible",
    title: "Ansible Automation",
    description:
      "Execute Ansible playbooks across selected hosts and groups with check mode, forks, extra variables, and live job tracking.",
    category: "automation",
    status: "Available",
    icon: Workflow,
    accent: "text-sky-400 bg-sky-500/15 border-sky-500/25",
  },
  {
    id: "playbooks",
    title: "Playbook Management",
    description:
      "Edit, version, YAML-validate, syntax-check, and approve playbooks with content-hash enforcement before execution.",
    category: "automation",
    status: "Available",
    icon: FileCode2,
    accent: "text-cyan-400 bg-cyan-500/15 border-cyan-500/25",
  },
  {
    id: "software",
    title: "Software Deployment",
    description:
      "Manage MSI, EXE, and DEB packages across offline, online, and hybrid modes with SHA-256 verification and per-host status.",
    category: "automation",
    status: "Available",
    icon: Package,
    accent: "text-indigo-400 bg-indigo-500/15 border-indigo-500/25",
  },
  {
    id: "ssh",
    title: "SSH Remote Terminal",
    description:
      "Multi-tab browser terminal over AsyncSSH and WebSockets with pinned host keys, single-use tickets, and saved profiles.",
    category: "remote",
    status: "Available",
    icon: Terminal,
    accent: "text-emerald-400 bg-emerald-500/15 border-emerald-500/25",
  },
  {
    id: "sftp",
    title: "SFTP File Transfer",
    description:
      "Dual-pane remote file browser supporting uploads, streaming downloads, rename, chmod, mkdir, delete, and transfer history.",
    category: "remote",
    status: "Available",
    icon: FolderSync,
    accent: "text-teal-400 bg-teal-500/15 border-teal-500/25",
  },
  {
    id: "vnc",
    title: "VNC Remote Desktop",
    description:
      "Connect to TigerVNC, TightVNC, RealVNC, and UltraVNC desktops inside the browser including managed SSH tunneling.",
    category: "remote",
    status: "Gateway Required",
    icon: MonitorPlay,
    accent: "text-blue-300 bg-blue-500/15 border-blue-500/25",
  },
  {
    id: "rdp",
    title: "RDP Remote Desktop",
    description:
      "Access Windows desktops via Apache Guacamole with NLA support, encrypted credentials, clipboard controls, and token revocation.",
    category: "remote",
    status: "Gateway Required",
    icon: Monitor,
    accent: "text-sky-300 bg-sky-500/15 border-sky-500/25",
  },
  {
    id: "monitoring",
    title: "Server Monitoring",
    description:
      "Integrate with Zabbix JSON-RPC to synchronize monitored hosts, track availability, view active problems, and acknowledge alerts.",
    category: "operations",
    status: "Optional Local",
    icon: Activity,
    accent: "text-cyan-300 bg-cyan-500/15 border-cyan-500/25",
  },
  {
    id: "reports",
    title: "Reports & Analytics",
    description:
      "Filter playbook execution history and export UTF-8 CSV datasets or paginated PDF audit reports with secret redaction.",
    category: "operations",
    status: "Available",
    icon: FileBarChart,
    accent: "text-blue-400 bg-blue-500/15 border-blue-500/25",
  },
  {
    id: "scheduling",
    title: "Task Scheduling",
    description:
      "Configure one-time, daily, weekly, monthly, and cron schedules in Asia/Kolkata (UTC storage) with maintenance windows.",
    category: "automation",
    status: "Available",
    icon: CalendarClock,
    accent: "text-purple-400 bg-purple-500/15 border-purple-500/25",
  },
  {
    id: "audit",
    title: "Audit Logs",
    description:
      "Track authentication, playbook approvals, remote sessions, software deployments, and RBAC changes in a centralized audit trail.",
    category: "security",
    status: "Available",
    icon: ShieldCheck,
    accent: "text-emerald-400 bg-emerald-500/15 border-emerald-500/25",
  },
  {
    id: "ai",
    title: "AI-Assisted Automation",
    description:
      "Connect to a self-hosted Ollama server to draft Ansible YAML playbooks and troubleshoot redacted job errors locally.",
    category: "automation",
    status: "Optional Local",
    icon: Bot,
    accent: "text-purple-300 bg-purple-500/15 border-purple-500/25",
  },
];

export const WORKFLOW_STEPS: {
  step: number;
  title: string;
  description: string;
  icon: ElementType;
}[] = [
  {
    step: 1,
    title: "Connect Infrastructure",
    description: "Link SSH Linux nodes and WinRM Windows hosts over your private LAN.",
    icon: Server,
  },
  {
    step: 2,
    title: "Discover & Organize Hosts",
    description: "Import INI inventories, verify connectivity, and group hosts by OS or role.",
    icon: CheckCircle2,
  },
  {
    step: 3,
    title: "Create Automation Workflows",
    description: "Draft playbooks, run syntax validation, and approve content hashes.",
    icon: FileCode2,
  },
  {
    step: 4,
    title: "Execute & Manage Operations",
    description: "Run jobs, deploy packages, schedule tasks, or open SSH/SFTP/RDP/VNC sessions.",
    icon: Play,
  },
  {
    step: 5,
    title: "Monitor & Generate Reports",
    description: "Review Zabbix alerts, audit trails, and export CSV/PDF execution reports.",
    icon: LineChart,
  },
];

export const ROUTE_META: Record<string, { title: string; description: string }> = {
  "/": {
    title: "NexusOps — One Platform. Complete Infrastructure Control.",
    description:
      "Automate, monitor, and manage Windows and Linux infrastructure from one self-hosted platform combining Ansible automation, SSH/SFTP, VNC/RDP remote access, and audit logging.",
  },
  "/features": {
    title: "Features — NexusOps",
    description:
      "Explore NexusOps capabilities: inventory, Ansible automation, playbook validation, software deployment, SSH, SFTP, VNC, RDP, Zabbix monitoring, reports, and local AI.",
  },
  "/solutions": {
    title: "Solutions — NexusOps",
    description:
      "See how NexusOps supports private air-gapped LANs, mixed Windows and Linux fleets, secure remote access teams, and compliance-focused IT operations.",
  },
  "/architecture": {
    title: "Architecture — NexusOps",
    description:
      "Technical architecture of NexusOps: React frontend, FastAPI backend, SQLite/SQLAlchemy database, Ansible Core engine, AsyncSSH, Apache Guacamole, Zabbix, and Ollama.",
  },
  "/documentation": {
    title: "Documentation — NexusOps",
    description:
      "Setup guide, environment variables, offline Guacamole RDP/VNC deployment, and security defaults for self-hosting NexusOps.",
  },
  "/about": {
    title: "About — NexusOps",
    description:
      "About NexusOps — an open-source, self-hosted IT infrastructure automation and remote operations platform.",
  },
  "/login": {
    title: "Sign In — NexusOps",
    description: "Sign in to your self-hosted NexusOps infrastructure operations console.",
  },
  "/app": {
    title: "Console — NexusOps",
    description: "NexusOps authenticated infrastructure automation and remote access console.",
  },
};
