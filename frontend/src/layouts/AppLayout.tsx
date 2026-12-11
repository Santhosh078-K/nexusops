import React, { useState } from "react";
import {
  Activity,
  Bell,
  ChevronLeft,
  ChevronRight,
  Clock,
  FileCode2,
  FileText,
  LayoutDashboard,
  LogOut,
  Package,
  Search,
  Server,
  Settings,
  ShieldAlert,
  Sparkles,
  Terminal,
  Users,
} from "lucide-react";
import type { User } from "../types";

export type NavSection =
  | "dashboard"
  | "inventory"
  | "playbooks"
  | "studio"
  | "recommendations"
  | "deployments"
  | "jobs"
  | "monitoring"
  | "reports"
  | "schedules"
  | "users"
  | "audit"
  | "settings";

interface AppLayoutProps {
  user: User;
  activeSection: NavSection;
  onSelectSection: (section: NavSection) => void;
  onLogout: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: NavSection; label: string; icon: React.ElementType; adminOnly?: boolean }[] = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "inventory", label: "Inventory", icon: Server },
  { id: "playbooks", label: "Playbooks", icon: FileCode2 },
  { id: "studio", label: "Playbook Studio", icon: Sparkles },
  { id: "recommendations", label: "Recommendations", icon: ShieldAlert },
  { id: "deployments", label: "Deployments", icon: Package },
  { id: "jobs", label: "Jobs", icon: Terminal },
  { id: "monitoring", label: "Monitoring", icon: Activity },
  { id: "reports", label: "Reports", icon: FileText },
  { id: "schedules", label: "Schedules", icon: Clock },
  { id: "users", label: "Users", icon: Users, adminOnly: true },
  { id: "audit", label: "Audit Logs", icon: ShieldAlert },
  { id: "settings", label: "Settings", icon: Settings, adminOnly: true },
];

export function AppLayout({
  user,
  activeSection,
  onSelectSection,
  onLogout,
  children,
}: AppLayoutProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  const visibleItems = NAV_ITEMS.filter(
    (item) => !item.adminOnly || user.role === "administrator"
  );

  return (
    <div className="flex flex-col h-screen bg-[#070d19] text-slate-100 overflow-hidden">
      {/* Top Navigation Bar */}
      <header className="h-14 border-b border-slate-800/80 bg-[#0b1324] flex items-center justify-between px-4 shrink-0">
        <div className="flex items-center gap-3">
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-blue-500 to-cyan-400 flex items-center justify-center font-extrabold text-slate-950 text-sm shadow-lg shadow-blue-500/25">
            N
          </div>
          <div>
            <div className="text-sm font-bold tracking-wider text-white leading-tight">
              NEXUSOPS
            </div>
            <div className="text-[10px] text-slate-400 leading-tight">
              One Interface. Every Server. Complete Control.
            </div>
          </div>
        </div>

        {/* Centered Search */}
        <div className="relative hidden md:block w-full max-w-md mx-4">
          <Search
            size={15}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500"
          />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search hosts, playbooks, jobs..."
            className="w-full pl-9 pr-3 py-1.5 text-xs rounded-lg bg-[#070d19] border border-slate-800 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500"
          />
        </div>

        {/* Right Controls */}
        <div className="flex items-center gap-3">
          <button
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60 relative"
            title="Notifications"
          >
            <Bell size={17} />
          </button>

          <div className="flex items-center gap-2.5 pl-3 border-l border-slate-800">
            <div className="h-7 w-7 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center text-xs font-semibold text-blue-300 uppercase">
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
          >
            <LogOut size={16} />
          </button>
        </div>
      </header>

      <div className="flex flex-1 min-h-0 overflow-hidden">
        {/* Left Sidebar */}
        <aside
          className={`${
            collapsed ? "w-16" : "w-56"
          } flex flex-col border-r border-slate-800/80 bg-[#0b1324] transition-all duration-200 shrink-0`}
        >
          <div className="flex items-center justify-end px-2 pt-2">
            <button
              onClick={() => setCollapsed(!collapsed)}
              className="p-1 rounded text-slate-500 hover:text-white hover:bg-slate-800/60"
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
            </button>
          </div>

          <nav className="flex-1 overflow-y-auto py-1 px-2 space-y-0.5">
            {visibleItems.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => onSelectSection(item.id)}
                  className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-xs font-medium transition-colors ${
                    isActive
                      ? "bg-gradient-to-r from-blue-600/30 to-blue-600/10 text-white border-l-2 border-blue-400"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/40"
                  }`}
                  title={collapsed ? item.label : undefined}
                >
                  <Icon size={16} className={isActive ? "text-blue-400 shrink-0" : "shrink-0"} />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </button>
              );
            })}
          </nav>

          {/* System Status Card */}
          {!collapsed && (
            <div className="m-3 p-3 rounded-xl bg-[#070d19] border border-slate-800/80 space-y-2">
              <div className="text-[11px] font-semibold text-slate-300">
                System Status
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                All Systems Operational
              </div>
              <div className="pt-1 border-t border-slate-800/80 text-[10px] text-slate-400 space-y-0.5">
                <div className="flex justify-between">
                  <span>Ansible</span>
                  <span className="text-slate-300">Core 2.20</span>
                </div>
                <div className="flex justify-between">
                  <span>Database</span>
                  <span className="text-slate-300">SQLite</span>
                </div>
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
