import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowLeftRight,
  Clock,
  FolderOpen,
  Monitor,
  Server,
  Star,
  Terminal,
} from "lucide-react";
import { SshConnectionsTab } from "./SshConnectionsTab";
import { TerminalSessionsTab } from "./TerminalSessionsTab";
import { SftpTab } from "./SftpTab";
import { TunnelsTab } from "./TunnelsTab";
import { WindowsRdpTab } from "./WindowsRdpTab";
import {
  formatRelativeTime,
  remoteApiFetch,
  type LinuxHost,
  type RdpProfile,
  type RemoteAccessSection,
  type SshProfile,
  type TerminalLaunchRequest,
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
  const [loadError, setLoadError] = useState<string | null>(null);

  const [activeTerminalCount, setActiveTerminalCount] = useState(0);
  const [activeTunnelCount, setActiveTunnelCount] = useState(0);
  const [activeRdpCount, setActiveRdpCount] = useState(0);

  const [launchRequest, setLaunchRequest] = useState<TerminalLaunchRequest | null>(null);
  const [sftpTarget, setSftpTarget] = useState<{ hostId: number; profileId?: number | null } | null>(null);

  useEffect(() => {
    setSection(initialSection);
  }, [initialSection]);

  const loadAll = useCallback(async () => {
    try {
      setLoadError(null);
      const [lh, sp, wh, rp] = await Promise.all([
        remoteApiFetch<LinuxHost[]>("/api/terminal/hosts"),
        remoteApiFetch<SshProfile[]>("/api/terminal/profiles"),
        remoteApiFetch<WindowsHost[]>("/api/rdp/hosts"),
        remoteApiFetch<RdpProfile[]>("/api/rdp/profiles"),
      ]);
      setLinuxHosts(lh);
      setSshProfiles(sp);
      setWindowsHosts(wh);
      setRdpProfiles(rp);
    } catch (err: any) {
      setLoadError(err.message);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleOpenTerminal = useCallback(
    (opts: Omit<TerminalLaunchRequest, "requestId">) => {
      setLaunchRequest({ ...opts, requestId: String(Date.now()) });
      setSection("terminals");
    },
    []
  );

  const handleOpenSftp = useCallback(
    (opts: { hostId: number; profileId?: number | null }) => {
      setSftpTarget(opts);
      setSection("sftp");
    },
    []
  );

  const navItems: {
    id: RemoteAccessSection;
    label: string;
    icon: React.ElementType;
    badge?: number;
  }[] = [
    { id: "ssh", label: "SSH Connections", icon: Server, badge: sshProfiles.length || undefined },
    { id: "terminals", label: "Terminal Sessions", icon: Terminal, badge: activeTerminalCount || undefined },
    { id: "sftp", label: "SFTP File Manager", icon: FolderOpen },
    { id: "tunnels", label: "SSH Tunnels", icon: ArrowLeftRight, badge: activeTunnelCount || undefined },
    { id: "rdp", label: "Windows RDP", icon: Monitor, badge: activeRdpCount || undefined },
  ];

  const quickItems: { id: RemoteAccessSection; label: string; icon: React.ElementType }[] = [
    { id: "recent", label: "Recent Connections", icon: Clock },
    { id: "favorites", label: "Favourites", icon: Star },
  ];

  const favSsh = sshProfiles.filter((p) => p.is_favorite);
  const favRdp = rdpProfiles.filter((p) => p.is_favorite);
  const recentSsh = sshProfiles
    .filter((p) => Boolean(p.last_connected_at))
    .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));
  const recentRdp = rdpProfiles
    .filter((p) => Boolean(p.last_connected_at))
    .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <Terminal size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">Remote Access Client</h1>
            <p className="text-xs text-slate-400">
              Unified SSH, Multi-Tab Terminal, Dual-Pane SFTP, SSH Tunnelling, and Windows RDP workspace.
            </p>
          </div>
        </div>
      </div>

      {loadError && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
          {loadError}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Bitvise-Style Contextual Sidebar */}
        <aside className="lg:col-span-3 xl:col-span-2 rounded-xl bg-[#0b1324] border border-slate-800/80 p-2 space-y-3">
          <div className="space-y-0.5">
            <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
              Workspace
            </div>
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = section === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg text-xs transition-colors ${
                    active
                      ? "bg-blue-600/20 text-white border-l-2 border-blue-400"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/40"
                  }`}
                >
                  <span className="inline-flex items-center gap-2 min-w-0">
                    <Icon size={14} className={active ? "text-blue-400 shrink-0" : "shrink-0"} />
                    <span className="truncate">{item.label}</span>
                  </span>
                  {item.badge !== undefined && (
                    <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300">
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="pt-2 border-t border-slate-800/80 space-y-0.5">
            <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
              Quick Access
            </div>
            {quickItems.map((item) => {
              const Icon = item.icon;
              const active = section === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  className={`w-full flex items-center gap-2 px-2.5 py-2 rounded-lg text-xs transition-colors ${
                    active
                      ? "bg-blue-600/20 text-white border-l-2 border-blue-400"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/40"
                  }`}
                >
                  <Icon size={14} className={active ? "text-blue-400 shrink-0" : "shrink-0"} />
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })}
          </div>
        </aside>

        {/* Main Workspace — keep TerminalSessionsTab mounted so active SSH tabs stay alive! */}
        <section className="lg:col-span-9 xl:col-span-10 min-w-0">
          {section === "ssh" && (
            <SshConnectionsTab
              hosts={linuxHosts}
              profiles={sshProfiles}
              onRefresh={loadAll}
              onOpenTerminal={handleOpenTerminal}
              onOpenSftp={handleOpenSftp}
            />
          )}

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
              onActiveCountChange={setActiveTunnelCount}
            />
          )}

          {section === "rdp" && (
            <WindowsRdpTab
              hosts={windowsHosts}
              profiles={rdpProfiles}
              onRefresh={loadAll}
              onActiveCountChange={setActiveRdpCount}
            />
          )}

          {(section === "favorites" || section === "recent") && (
            <div className="space-y-4">
              <div>
                <h2 className="text-base font-bold text-white">
                  {section === "favorites" ? "Favourite Connections" : "Recent Connections"}
                </h2>
                <p className="text-xs text-slate-400">
                  Quick launch across SSH and Windows RDP profiles.
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2">
                  <h3 className="text-xs font-semibold text-white uppercase tracking-wider">SSH</h3>
                  {(section === "favorites" ? favSsh : recentSsh).length === 0 ? (
                    <div className="text-slate-500 py-4">No matching SSH profiles.</div>
                  ) : (
                    (section === "favorites" ? favSsh : recentSsh).map((p) => (
                      <div
                        key={p.id}
                        className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-[#070d19] border border-slate-800"
                      >
                        <div>
                          <div className="font-semibold text-white">{p.name}</div>
                          <div className="text-[11px] text-slate-400">
                            {p.ssh_username}@{p.hostname}:{p.ssh_port} • {formatRelativeTime(p.last_connected_at)}
                          </div>
                        </div>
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
                          className="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-[11px]"
                        >
                          Connect
                        </button>
                      </div>
                    ))
                  )}
                </div>

                <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2">
                  <h3 className="text-xs font-semibold text-white uppercase tracking-wider">Windows RDP</h3>
                  {(section === "favorites" ? favRdp : recentRdp).length === 0 ? (
                    <div className="text-slate-500 py-4">No matching RDP profiles.</div>
                  ) : (
                    (section === "favorites" ? favRdp : recentRdp).map((p) => (
                      <div
                        key={p.id}
                        className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-[#070d19] border border-slate-800"
                      >
                        <div>
                          <div className="font-semibold text-white">{p.name}</div>
                          <div className="text-[11px] text-slate-400">
                            {p.username}@{p.hostname}:{p.rdp_port} • {formatRelativeTime(p.last_connected_at)}
                          </div>
                        </div>
                        <button
                          onClick={() => setSection("rdp")}
                          className="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white text-[11px]"
                        >
                          Open RDP
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
