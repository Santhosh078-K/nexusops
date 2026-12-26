import React, { useState } from "react";
import {
  Activity,
  BellRing,
  Bot,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  FileBarChart,
  FileCode,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  Package,
  Search,
  Server,
  Settings,
  ShieldCheck,
  Terminal,
  Users,
  Workflow,
  X,
} from "lucide-react";
import type { User } from "../types";

export type NavSection =
  | "dashboard"
  | "inventory"
  | "onboarding"
  | "monitoring"
  | "terminal"
  | "rdp"
  | "remote"
  | "playbooks"
  | "studio"
  | "recommendations"
  | "ai"
  | "jobs"
  | "schedules"
  | "deployments"
  | "reports"
  | "users"
  | "audit"
  | "settings";

interface AppLayoutProps {
  user: User;
  activeSection: NavSection;
  onSelectSection: (section: NavSection) => void;
  onGlobalSearch?: (query: string) => void;
  onLogout: () => void;
  children: React.ReactNode;
}

interface NavGroup {
  group: string;
  items: {
    id: NavSection;
    label: string;
    icon: React.ElementType;
    adminOnly?: boolean;
  }[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    group: "OVERVIEW",
    items: [{ id: "dashboard", label: "Dashboard", icon: LayoutDashboard }],
  },
  {
    group: "INFRASTRUCTURE",
    items: [
      { id: "inventory", label: "Inventory", icon: Server },
      { id: "onboarding", label: "Host Onboarding", icon: Server, adminOnly: true },
      { id: "remote", label: "Remote Access", icon: Terminal, adminOnly: true },
      { id: "rdp", label: "Windows RDP", icon: Monitor, adminOnly: true },
      { id: "monitoring", label: "Zabbix Monitoring", icon: Activity },
    ],
  },
  {
    group: "AUTOMATION",
    items: [
      { id: "playbooks", label: "Playbooks", icon: FileCode },
      { id: "studio", label: "Template Studio", icon: FileCode },
      { id: "ai", label: "AI Assistant", icon: Bot },
      { id: "jobs", label: "Jobs & Queue", icon: Workflow },
      { id: "schedules", label: "Scheduling", icon: CalendarClock },
    ],
  },
  {
    group: "SOFTWARE",
    items: [{ id: "deployments", label: "Software Deployment", icon: Package }],
  },
  {
    group: "INSIGHTS",
    items: [{ id: "reports", label: "Reports & Export", icon: FileBarChart }],
  },
  {
    group: "ADMINISTRATION",
    items: [
      { id: "users", label: "Users & Roles", icon: Users, adminOnly: true },
      { id: "audit", label: "Security & Audit", icon: ShieldCheck },
      { id: "settings", label: "System Settings", icon: Settings, adminOnly: true },
    ],
  },
];

export function AppLayout({
  user,
  activeSection,
  onSelectSection,
  onGlobalSearch,
  onLogout,
  children,
}: AppLayoutProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);

  React.useEffect(() => {
    let active = true;
    fetch("/api/health")
      .then((r) => {
        if (active) setApiHealthy(r.ok);
      })
      .catch(() => {
        if (active) setApiHealthy(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const renderNav = (isMobile = false) => (
    <nav className="flex-1 overflow-y-auto py-2 px-2 space-y-4">
      {NAV_GROUPS.map((grp) => {
        const visible = grp.items.filter(
          (item) => !item.adminOnly || user.role === "administrator"
        );
        if (visible.length === 0) return null;
        return (
          <div key={grp.group} className="space-y-0.5">
            {(!collapsed || isMobile) && (
              <div className="px-3 pb-1 text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                {grp.group}
              </div>
            )}
            {visible.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => {
                    onSelectSection(item.id);
                    if (isMobile) setMobileOpen(false);
                  }}
                  title={collapsed && !isMobile ? item.label : undefined}
                  aria-label={item.label}
                  className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-xs font-medium transition-colors ${
                    isActive
                      ? "bg-blue-600/20 text-white border-l-2 border-blue-400"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/40"
                  }`}
                >
                  <Icon
                    size={16}
                    strokeWidth={1.75}
                    className={isActive ? "text-blue-400 shrink-0" : "shrink-0"}
                  />
                  {(!collapsed || isMobile) && (
                    <span className="truncate">{item.label}</span>
                  )}
                </button>
              );
            })}
          </div>
        );
      })}
    </nav>
  );

  return (
    <div className="flex flex-col h-screen bg-[#070d19] text-slate-100 overflow-hidden">
      {/* Top Navigation Bar */}
      <header className="h-14 border-b border-slate-800/80 bg-[#0b1324] flex items-center justify-between px-4 shrink-0">
        <div className="flex items-center gap-3">
          <button
            onClick={() => setMobileOpen(!mobileOpen)}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
            aria-label="Toggle navigation menu"
          >
            {mobileOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-blue-500 to-cyan-400 flex items-center justify-center font-extrabold text-slate-950 text-sm shadow-lg shadow-blue-500/25">
            <ShieldCheck size={18} />
          </div>
          <div>
            <div className="text-sm font-bold tracking-wider text-white leading-tight">
              NexusOps
            </div>
            <div className="text-[10px] text-slate-400 leading-tight">
              Smart Infrastructure. Simplified Operations.
            </div>
          </div>
        </div>

        {/* Global Search */}
        <div className="relative hidden md:block w-full max-w-md mx-4">
          <Search
            size={15}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500"
          />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                onGlobalSearch?.(searchQuery.trim());
              }
            }}
            placeholder="Search inventory hosts (press Enter)..."
            aria-label="Global inventory search"
            className="w-full pl-9 pr-3 py-1.5 text-xs rounded-lg bg-[#070d19] border border-slate-800 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500"
          />
        </div>

        {/* Right Controls */}
        <div className="flex items-center gap-3">
          <button
            onClick={() => onSelectSection("jobs")}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60"
            title="Notifications & Jobs"
            aria-label="Notifications"
          >
            <BellRing size={17} />
          </button>

          {user.role === "administrator" && (
            <button
              onClick={() => onSelectSection("settings")}
              className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60"
              title="System Settings"
              aria-label="System Settings"
            >
              <Settings size={17} />
            </button>
          )}

          <div className="flex items-center gap-2.5 pl-3 border-l border-slate-800">
            <div className="h-7 w-7 rounded-full bg-blue-600/30 border border-blue-500/40 flex items-center justify-center text-xs font-semibold text-blue-300 uppercase">
              {user.username.slice(0, 2)}
            </div>
            <div className="hidden sm:block text-left">
              <div className="text-xs font-semibold text-slate-200 leading-tight">
                {user.username}
              </div>
              <div className="text-[10px] text-slate-400 capitalize leading-tight">
                {user.role}
              </div>
            </div>
          </div>

          <button
            onClick={onLogout}
            className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
            title="Sign out"
            aria-label="Sign out"
          >
            <LogOut size={16} />
          </button>
        </div>
      </header>

      <div className="flex flex-1 min-h-0 overflow-hidden relative">
        {/* Mobile Drawer */}
        {mobileOpen && (
          <div className="lg:hidden fixed inset-0 z-40 bg-black/60" onClick={() => setMobileOpen(false)}>
            <aside
              className="w-64 h-full bg-[#0b1324] border-r border-slate-800 flex flex-col pt-3"
              onClick={(e) => e.stopPropagation()}
            >
              {renderNav(true)}
            </aside>
          </div>
        )}

        {/* Desktop Sidebar */}
        <aside
          className={`hidden lg:flex ${
            collapsed ? "w-16" : "w-56"
          } flex-col border-r border-slate-800/80 bg-[#0b1324] transition-all duration-200 shrink-0`}
        >
          <div className="flex items-center justify-end px-2 pt-2">
            <button
              onClick={() => setCollapsed(!collapsed)}
              className="p-1 rounded text-slate-500 hover:text-white hover:bg-slate-800/60"
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
            </button>
          </div>

          {renderNav(false)}

          {!collapsed && (
            <div className="m-3 p-3 rounded-xl bg-[#070d19] border border-slate-800/80 space-y-1.5">
              <div
                className={`flex items-center gap-1.5 text-[11px] font-semibold ${
                  apiHealthy === false
                    ? "text-rose-400"
                    : apiHealthy === true
                    ? "text-emerald-400"
                    : "text-slate-400"
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    apiHealthy === false
                      ? "bg-rose-400"
                      : apiHealthy === true
                      ? "bg-emerald-400 animate-pulse"
                      : "bg-slate-500"
                  }`}
                />
                {apiHealthy === false
                  ? "API Unreachable"
                  : apiHealthy === true
                  ? "API Connected"
                  : "Checking API..."}
              </div>
              <div className="text-[10px] text-slate-400">
                {apiHealthy === false
                  ? "Verify backend service on port 8001"
                  : "Control node health check"}
              </div>
            </div>
          )}
        </aside>

        {/* Main Content */}
        <main className="flex-1 overflow-y-auto p-5 bg-[#070d19]">
          {children}
        </main>
      </div>
    </div>
  );
}
