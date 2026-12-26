import React, { useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  Bot,
  Eye,
  EyeOff,
  LoaderCircle,
  Lock,
  Monitor,
  Moon,
  Server,
  ShieldCheck,
  ShieldOff,
  Sun,
  Terminal,
  User as UserIcon,
  Workflow,
} from "lucide-react";
import { login } from "../services/api";
import { useTheme } from "../theme/ThemeProvider";

interface LoginPageProps {
  onLoginSuccess: () => void;
  onBackHome?: () => void;
}

function NexusMark({ size = 40 }: { size?: number }) {
  return (
    <div
      style={{ width: size, height: size }}
      className="rounded-2xl bg-gradient-to-br from-sky-500 via-blue-600 to-violet-600 flex items-center justify-center shadow-lg shrink-0"
    >
      <svg
        width={Math.round(size * 0.56)}
        height={Math.round(size * 0.56)}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M4.5 18.5V6.5C4.5 5.4 5.8 4.9 6.6 5.6L17.4 18.4C18.2 19.1 19.5 18.6 19.5 17.5V5.5"
          stroke="white"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
}

function InfraTopologyArt({ isDark }: { isDark: boolean }) {
  const nodeFill = isDark ? "rgba(13, 22, 44, 0.85)" : "rgba(255, 255, 255, 0.92)";
  const nodeStroke = isDark ? "rgba(125, 211, 252, 0.35)" : "rgba(37, 99, 235, 0.3)";
  const iconColor = isDark ? "#7dd3fc" : "#0284c7";
  const violetColor = isDark ? "#c4b5fd" : "#6d28d9";
  const labelColor = isDark ? "#94a3b8" : "#475569";

  return (
    <div className="relative w-full h-56 sm:h-64 rounded-2xl glass-panel overflow-hidden flex items-center justify-center">
      <div
        className="absolute inset-0 opacity-25"
        style={{
          backgroundImage: "radial-gradient(currentColor 1px, transparent 1px)",
          backgroundSize: "20px 20px",
          color: isDark ? "#64748b" : "#94a3b8",
        }}
        aria-hidden="true"
      />

      <svg
        viewBox="0 0 520 220"
        className="relative z-10 w-full h-full max-w-[520px]"
        aria-label="Interconnected infrastructure nodes diagram"
        role="img"
      >
        <defs>
          <linearGradient id="loginHubGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#0ea5e9" />
            <stop offset="55%" stopColor="#2563eb" />
            <stop offset="100%" stopColor="#7c3aed" />
          </linearGradient>
          <linearGradient id="loginLinkGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#0ea5e9" stopOpacity="0.85" />
            <stop offset="100%" stopColor="#7c3aed" stopOpacity="0.85" />
          </linearGradient>
        </defs>

        {/* Base links */}
        <path d="M108 62 C175 62, 190 110, 260 110" fill="none" stroke="url(#loginLinkGrad)" strokeOpacity="0.28" strokeWidth="2" />
        <path d="M108 158 C175 158, 190 110, 260 110" fill="none" stroke="url(#loginLinkGrad)" strokeOpacity="0.28" strokeWidth="2" />
        <path d="M260 110 C330 110, 345 62, 412 62" fill="none" stroke="url(#loginLinkGrad)" strokeOpacity="0.28" strokeWidth="2" />
        <path d="M260 110 C330 110, 345 158, 412 158" fill="none" stroke="url(#loginLinkGrad)" strokeOpacity="0.28" strokeWidth="2" />

        {/* Subtle flowing data pulses */}
        <path d="M108 62 C175 62, 190 110, 260 110" fill="none" stroke="#38bdf8" strokeWidth="2" className="nexus-flow-line" />
        <path d="M108 158 C175 158, 190 110, 260 110" fill="none" stroke="#8b5cf6" strokeWidth="2" className="nexus-flow-line" />
        <path d="M260 110 C330 110, 345 62, 412 62" fill="none" stroke="#38bdf8" strokeWidth="2" className="nexus-flow-line" />
        <path d="M260 110 C330 110, 345 158, 412 158" fill="none" stroke="#8b5cf6" strokeWidth="2" className="nexus-flow-line" />

        {/* Left Top Node: Linux / SSH */}
        <g transform="translate(56,38)">
          <rect width="52" height="48" rx="14" fill={nodeFill} stroke={nodeStroke} strokeWidth="1.2" />
          <text x="26" y="64" textAnchor="middle" fill={labelColor} fontSize="10" fontWeight="600">Linux • SSH</text>
        </g>

        {/* Left Bottom Node: AI Ops */}
        <g transform="translate(56,134)">
          <rect width="52" height="48" rx="14" fill={nodeFill} stroke={nodeStroke} strokeWidth="1.2" />
          <text x="26" y="64" textAnchor="middle" fill={labelColor} fontSize="10" fontWeight="600">AI Ops</text>
        </g>

        {/* Right Top Node: Windows / RDP */}
        <g transform="translate(412,38)">
          <rect width="52" height="48" rx="14" fill={nodeFill} stroke={nodeStroke} strokeWidth="1.2" />
          <text x="26" y="64" textAnchor="middle" fill={labelColor} fontSize="10" fontWeight="600">Win • RDP</text>
        </g>

        {/* Right Bottom Node: Zabbix */}
        <g transform="translate(412,134)">
          <rect width="52" height="48" rx="14" fill={nodeFill} stroke={nodeStroke} strokeWidth="1.2" />
          <text x="26" y="64" textAnchor="middle" fill={labelColor} fontSize="10" fontWeight="600">Monitoring</text>
        </g>

        {/* Center Hub */}
        <circle cx="260" cy="110" r="44" fill={isDark ? "rgba(56,189,248,0.12)" : "rgba(37,99,235,0.09)"} />
        <rect x="226" y="76" width="68" height="68" rx="20" fill="url(#loginHubGrad)" stroke="rgba(255,255,255,0.28)" strokeWidth="1.5" />
        <text x="260" y="160" textAnchor="middle" fill={labelColor} fontSize="10" fontWeight="700" letterSpacing="1">
          CONTROL PLANE
        </text>

        {/* Crisp node glyphs rendered as simple geometry inside SVG */}
        <g transform="translate(72,52)" stroke={iconColor} strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <polyline points="2 4 7 9 2 14" />
          <line x1="10" y1="15" x2="18" y2="15" />
        </g>
        <g transform="translate(72,148)" stroke={violetColor} strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <rect x="2" y="4" width="16" height="12" rx="3" />
          <circle cx="7" cy="10" r="1" fill={violetColor} />
          <circle cx="13" cy="10" r="1" fill={violetColor} />
        </g>
        <g transform="translate(428,52)" stroke={iconColor} strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <rect x="2" y="3" width="16" height="11" rx="2" />
          <line x1="6" y1="18" x2="14" y2="18" />
          <line x1="10" y1="14" x2="10" y2="18" />
        </g>
        <g transform="translate(428,148)" stroke={violetColor} strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <polyline points="1 11 5 11 8 4 12 16 15 10 19 10" />
        </g>
        <g transform="translate(245,95)" stroke="#ffffff" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="2" width="24" height="8" rx="2" />
          <rect x="3" y="13" width="24" height="8" rx="2" />
          <circle cx="8" cy="6" r="1" fill="#ffffff" />
          <circle cx="8" cy="17" r="1" fill="#ffffff" />
        </g>
      </svg>
    </div>
  );
}

const HIGHLIGHTS = [
  { icon: Workflow, label: "Automation", desc: "Ansible playbooks & schedules" },
  { icon: Bot, label: "AI Operations", desc: "Controlled agent workspace" },
  { icon: Terminal, label: "Remote Access", desc: "SSH, SFTP, VNC & RDP" },
  { icon: Activity, label: "Monitoring", desc: "Zabbix health & alerts" },
];

export function LoginPage({ onLoginSuccess, onBackHome }: LoginPageProps) {
  const { isDark, toggleTheme } = useTheme();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(true);
  const [showResetHelp, setShowResetHelp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const submittingRef = useRef(false);

  const connectionBadge = useMemo(() => {
    const isHttps = window.location.protocol === "https:";
    const host = window.location.hostname;
    const isLocal = host === "localhost" || host === "127.0.0.1" || host === "::1";
    if (isHttps) {
      return { secure: true, label: "Encrypted HTTPS connection" };
    }
    if (isLocal) {
      return { secure: true, label: "Local loopback session (HTTP)" };
    }
    return { secure: false, label: "Unencrypted HTTP — enable TLS in production" };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingRef.current) return;

    const trimmedUser = username.trim();
    if (!trimmedUser || !password) {
      setError("Please enter both your username and password.");
      return;
    }

    setError(null);
    setLoading(true);
    submittingRef.current = true;
    try {
      await login(trimmedUser, password, rememberMe);
      onLoginSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  };

  return (
    <div className="nexus-app-canvas min-h-screen flex flex-col relative overflow-x-clip">
      <div className="pointer-events-none fixed inset-0 nexus-grid-bg opacity-35" aria-hidden="true" />

      {/* Top utility bar */}
      <header className="relative z-10 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
        {onBackHome ? (
          <button
            type="button"
            onClick={onBackHome}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-nx-muted hover:text-nx-text transition-colors cursor-pointer"
          >
            <ArrowLeft size={14} /> Back to Home
          </button>
        ) : (
          <div className="flex items-center gap-2 text-xs font-semibold text-nx-text">
            <Server size={15} className="text-sky-600 dark:text-sky-400" />
            <span>NEXUSOPS</span>
          </div>
        )}

        <button
          type="button"
          onClick={toggleTheme}
          className="glass-panel h-9 w-9 rounded-xl flex items-center justify-center text-nx-secondary hover:text-nx-text hover:border-nx-border-strong transition-colors cursor-pointer"
          title={isDark ? "Switch to light theme" : "Switch to dark theme"}
          aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
        >
          {isDark ? <Sun size={16} /> : <Moon size={16} />}
        </button>
      </header>

      {/* Main Split-Screen Layout */}
      <main className="relative z-10 flex-1 flex items-center justify-center px-4 sm:px-6 lg:px-8 py-6 lg:py-10">
        <div className="w-full max-w-6xl grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-12 items-center nexus-page-enter">
          {/* LEFT PANEL — Brand Experience */}
          <section className="lg:col-span-7 space-y-6 order-2 lg:order-1">
            <div className="flex items-center gap-3.5">
              <NexusMark size={48} />
              <div>
                <div className="text-2xl font-bold tracking-tight text-nx-text leading-none">
                  NEXUS<span className="text-sky-600 dark:text-sky-400">OPS</span>
                </div>
                <div className="text-xs text-nx-muted mt-1 tracking-wide">
                  Automate. Connect. Monitor. Manage.
                </div>
              </div>
            </div>

            <div className="space-y-2.5 max-w-xl">
              <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-nx-text leading-tight">
                Your Infrastructure.{" "}
                <span className="bg-gradient-to-r from-sky-500 via-blue-600 to-violet-600 bg-clip-text text-transparent">
                  One Command Center.
                </span>
              </h1>
              <p className="text-sm text-nx-secondary leading-relaxed">
                One Platform. Complete Infrastructure Control. Run Ansible automation,
                investigate Zabbix alerts, operate AI-assisted diagnostics, and open
                secure SSH, SFTP, VNC, and RDP sessions from a single self-hosted console.
              </p>
            </div>

            <InfraTopologyArt isDark={isDark} />

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {HIGHLIGHTS.map((item) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.label}
                    className="glass-panel rounded-xl p-3 space-y-1.5"
                  >
                    <div className="h-7 w-7 rounded-lg bg-sky-500/15 border border-sky-500/25 flex items-center justify-center text-sky-600 dark:text-sky-300">
                      <Icon size={15} strokeWidth={1.85} />
                    </div>
                    <div className="text-xs font-semibold text-nx-text">{item.label}</div>
                    <div className="text-[10px] text-nx-muted leading-snug">{item.desc}</div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* RIGHT PANEL — Glass Login Card */}
          <section className="lg:col-span-5 order-1 lg:order-2 flex flex-col items-center">
            <div className="glass-panel-strong w-full max-w-md rounded-3xl p-7 sm:p-8 space-y-6">
              <div className="space-y-1.5">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-sky-500/12 border border-sky-500/25 text-[10px] font-semibold uppercase tracking-wider text-sky-700 dark:text-sky-300">
                  <Monitor size={11} /> Control Console
                </div>
                <h2 className="text-2xl font-bold tracking-tight text-nx-text">
                  Welcome back
                </h2>
                <p className="text-xs text-nx-muted">
                  Sign in with your NexusOps account to manage infrastructure.
                </p>
              </div>

              {error && (
                <div
                  role="alert"
                  className="nx-badge-error p-3 rounded-xl border text-xs flex items-start gap-2"
                >
                  <AlertCircle size={15} className="shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <div>
                  <label
                    htmlFor="login-username"
                    className="block text-xs font-medium text-nx-secondary mb-1.5"
                  >
                    Username
                  </label>
                  <div className="relative">
                    <UserIcon
                      size={15}
                      className="absolute left-3.5 top-1/2 -translate-y-1/2 text-nx-subtle-text pointer-events-none"
                    />
                    <input
                      id="login-username"
                      type="text"
                      name="username"
                      autoComplete="username"
                      required
                      disabled={loading}
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="Enter your username"
                      className="glass-input w-full pl-10 pr-3.5 py-2.5 rounded-xl text-sm disabled:opacity-60"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label
                      htmlFor="login-password"
                      className="block text-xs font-medium text-nx-secondary"
                    >
                      Password
                    </label>
                    <button
                      type="button"
                      onClick={() => setShowResetHelp((v) => !v)}
                      className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline cursor-pointer"
                    >
                      Forgot password?
                    </button>
                  </div>
                  <div className="relative">
                    <Lock
                      size={15}
                      className="absolute left-3.5 top-1/2 -translate-y-1/2 text-nx-subtle-text pointer-events-none"
                    />
                    <input
                      id="login-password"
                      type={showPassword ? "text" : "password"}
                      name="password"
                      autoComplete="current-password"
                      required
                      disabled={loading}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••"
                      className="glass-input w-full pl-10 pr-10 py-2.5 rounded-xl text-sm disabled:opacity-60"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-nx-subtle-text hover:text-nx-text transition-colors cursor-pointer"
                    >
                      {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </div>

                {showResetHelp && (
                  <div className="nx-badge-info p-2.5 rounded-xl border text-[11px] leading-relaxed">
                    Self-service password reset is not enabled on this backend. Contact your
                    NexusOps administrator to reset your account credentials.
                  </div>
                )}

                <label className="flex items-center gap-2 text-xs text-nx-secondary cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                    disabled={loading}
                    className="rounded border-nx accent-blue-600"
                  />
                  <span>Remember me on this browser</span>
                </label>

                <button
                  type="submit"
                  disabled={loading}
                  className="glass-pill-active w-full py-2.5 rounded-xl text-white font-semibold text-sm inline-flex items-center justify-center gap-2 transition-all hover:brightness-110 active:brightness-95 disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
                >
                  {loading && <LoaderCircle size={16} className="animate-spin" />}
                  {loading ? "Signing in..." : "Sign In"}
                </button>
              </form>

              <div className="pt-4 border-t border-nx flex items-center justify-between gap-3 text-[11px] text-nx-muted">
                <span className="inline-flex items-center gap-1.5 min-w-0">
                  {connectionBadge.secure ? (
                    <ShieldCheck size={13} className="text-emerald-600 dark:text-emerald-400 shrink-0" />
                  ) : (
                    <ShieldOff size={13} className="text-amber-600 dark:text-amber-400 shrink-0" />
                  )}
                  <span className="truncate">{connectionBadge.label}</span>
                </span>
                <span className="font-mono text-[10px] text-nx-subtle-text shrink-0">
                  v0.1.0
                </span>
              </div>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
