import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  CalendarClock,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FileCode2,
  HelpCircle,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  Moon,
  Package,
  Search,
  Server,
  Settings,
  ShieldCheck,
  Sun,
  Terminal,
  UserPlus,
  Users,
  Workflow,
  X,
} from "lucide-react";
import type { User } from "../types";
import { CommandPalette, type CommandItem } from "../components/glass";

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

interface NavItem {
  id: NavSection;
  label: string;
  group: string;
  icon: React.ElementType;
  adminOnly?: boolean;
  description?: string;
}

const PRIMARY_NAV: NavItem[] = [
  { id: "dashboard", label: "Dashboard", group: "Overview", icon: LayoutDashboard, description: "Infrastructure command centre" },
  { id: "inventory", label: "Inventory", group: "Infrastructure", icon: Server, description: "Manage Windows & Linux hosts" },
  { id: "onboarding", label: "Host Onboarding", group: "Infrastructure", icon: UserPlus, adminOnly: true, description: "Guided SSH & WinRM enrollment" },
  { id: "playbooks", label: "Automation", group: "Automation", icon: FileCode2, description: "Playbook library & execution" },
  { id: "studio", label: "Template Studio", group: "Automation", icon: FileCode2, description: "Create & version YAML playbooks" },
  { id: "jobs", label: "Jobs & Queue", group: "Automation", icon: Workflow, description: "Live & historical playbook runs" },
  { id: "ai", label: "AI Assistant", group: "Automation", icon: Bot, description: "Local Ollama playbook assistant" },
  { id: "deployments", label: "Deployments", group: "Software", icon: Package, description: "MSI, EXE & DEB rollout manager" },
  { id: "remote", label: "Remote Access", group: "Remote", icon: Terminal, adminOnly: true, description: "SSH, SFTP, Tunnels, VNC & RDP" },
  { id: "rdp", label: "Windows RDP", group: "Remote", icon: Monitor, adminOnly: true, description: "Guacamole HTML5 Windows desktop" },
  { id: "monitoring", label: "Monitoring", group: "Operations", icon: Activity, description: "Zabbix health & active alerts" },
  { id: "reports", label: "Reports", group: "Insights", icon: BarChart3, description: "CSV & PDF execution exports" },
  { id: "schedules", label: "Schedules", group: "Automation", icon: CalendarClock, description: "Recurring jobs & calendar" },
  { id: "users", label: "Users & Access", group: "Admin", icon: Users, adminOnly: true, description: "RBAC roles & user accounts" },
  { id: "audit", label: "Audit Logs", group: "Admin", icon: ShieldCheck, description: "Security & operational events" },
  { id: "settings", label: "Settings", group: "Admin", icon: Settings, adminOnly: true, description: "Platform & integration config" },
];

const SIDEBAR_GROUPS: { label: string; ids: NavSection[] }[] = [
  { label: "", ids: ["dashboard"] },
  { label: "OPERATIONS", ids: ["inventory", "playbooks", "deployments", "remote", "monitoring"] },
  { label: "INSIGHTS", ids: ["reports", "schedules"] },
  { label: "SYSTEM", ids: ["users", "audit", "settings"] },
];

function NexusLogo({ collapsed }: { collapsed?: boolean }) {
  return (
    <div className="flex items-center gap-3 min-w-0">
      <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-cyan-400 via-blue-500 to-violet-600 flex items-center justify-center shadow-[0_0_24px_-4px_rgba(56,189,248,0.6)] shrink-0">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M4.5 18.5V6.5C4.5 5.4 5.8 4.9 6.6 5.6L17.4 18.4C18.2 19.1 19.5 18.6 19.5 17.5V5.5"
            stroke="white"
            strokeWidth="2.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      {!collapsed && (
        <div className="min-w-0">
          <div className="text-[17px] font-bold tracking-tight text-white leading-tight truncate">
            Nexus<span className="text-sky-400">Ops</span>
          </div>
          <div className="text-[10px] text-slate-400 leading-tight truncate">
            Infrastructure Operations
          </div>
        </div>
      )}
    </div>
  );
}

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
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return localStorage.getItem("nexusops_theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });
  const [apiHealthy, setApiHealthy] = useState<boolean | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "light") {
      root.classList.remove("dark");
      root.classList.add("light");
    } else {
      root.classList.remove("light");
      root.classList.add("dark");
    }
    try {
      localStorage.setItem("nexusops_theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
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

  // Global Ctrl+K / Cmd+K shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const visibleItems = useMemo(
    () => PRIMARY_NAV.filter((it) => !it.adminOnly || user.role === "administrator"),
    [user.role]
  );

  const navById = useMemo(() => {
    const m = new Map<NavSection, NavItem>();
    for (const item of visibleItems) m.set(item.id, item);
    return m;
  }, [visibleItems]);

  const currentMeta = navById.get(activeSection) ?? {
    id: activeSection,
    label: activeSection === "terminal" ? "Remote Access" : activeSection,
    group: "Workspace",
    icon: LayoutDashboard,
  };

  const commandItems: CommandItem[] = useMemo(
    () => [
      ...visibleItems.map((it) => ({
        id: it.id,
        label: it.label,
        description: it.description,
        group: it.group,
        icon: it.icon,
        action: () => onSelectSection(it.id),
      })),
      {
        id: "toggle-theme",
        label: theme === "dark" ? "Switch to Light Theme" : "Switch to Dark Glass Theme",
        description: "Toggle interface appearance",
        group: "Preferences",
        icon: theme === "dark" ? Sun : Moon,
        action: () => setTheme((t) => (t === "dark" ? "light" : "dark")),
      },
      {
        id: "logout",
        label: "Sign Out",
        description: "End the current NexusOps session",
        group: "Account",
        icon: LogOut,
        action: onLogout,
      },
    ],
    [visibleItems, onSelectSection, theme, onLogout]
  );

  const isNavHighlighted = (id: NavSection) => {
    if (activeSection === id) return true;
    if (id === "playbooks" && ["studio", "recommendations", "jobs", "ai"].includes(activeSection)) return true;
    if (id === "remote" && ["terminal", "rdp"].includes(activeSection)) return true;
    if (id === "inventory" && activeSection === "onboarding") return true;
    return false;
  };

  const renderSidebarContent = (isMobile = false) => {
    const isCollapsed = collapsed && !isMobile;
    return (
      <div className="relative flex flex-col h-full overflow-hidden">
        {/* Ambient sidebar glow wave matching reference */}
        <svg
          aria-hidden="true"
          viewBox="0 0 280 220"
          className="pointer-events-none absolute bottom-0 left-0 w-full opacity-55"
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id="sbWave1" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.45" />
              <stop offset="55%" stopColor="#8b5cf6" stopOpacity="0.42" />
              <stop offset="100%" stopColor="#2563eb" stopOpacity="0.1" />
            </linearGradient>
            <linearGradient id="sbWave2" x1="0" y1="1" x2="1" y2="0">
              <stop offset="0%" stopColor="#a855f7" stopOpacity="0.35" />
              <stop offset="60%" stopColor="#22d3ee" stopOpacity="0.25" />
              <stop offset="100%" stopColor="#1d4ed8" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d="M-20 155 C60 80, 140 210, 300 95 L300 240 L-20 240 Z" fill="url(#sbWave1)" />
          <path d="M-20 185 C80 110, 190 220, 300 135 L300 240 L-20 240 Z" fill="url(#sbWave2)" />
        </svg>

        {/* Brand Header */}
        <div
          className={`relative z-10 px-4 pt-5 pb-4 flex items-center ${
            isCollapsed ? "justify-center" : "justify-between"
          }`}
        >
          <button
            type="button"
            onClick={() => {
              onSelectSection("dashboard");
              if (isMobile) setMobileOpen(false);
            }}
            className="text-left focus:outline-none"
          >
            <NexusLogo collapsed={isCollapsed} />
          </button>
          {!isMobile && !isCollapsed && (
            <button
              onClick={() => setCollapsed(true)}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
              title="Collapse sidebar"
              aria-label="Collapse sidebar"
            >
              <ChevronLeft size={15} />
            </button>
          )}
        </div>

        {!isMobile && isCollapsed && (
          <div className="relative z-10 flex justify-center pb-2">
            <button
              onClick={() => setCollapsed(false)}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
              title="Expand sidebar"
              aria-label="Expand sidebar"
            >
              <ChevronRight size={15} />
            </button>
          </div>
        )}

        {/* Navigation Links */}
        <nav className="relative z-10 flex-1 overflow-y-auto px-3 py-1 space-y-3" aria-label="Sidebar navigation">
          {SIDEBAR_GROUPS.map((grp, gi) => {
            const items = grp.ids
              .map((id) => navById.get(id))
              .filter((x): x is NavItem => Boolean(x));
            if (items.length === 0) return null;
            return (
              <div key={gi} className="space-y-1">
                {grp.label && !isCollapsed && (
                  <div className="px-3 pt-1 pb-0.5 text-[10px] font-semibold tracking-widest text-slate-500 uppercase">
                    {grp.label}
                  </div>
                )}
                {items.map((item) => {
                  const Icon = item.icon;
                  const active = isNavHighlighted(item.id);
                  return (
                    <button
                      key={item.id}
                      onClick={() => {
                        onSelectSection(item.id);
                        if (isMobile) setMobileOpen(false);
                      }}
                      title={isCollapsed ? item.label : undefined}
                      aria-label={item.label}
                      className={`group w-full flex items-center gap-3 rounded-xl text-[13px] font-medium transition-all duration-150 ${
                        isCollapsed ? "justify-center px-2 py-2.5" : "px-3.5 py-2.5"
                      } ${
                        active
                          ? "glass-pill-active text-white"
                          : "text-slate-300/85 hover:text-white hover:bg-white/[0.06] border border-transparent"
                      }`}
                    >
                      <Icon
                        size={17}
                        strokeWidth={active ? 2 : 1.75}
                        className="shrink-0"
                      />
                      {!isCollapsed && (
                        <span className="truncate flex-1 text-left">{item.label}</span>
                      )}
                      {!isCollapsed &&
                        ["inventory", "playbooks", "remote", "monitoring"].includes(item.id) &&
                        !active && (
                          <ChevronRight
                            size={13}
                            className="text-slate-500 group-hover:text-slate-300 transition-colors"
                          />
                        )}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* Bottom Profile & Logout Card */}
        <div className="relative z-10 p-3 mt-auto">
          <div className="relative">
            <button
              onClick={() => setProfileMenuOpen((v) => !v)}
              className={`glass-panel w-full rounded-2xl p-2.5 flex items-center gap-2.5 hover:border-sky-400/35 transition-colors ${
                isCollapsed ? "justify-center" : ""
              }`}
              title={isCollapsed ? `${user.username} (${user.role})` : undefined}
            >
              <div className="h-9 w-9 rounded-full bg-gradient-to-br from-sky-500/35 to-violet-600/35 border border-white/20 flex items-center justify-center text-xs font-bold text-white uppercase shrink-0">
                {user.username.slice(0, 2)}
              </div>
              {!isCollapsed && (
                <>
                  <div className="min-w-0 flex-1 text-left">
                    <div className="text-xs font-semibold text-white truncate leading-tight">
                      {user.username}
                    </div>
                    <div className="text-[10px] text-slate-400 capitalize truncate leading-tight mt-0.5">
                      {user.role === "administrator" ? "System Administrator" : user.role}
                    </div>
                  </div>
                  <ChevronDown size={14} className="text-slate-400 shrink-0" />
                </>
              )}
            </button>

            {profileMenuOpen && (
              <div
                className="glass-panel-strong absolute bottom-full left-0 mb-2 w-48 rounded-xl p-1.5 space-y-0.5 z-50 nexus-page-enter"
                onMouseLeave={() => setProfileMenuOpen(false)}
              >
                {user.role === "administrator" && (
                  <button
                    onClick={() => {
                      setProfileMenuOpen(false);
                      onSelectSection("settings");
                    }}
                    className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs text-slate-200 hover:bg-white/10"
                  >
                    <Settings size={13} /> System Settings
                  </button>
                )}
                <button
                  onClick={() => {
                    setProfileMenuOpen(false);
                    onLogout();
                  }}
                  className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-xs text-rose-300 hover:bg-rose-500/15"
                >
                  <LogOut size={13} /> Sign Out
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="nexus-app-canvas flex h-screen overflow-hidden text-slate-100 relative">
      {/* Subtle grid texture */}
      <div className="pointer-events-none fixed inset-0 nexus-grid-bg opacity-25" aria-hidden="true" />

      {/* Mobile Sidebar Drawer */}
      {mobileOpen && (
        <div
          className="lg:hidden fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm"
          onClick={() => setMobileOpen(false)}
        >
          <aside
            className="glass-panel-strong w-64 h-full border-r border-white/10"
            onClick={(e) => e.stopPropagation()}
          >
            {renderSidebarContent(true)}
          </aside>
        </div>
      )}

      {/* Desktop Glass Sidebar */}
      <aside
        className={`hidden lg:flex relative z-20 ${
          collapsed ? "w-[74px]" : "w-64"
        } shrink-0 p-3 pr-0 transition-all duration-200`}
      >
        <div className="glass-panel-strong w-full h-full rounded-3xl overflow-hidden">
          {renderSidebarContent(false)}
        </div>
      </aside>

      {/* Main Column */}
      <div className="relative z-10 flex-1 flex flex-col min-w-0 h-full overflow-hidden">
        {/* Top Glass Navigation Bar */}
        <header className="h-[72px] px-4 lg:px-6 flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-3 flex-1 min-w-0">
            <button
              onClick={() => setMobileOpen(!mobileOpen)}
              className="lg:hidden glass-panel p-2 rounded-xl text-slate-300 hover:text-white"
              aria-label="Toggle navigation menu"
            >
              {mobileOpen ? <X size={18} /> : <Menu size={18} />}
            </button>

            {/* Ctrl+K Search Trigger */}
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="glass-panel w-full max-w-xl h-11 rounded-2xl px-4 flex items-center gap-3 text-left text-slate-400 hover:border-sky-400/35 transition-colors cursor-pointer"
              aria-label="Open global command palette"
            >
              <Search size={16} className="text-slate-400 shrink-0" />
              <span className="text-xs sm:text-sm truncate flex-1">
                Search hosts, playbooks, jobs...
              </span>
              <kbd className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-lg bg-white/[0.08] border border-white/10 text-[10px] font-medium text-slate-300 shrink-0">
                Ctrl + K
              </kbd>
            </button>

            {/* Breadcrumb pill on xl screens */}
            <div className="hidden xl:flex items-center gap-1.5 text-[11px] text-slate-400 shrink-0 pl-2">
              <span>{currentMeta.group}</span>
              <ChevronRight size={12} />
              <span className="text-slate-200 font-medium">{currentMeta.label}</span>
            </div>
          </div>

          {/* Right Controls */}
          <div className="flex items-center gap-2 shrink-0">
            {apiHealthy === false && (
              <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-rose-500/15 border border-rose-400/30 text-[10px] font-medium text-rose-300">
                <span className="h-1.5 w-1.5 rounded-full bg-rose-400" />
                API Offline
              </span>
            )}

            <button
              onClick={() => onSelectSection("jobs")}
              className="glass-panel h-10 w-10 rounded-xl flex items-center justify-center text-slate-300 hover:text-white hover:border-sky-400/35 transition-colors relative"
              title="Jobs & Notifications"
              aria-label="Notifications"
            >
              <Bell size={17} strokeWidth={1.8} />
              <span
                className={`absolute top-2.5 right-2.5 h-1.5 w-1.5 rounded-full ${
                  apiHealthy === false ? "bg-rose-400" : "bg-sky-400"
                }`}
              />
            </button>

            <a
              href="/documentation"
              className="glass-panel hidden sm:flex h-10 w-10 rounded-xl items-center justify-center text-slate-300 hover:text-white hover:border-sky-400/35 transition-colors"
              title="Documentation"
              aria-label="Documentation"
            >
              <HelpCircle size={17} strokeWidth={1.8} />
            </a>

            <button
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              className="glass-panel h-10 w-10 rounded-xl flex items-center justify-center text-slate-300 hover:text-white hover:border-sky-400/35 transition-colors"
              title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              aria-label="Toggle theme"
            >
              {theme === "dark" ? <Sun size={17} strokeWidth={1.8} /> : <Moon size={17} strokeWidth={1.8} />}
            </button>
          </div>
        </header>

        {/* Sub-navigation context strip for grouped sections */}
        {["playbooks", "studio", "recommendations", "jobs", "ai", "inventory", "onboarding", "remote", "rdp", "terminal"].includes(activeSection) && (
          <div className="px-4 lg:px-6 pb-2 flex items-center gap-1.5 overflow-x-auto shrink-0">
            {["inventory", "onboarding"].includes(activeSection) && (
              <>
                <SubTab active={activeSection === "inventory"} label="Hosts" onClick={() => onSelectSection("inventory")} />
                {user.role === "administrator" && (
                  <SubTab active={activeSection === "onboarding"} label="Host Onboarding" onClick={() => onSelectSection("onboarding")} />
                )}
              </>
            )}
            {["playbooks", "studio", "recommendations", "jobs", "ai"].includes(activeSection) && (
              <>
                <SubTab active={activeSection === "playbooks"} label="Playbooks" onClick={() => onSelectSection("playbooks")} />
                <SubTab active={activeSection === "studio"} label="Template Studio" onClick={() => onSelectSection("studio")} />
                <SubTab active={activeSection === "recommendations"} label="Suggested" onClick={() => onSelectSection("recommendations")} />
                <SubTab active={activeSection === "jobs"} label="Jobs & Logs" onClick={() => onSelectSection("jobs")} />
                <SubTab active={activeSection === "ai"} label="AI Assistant" onClick={() => onSelectSection("ai")} />
              </>
            )}
            {["remote", "rdp", "terminal"].includes(activeSection) && user.role === "administrator" && (
              <>
                <SubTab active={activeSection === "remote" || activeSection === "terminal"} label="SSH / SFTP / Tunnels / VNC" onClick={() => onSelectSection("remote")} />
                <SubTab active={activeSection === "rdp"} label="Windows RDP" onClick={() => onSelectSection("rdp")} />
              </>
            )}
          </div>
        )}

        {/* Main Scrollable View */}
        <main className="nexus-module-surface flex-1 overflow-y-auto px-4 lg:px-6 pb-6">
          <div key={activeSection} className="nexus-page-enter max-w-[1600px] mx-auto">
            {children}
          </div>
        </main>
      </div>

      {/* Global Command Palette (Ctrl+K) */}
      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        items={commandItems}
        onSearchHosts={onGlobalSearch}
      />
    </div>
  );
}

function SubTab({
  active,
  label,
  onClick,
}: {
  active: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap transition-all ${
        active
          ? "bg-sky-500/20 border border-sky-400/35 text-sky-200 shadow-[0_0_16px_-8px_rgba(56,189,248,0.6)]"
          : "text-slate-400 border border-transparent hover:text-slate-100 hover:bg-white/[0.05]"
      }`}
    >
      {label}
    </button>
  );
}
