import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeftRight,
  ChevronDown,
  Clock,
  FolderOpen,
  Monitor,
  MonitorPlay,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Star,
  Terminal,
} from "lucide-react";
import { SshConnectionsTab } from "./SshConnectionsTab";
import { TerminalSessionsTab } from "./TerminalSessionsTab";
import { SftpTab } from "./SftpTab";
import { TunnelsTab } from "./TunnelsTab";
import { WindowsRdpTab } from "./WindowsRdpTab";
import { VncDesktopTab } from "./VncDesktopTab";
import {
  formatRelativeTime,
  remoteApiFetch,
  type LinuxHost,
  type RdpGatewayStatus,
  type RdpProfile,
  type RemoteAccessHealth,
  type RemoteAccessSection,
  type SshProfile,
  type TerminalLaunchRequest,
  type VncCandidateHost,
  type VncProfile,
  type WindowsHost,
} from "./types";

interface RemoteAccessPageProps {
  initialSection?: RemoteAccessSection;
}

export function RemoteAccessPage({ initialSection = "ssh" }: RemoteAccessPageProps) {
  const [section, setSection] = useState<RemoteAccessSection>(initialSection);
  const [linuxHosts, setLinuxHosts] = useState<LinuxHost[]>([]);
  const [sshProfiles, setSshProfiles] = useState<SshProfile[]>([]);
  const [windowsHosts, setWindowsHosts] = useState<WindowsHost[]>([]);
  const [rdpProfiles, setRdpProfiles] = useState<RdpProfile[]>([]);
  const [vncHosts, setVncHosts] = useState<VncCandidateHost[]>([]);
  const [vncProfiles, setVncProfiles] = useState<VncProfile[]>([]);
  const [remoteHealth, setRemoteHealth] = useState<RemoteAccessHealth | null>(null);
  const [rdpStatus, setRdpStatus] = useState<RdpGatewayStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const [activeTerminalCount, setActiveTerminalCount] = useState(0);
  const [activeTunnelCount, setActiveTunnelCount] = useState(0);
  const [activeRdpCount, setActiveRdpCount] = useState(0);
  const [activeVncCount, setActiveVncCount] = useState(0);

  const [launchRequest, setLaunchRequest] = useState<TerminalLaunchRequest | null>(null);
  const [sftpTarget, setSftpTarget] = useState<{ hostId: number; profileId?: number | null; reqId: number } | null>(null);
  const [rdpLaunchProfile, setRdpLaunchProfile] = useState<{ profile: RdpProfile; reqId: number } | null>(null);
  const [vncLaunchProfile, setVncLaunchProfile] = useState<{ profile: VncProfile; reqId: number } | null>(null);

  // Header "New Connection" menu + cross-tab create triggers
  const [newMenuOpen, setNewMenuOpen] = useState(false);
  const [sshCreateSeq, setSshCreateSeq] = useState(0);
  const [tunnelCreateSeq, setTunnelCreateSeq] = useState(0);
  const [rdpCreateSeq, setRdpCreateSeq] = useState(0);
  const [vncCreateSeq, setVncCreateSeq] = useState(0);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setSection(initialSection);
  }, [initialSection]);

  useEffect(() => {
    const onDocClick = (ev: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(ev.target as Node)) {
        setNewMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  const loadAll = useCallback(async () => {
    setRefreshing(true);
    try {
      setLoadError(null);
      const [lhRes, spRes, whRes, rpRes, vhRes, vpRes, rhRes, rsRes] =
        await Promise.allSettled([
          remoteApiFetch<LinuxHost[]>("/api/terminal/hosts"),
          remoteApiFetch<SshProfile[]>("/api/terminal/profiles"),
          remoteApiFetch<WindowsHost[]>("/api/rdp/hosts"),
          remoteApiFetch<RdpProfile[]>("/api/rdp/profiles"),
          remoteApiFetch<VncCandidateHost[]>("/api/vnc/hosts"),
          remoteApiFetch<VncProfile[]>("/api/vnc/profiles"),
          remoteApiFetch<RemoteAccessHealth>("/api/terminal/health"),
          remoteApiFetch<RdpGatewayStatus>("/api/rdp/status"),
        ]);

      const errors: string[] = [];
      const record = <T,>(
        result: PromiseSettledResult<T>,
        label: string,
        setter: (value: T) => void
      ) => {
        if (result.status === "fulfilled") {
          setter(result.value);
        } else {
          const msg =
            result.reason instanceof Error
              ? result.reason.message
              : "Request failed";
          errors.push(`${label}: ${msg}`);
        }
      };

      record(lhRes, "SSH hosts", setLinuxHosts);
      record(spRes, "SSH profiles", setSshProfiles);
      record(rhRes, "SSH health", setRemoteHealth);
      record(whRes, "RDP hosts", setWindowsHosts);
      record(rpRes, "RDP profiles", setRdpProfiles);
      record(rsRes, "RDP status", setRdpStatus);
      record(vhRes, "VNC hosts", setVncHosts);
      record(vpRes, "VNC profiles", setVncProfiles);

      if (errors.length > 0) {
        setLoadError(errors.join(" | "));
      }
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleOpenTerminal = useCallback(
    (opts: Omit<TerminalLaunchRequest, "requestId">) => {
      setLaunchRequest({ ...opts, requestId: `${Date.now()}-${Math.random()}` });
      setSection("terminals");
    },
    []
  );

  const handleOpenSftp = useCallback(
    (opts: { hostId: number; profileId?: number | null }) => {
      setSftpTarget({ ...opts, reqId: Date.now() });
      setSection("sftp");
    },
    []
  );

  const handleOpenRdpProfile = useCallback((profile: RdpProfile) => {
    setRdpLaunchProfile({ profile, reqId: Date.now() });
    setSection("rdp");
  }, []);

  const handleOpenVncProfile = useCallback((profile: VncProfile) => {
    setVncLaunchProfile({ profile, reqId: Date.now() });
    setSection("vnc");
  }, []);

  const tabs: {
    id: RemoteAccessSection;
    label: string;
    icon: React.ElementType;
    badge?: number;
  }[] = [
    { id: "ssh", label: "SSH Connections", icon: Server, badge: sshProfiles.length || undefined },
    { id: "terminals", label: "Terminal", icon: Terminal, badge: activeTerminalCount || undefined },
    { id: "sftp", label: "SFTP Files", icon: FolderOpen },
    { id: "tunnels", label: "SSH Tunnels", icon: ArrowLeftRight, badge: activeTunnelCount || undefined },
    { id: "rdp", label: "Windows RDP", icon: Monitor, badge: activeRdpCount || undefined },
    { id: "vnc", label: "VNC Desktop", icon: MonitorPlay, badge: activeVncCount || undefined },
    { id: "recent", label: "Recent", icon: Clock },
    { id: "favorites", label: "Favourites", icon: Star },
  ];

  const favSsh = sshProfiles.filter((p) => p.is_favorite);
  const favRdp = rdpProfiles.filter((p) => p.is_favorite);
  const favVnc = vncProfiles.filter((p) => p.is_favorite);
  const recentSsh = sshProfiles
    .filter((p) => Boolean(p.last_connected_at))
    .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));
  const recentRdp = rdpProfiles
    .filter((p) => Boolean(p.last_connected_at))
    .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));
  const recentVnc = vncProfiles
    .filter((p) => Boolean(p.last_connected_at))
    .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));

  const liveActiveTotal = activeTerminalCount + activeTunnelCount + activeRdpCount + activeVncCount;

  return (
    <div className="space-y-4">
      {/* Top Header (No nested vertical sidebar) */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-xl font-bold text-nx-text tracking-tight">Remote Access</h1>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {remoteHealth && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-nx-surface border border-nx text-nx-secondary">
                  <ShieldCheck
                    size={13}
                    className={
                      remoteHealth.total_linux_hosts > 0 &&
                      remoteHealth.verified_linux_hosts === remoteHealth.total_linux_hosts
                        ? "text-emerald-400"
                        : "text-amber-400"
                    }
                  />
                  {remoteHealth.verified_linux_hosts}/{remoteHealth.total_linux_hosts} SSH keys pinned
                </span>
              )}
              <span
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border ${
                  rdpStatus?.configured
                    ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
                    : "bg-amber-500/10 border-amber-500/30 text-amber-200"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    rdpStatus?.configured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
                {rdpStatus?.configured ? "RDP/VNC Gateway Configured" : "RDP/VNC Gateway Off"}
              </span>
              {liveActiveTotal > 0 && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-300">
                  {liveActiveTotal} active
                </span>
              )}
            </div>
          </div>
          <p className="text-sm text-nx-muted">
            Secure SSH sessions, SFTP transfers, loopback port forwarding, Windows RDP, and VNC via Guacamole.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="relative" ref={menuRef}>
            <button
              onClick={() => setNewMenuOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold transition-colors"
            >
              <Plus size={14} /> New Connection <ChevronDown size={13} />
            </button>
            {newMenuOpen && (
              <div className="absolute right-0 mt-1.5 w-48 rounded-xl bg-nx-surface border border-nx shadow-xl py-1 z-30 text-xs">
                <button
                  onClick={() => {
                    setNewMenuOpen(false);
                    setSection("ssh");
                    setSshCreateSeq((n) => n + 1);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-nx-secondary hover:bg-nx-chip"
                >
                  <Server size={14} className="text-blue-700 dark:text-blue-400" /> SSH Connection
                </button>
                <button
                  onClick={() => {
                    setNewMenuOpen(false);
                    setSection("tunnels");
                    setTunnelCreateSeq((n) => n + 1);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-nx-secondary hover:bg-nx-chip"
                >
                  <ArrowLeftRight size={14} className="text-emerald-700 dark:text-emerald-400" /> SSH Tunnel
                </button>
                <button
                  onClick={() => {
                    setNewMenuOpen(false);
                    setSection("rdp");
                    setRdpCreateSeq((n) => n + 1);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-nx-secondary hover:bg-nx-chip"
                >
                  <Monitor size={14} className="text-sky-700 dark:text-sky-400" /> Windows RDP Profile
                </button>
                <button
                  onClick={() => {
                    setNewMenuOpen(false);
                    setSection("vnc");
                    setVncCreateSeq((n) => n + 1);
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 text-left text-nx-secondary hover:bg-nx-chip"
                >
                  <MonitorPlay size={14} className="text-indigo-700 dark:text-indigo-400" /> VNC Desktop Profile
                </button>
              </div>
            )}
          </div>
          <button
            onClick={loadAll}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-nx-surface hover:bg-nx-chip text-nx-secondary text-xs font-medium border border-nx transition-colors"
          >
            <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} /> Refresh
          </button>
        </div>
      </div>

      {/* Horizontal Glass Navigation Tabs */}
      <nav
        aria-label="Remote Access sections"
        className="glass-panel rounded-2xl p-1.5 flex items-center gap-1 overflow-x-auto"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const active = section === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setSection(tab.id)}
              className={`relative inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-medium whitespace-nowrap transition-all ${
                active
                  ? "glass-pill-active text-white"
                  : "text-nx-secondary hover:text-nx-text hover:bg-nx-chip border border-transparent"
              }`}
            >
              <Icon size={15} className={active ? "text-nx-text" : "text-nx-muted"} />
              <span>{tab.label}</span>
              {tab.badge !== undefined && (
                <span
                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold leading-none ${
                    active ? "bg-white/20 text-nx-text" : "bg-nx-chip text-nx-secondary"
                  }`}
                >
                  {tab.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {loadError && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-sm">
          {loadError}
        </div>
      )}

      {/* Full-Width Workspace */}
      <div>
        {section === "ssh" && (
          <SshConnectionsTab
            hosts={linuxHosts}
            profiles={sshProfiles}
            createTrigger={sshCreateSeq}
            onRefresh={loadAll}
            onOpenTerminal={handleOpenTerminal}
            onOpenSftp={handleOpenSftp}
          />
        )}

        {/* Keep TerminalSessionsTab mounted so active SSH sessions survive tab switching */}
        <div className={section === "terminals" ? "block" : "hidden"}>
          <TerminalSessionsTab
            hosts={linuxHosts}
            profiles={sshProfiles}
            launchRequest={launchRequest}
            onConsumeLaunch={() => setLaunchRequest(null)}
            onActiveCountChange={setActiveTerminalCount}
          />
        </div>

        {section === "sftp" && (
          <SftpTab
            hosts={linuxHosts}
            profiles={sshProfiles}
            initialTarget={sftpTarget}
            onConsumeTarget={() => setSftpTarget(null)}
          />
        )}

        {section === "tunnels" && (
          <TunnelsTab
            hosts={linuxHosts}
            profiles={sshProfiles}
            createTrigger={tunnelCreateSeq}
            onActiveCountChange={setActiveTunnelCount}
          />
        )}

        {/* Keep WindowsRdpTab & VncDesktopTab mounted so active Guacamole iframes stay live */}
        <div className={section === "rdp" ? "block" : "hidden"}>
          <WindowsRdpTab
            hosts={windowsHosts}
            profiles={rdpProfiles}
            createTrigger={rdpCreateSeq}
            launchProfile={rdpLaunchProfile}
            onConsumeLaunchProfile={() => setRdpLaunchProfile(null)}
            onRefresh={loadAll}
            onActiveCountChange={setActiveRdpCount}
          />
        </div>

        <div className={section === "vnc" ? "block" : "hidden"}>
          <VncDesktopTab
            hosts={vncHosts}
            profiles={vncProfiles}
            sshProfiles={sshProfiles}
            createTrigger={vncCreateSeq}
            launchProfile={vncLaunchProfile}
            onConsumeLaunchProfile={() => setVncLaunchProfile(null)}
            onRefresh={loadAll}
            onActiveCountChange={setActiveVncCount}
          />
        </div>

        {(section === "favorites" || section === "recent") && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
              <div className="px-4 py-3 border-b border-nx flex items-center justify-between">
                <h2 className="text-sm font-semibold text-nx-text flex items-center gap-2">
                  <Server size={15} className="text-blue-700 dark:text-blue-400" />
                  SSH {section === "favorites" ? "Favourites" : "Recent Connections"}
                </h2>
                <span className="text-xs text-nx-subtle-text">
                  {(section === "favorites" ? favSsh : recentSsh).length}
                </span>
              </div>
              <div className="divide-y divide-nx-divider">
                {(section === "favorites" ? favSsh : recentSsh).length === 0 ? (
                  <div className="p-8 text-center text-sm text-nx-subtle-text">
                    No {section === "favorites" ? "favourite" : "recent"} SSH connections yet.
                  </div>
                ) : (
                  (section === "favorites" ? favSsh : recentSsh).map((p) => (
                    <div
                      key={p.id}
                      className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-nx-chip"
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-nx-text truncate">{p.name}</div>
                        <div className="text-xs text-nx-muted font-mono truncate">
                          {p.ssh_username}@{p.hostname || p.ip_address}:{p.ssh_port}
                          <span className="font-sans text-nx-subtle-text ml-2">
                            {formatRelativeTime(p.last_connected_at)}
                          </span>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          disabled={!p.fingerprint_verified}
                          onClick={() => handleOpenSftp({ hostId: p.host_id, profileId: p.id })}
                          className="px-2.5 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-secondary text-xs"
                        >
                          SFTP
                        </button>
                        <button
                          disabled={!p.fingerprint_verified}
                          onClick={() =>
                            handleOpenTerminal({
                              hostId: p.host_id,
                              profileId: p.id,
                              label: p.name,
                              hostname: p.hostname || `host#${p.host_id}`,
                              sshUsername: p.ssh_username,
                              sshPort: p.ssh_port,
                              fontSize: p.font_size,
                            })
                          }
                          className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
                        >
                          Connect
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
              <div className="px-4 py-3 border-b border-nx flex items-center justify-between">
                <h2 className="text-sm font-semibold text-nx-text flex items-center gap-2">
                  <Monitor size={15} className="text-sky-700 dark:text-sky-400" />
                  Windows RDP {section === "favorites" ? "Favourites" : "Recent Connections"}
                </h2>
                <span className="text-xs text-nx-subtle-text">
                  {(section === "favorites" ? favRdp : recentRdp).length}
                </span>
              </div>
              <div className="divide-y divide-nx-divider">
                {(section === "favorites" ? favRdp : recentRdp).length === 0 ? (
                  <div className="p-8 text-center text-sm text-nx-subtle-text">
                    No {section === "favorites" ? "favourite" : "recent"} Windows RDP connections yet.
                  </div>
                ) : (
                  (section === "favorites" ? favRdp : recentRdp).map((p) => (
                    <div
                      key={p.id}
                      className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-nx-chip"
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-nx-text truncate">{p.name}</div>
                        <div className="text-xs text-nx-muted font-mono truncate">
                          {p.username}@{p.hostname || p.ip_address}:{p.rdp_port}
                          <span className="font-sans text-nx-subtle-text ml-2">
                            {formatRelativeTime(p.last_connected_at)}
                          </span>
                        </div>
                      </div>
                      <button
                        onClick={() => handleOpenRdpProfile(p)}
                        className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium shrink-0"
                      >
                        Connect RDP
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
              <div className="px-4 py-3 border-b border-nx flex items-center justify-between">
                <h2 className="text-sm font-semibold text-nx-text flex items-center gap-2">
                  <MonitorPlay size={15} className="text-indigo-700 dark:text-indigo-400" />
                  VNC {section === "favorites" ? "Favourites" : "Recent Connections"}
                </h2>
                <span className="text-xs text-nx-subtle-text">
                  {(section === "favorites" ? favVnc : recentVnc).length}
                </span>
              </div>
              <div className="divide-y divide-nx-divider">
                {(section === "favorites" ? favVnc : recentVnc).length === 0 ? (
                  <div className="p-8 text-center text-sm text-nx-subtle-text">
                    No {section === "favorites" ? "favourite" : "recent"} VNC connections yet.
                  </div>
                ) : (
                  (section === "favorites" ? favVnc : recentVnc).map((p) => (
                    <div
                      key={p.id}
                      className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-nx-chip"
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-nx-text truncate">{p.name}</div>
                        <div className="text-xs text-nx-muted font-mono truncate">
                          {p.ip_address}:{p.effective_port}
                          <span className="font-sans text-nx-subtle-text ml-2">
                            {formatRelativeTime(p.last_connected_at)}
                          </span>
                        </div>
                      </div>
                      <button
                        onClick={() => handleOpenVncProfile(p)}
                        className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium shrink-0"
                      >
                        Connect VNC
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
