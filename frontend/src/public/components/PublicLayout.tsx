import React, { useState } from "react";
import { Home, Menu, Moon, ShieldCheck, Sun, X } from "lucide-react";
import { GitHubIcon } from "./GitHubIcon";
import { GITHUB_REPO_URL, PUBLIC_NAV_ITEMS } from "../siteData";
import { useTheme } from "../../theme/ThemeProvider";

interface PublicLayoutProps {
  currentPath: string;
  isAuthenticated: boolean;
  onNavigate: (path: string) => void;
  children: React.ReactNode;
}

export function NexusBrand({ onClick }: { onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-center gap-2.5 text-left group shrink-0"
      aria-label="NexusOps Home"
    >
      <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-blue-500 via-blue-600 to-purple-600 flex items-center justify-center text-white shadow-lg shadow-blue-500/25 ring-1 ring-blue-400/30">
        <ShieldCheck size={19} strokeWidth={2.2} />
      </div>
      <span className="text-lg font-bold tracking-tight">
        <span className="text-nx-text">Nexus</span>
        <span className="text-sky-700 dark:text-sky-400">Ops</span>
      </span>
    </button>
  );
}

export function PublicLayout({
  currentPath,
  isAuthenticated,
  onNavigate,
  children,
}: PublicLayoutProps) {
  const { isDark, toggleTheme } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLink = (path: string) => {
    setMobileOpen(false);
    onNavigate(path);
  };

  return (
    <div className="min-h-screen flex flex-col bg-nx-bg text-nx-text relative overflow-x-clip">
      {/* Subtle global ambient glow */}
      <div className="pointer-events-none fixed inset-0 nexus-hero-glow opacity-80" aria-hidden="true" />
      <div className="pointer-events-none fixed inset-0 nexus-grid-bg opacity-35" aria-hidden="true" />

      {/* Sticky Navigation Bar */}
      <header className="sticky top-0 z-40 border-b border-blue-500/15 bg-nx-strong backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
          <NexusBrand onClick={() => handleLink("/")} />

          {/* Desktop Navigation */}
          <nav className="hidden lg:flex items-center gap-1" aria-label="Main navigation">
            {PUBLIC_NAV_ITEMS.map((item) => {
              const isActive = currentPath === item.path;
              return (
                <button
                  key={item.path}
                  type="button"
                  onClick={() => handleLink(item.path)}
                  className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-sm font-medium transition-colors ${
                    isActive
                      ? "text-sky-400 bg-blue-500/10"
                      : "text-nx-secondary hover:text-nx-text hover:bg-nx-chip"
                  }`}
                >
                  {item.path === "/" && <Home size={14} className={isActive ? "text-sky-400" : "text-nx-muted"} />}
                  {item.label}
                </button>
              );
            })}
          </nav>

          {/* Right Actions */}
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle theme"
              title={isDark ? "Switch to light theme" : "Switch to dark theme"}
              className="p-2 rounded-lg text-nx-secondary hover:text-nx-text hover:bg-nx-chip transition-colors"
            >
              {isDark ? <Sun size={18} /> : <Moon size={18} />}
            </button>
            <a
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noreferrer"
              aria-label="NexusOps on GitHub"
              title="View on GitHub"
              className="hidden sm:inline-flex p-2 rounded-lg text-nx-secondary hover:text-nx-text hover:bg-nx-chip transition-colors"
            >
              <GitHubIcon size={19} />
            </a>
            <span className="hidden sm:block h-5 w-px bg-nx-border" aria-hidden="true" />
            <button
              type="button"
              onClick={() => handleLink(isAuthenticated ? "/app" : "/login")}
              className="hidden sm:inline-flex items-center justify-center px-4 py-2 rounded-lg text-sm font-semibold text-white bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 border border-blue-400/30 shadow-md shadow-blue-600/20 transition-all"
            >
              {isAuthenticated ? "Open Dashboard" : "Login"}
            </button>

            <button
              type="button"
              onClick={() => setMobileOpen((v) => !v)}
              aria-label="Toggle navigation menu"
              className="lg:hidden p-2 rounded-lg text-nx-secondary hover:text-nx-text hover:bg-nx-chip"
            >
              {mobileOpen ? <X size={20} /> : <Menu size={20} />}
            </button>
          </div>
        </div>

        {/* Mobile Navigation Drawer */}
        {mobileOpen && (
          <div className="lg:hidden border-t border-nx bg-nx-strong px-4 py-4 space-y-1">
            {PUBLIC_NAV_ITEMS.map((item) => {
              const isActive = currentPath === item.path;
              return (
                <button
                  key={item.path}
                  type="button"
                  onClick={() => handleLink(item.path)}
                  className={`w-full text-left px-3 py-2.5 rounded-lg text-sm font-medium ${
                    isActive
                      ? "bg-blue-500/15 text-sky-400"
                      : "text-nx-secondary hover:bg-nx-chip hover:text-nx-text"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
            <div className="pt-3 mt-2 border-t border-nx flex items-center gap-2">
              <a
                href={GITHUB_REPO_URL}
                target="_blank"
                rel="noreferrer"
                className="flex-1 inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg border border-nx text-nx-secondary text-sm font-medium"
              >
                <GitHubIcon size={16} /> GitHub
              </a>
              <button
                type="button"
                onClick={() => handleLink(isAuthenticated ? "/app" : "/login")}
                className="flex-1 px-3 py-2.5 rounded-lg bg-blue-600 text-white text-sm font-semibold"
              >
                {isAuthenticated ? "Dashboard" : "Login"}
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Main Content */}
      <main className="relative z-10 flex-1">{children}</main>

      {/* Footer */}
      <footer className="relative z-10 border-t border-blue-500/15 bg-nx-subtle">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-8">
            <div className="space-y-3">
              <NexusBrand onClick={() => handleLink("/")} />
              <p className="text-xs text-nx-muted leading-relaxed max-w-xs">
                Self-hosted IT infrastructure automation platform uniting Ansible, secure remote
                access, software deployment, monitoring, and audit logging.
              </p>
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-nx-secondary mb-3">
                Product
              </h3>
              <ul className="space-y-2 text-xs text-nx-muted">
                <li>
                  <button type="button" onClick={() => handleLink("/features")} className="hover:text-sky-400 transition-colors">
                    Features
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => handleLink("/solutions")} className="hover:text-sky-400 transition-colors">
                    Solutions
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => handleLink("/architecture")} className="hover:text-sky-400 transition-colors">
                    Architecture
                  </button>
                </li>
                <li>
                  <button type="button" onClick={() => handleLink(isAuthenticated ? "/app" : "/login")} className="hover:text-sky-400 transition-colors">
                    {isAuthenticated ? "Open Console" : "Sign In"}
                  </button>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-nx-secondary mb-3">
                Resources
              </h3>
              <ul className="space-y-2 text-xs text-nx-muted">
                <li>
                  <button type="button" onClick={() => handleLink("/documentation")} className="hover:text-sky-400 transition-colors">
                    Documentation
                  </button>
                </li>
                <li>
                  <a href={GITHUB_REPO_URL} target="_blank" rel="noreferrer" className="hover:text-sky-400 transition-colors">
                    GitHub Repository
                  </a>
                </li>
                <li>
                  <button type="button" onClick={() => handleLink("/about")} className="hover:text-sky-400 transition-colors">
                    About
                  </button>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-nx-secondary mb-3">
                Platform Stack
              </h3>
              <ul className="space-y-1.5 text-xs text-nx-muted">
                <li>React • TypeScript • Vite • Tailwind CSS</li>
                <li>FastAPI • SQLAlchemy 2 • SQLite</li>
                <li>Ansible Core • AsyncSSH • Guacamole</li>
                <li>Private LAN &amp; Offline-First Ready</li>
              </ul>
            </div>
          </div>

          <div className="mt-10 pt-6 border-t border-nx flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-nx-subtle-text">
            <p>© {new Date().getFullYear()} NexusOps. Open-source self-hosted infrastructure platform.</p>
            <a
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 text-nx-muted hover:text-sky-400 transition-colors"
            >
              <GitHubIcon size={14} /> Santhosh078-K/nexusops
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
