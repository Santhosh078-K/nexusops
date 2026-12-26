import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Cable,
  CheckCircle2,
  Clipboard,
  Copy,
  Eye,
  History,
  LoaderCircle,
  Lock,
  Maximize2,
  Minimize2,
  MonitorPlay,
  Pencil,
  Plus,
  Power,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { getToken } from "../services/api";
import {
  formatDuration,
  formatRelativeTime,
  remoteApiFetch,
  type SshProfile,
  type VncCandidateHost,
  type VncGatewayHealth,
  type VncProfile,
  type VncSessionRecord,
} from "./types";

interface ActiveVncTab {
  sessionUuid: string;
  profile: VncProfile;
  title: string;
  target: string;
  sshTunneled: boolean;
  tunnelEndpoint: string | null;
  clientUrl: string;
  expiresAt: string;
}

interface VncDesktopTabProps {
  hosts: VncCandidateHost[];
  profiles: VncProfile[];
  sshProfiles?: SshProfile[];
  createTrigger?: number;
  launchProfile?: { profile: VncProfile; reqId: number } | null;
  onConsumeLaunchProfile?: () => void;
  onRefresh: () => Promise<void>;
  onActiveCountChange: (count: number) => void;
}

const SERVER_LABELS: Record<VncProfile["server_type"], string> = {
  tigervnc: "TigerVNC",
  tightvnc: "TightVNC",
  realvnc: "RealVNC",
  ultravnc: "UltraVNC",
  other: "Other",
};

export function VncDesktopTab({
  hosts,
  profiles,
  sshProfiles = [],
  createTrigger = 0,
  launchProfile,
  onConsumeLaunchProfile,
  onRefresh,
  onActiveCountChange,
}: VncDesktopTabProps) {
  const [gatewayHealth, setGatewayHealth] = useState<VncGatewayHealth | null>(null);
  const [checkingGateway, setCheckingGateway] = useState(false);
  const [sessions, setSessions] = useState<VncSessionRecord[]>([]);
  const [showHistory, setShowHistory] = useState(false);

  const [activeTabs, setActiveTabs] = useState<ActiveVncTab[]>([]);
  const [activeTabUuid, setActiveTabUuid] = useState<string | null>(null);
  const [showProfilesWhileActive, setShowProfilesWhileActive] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);

  const [viewMode, setViewMode] = useState<"all" | "favorites" | "recent">("all");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<{ type: "ok" | "err" | "warn"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const consumedLaunchRef = useRef<number | null>(null);

  // Add / Edit Modal
  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState<VncProfile | null>(null);
  const [name, setName] = useState("");
  const [hostSource, setHostSource] = useState<"inventory" | "manual">("inventory");
  const [hostId, setHostId] = useState<number>(hosts[0]?.id ?? 0);
  const [manualHost, setManualHost] = useState("");
  const [vncPort, setVncPort] = useState(5900);
  const [displayNumber, setDisplayNumber] = useState<string>("");
  const [serverType, setServerType] = useState<VncProfile["server_type"]>("tigervnc");
  const [authMode, setAuthMode] = useState<VncProfile["auth_mode"]>("vnc_password");
  const [encryptionMode, setEncryptionMode] = useState<VncProfile["encryption_mode"]>("standard");
  const [sshProfileId, setSshProfileId] = useState<number | "">("");
  const [remoteVncHost, setRemoteVncHost] = useState("127.0.0.1");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [colorDepth, setColorDepth] = useState(24);
  const [compressLevel, setCompressLevel] = useState(5);
  const [cursorMode, setCursorMode] = useState<"local" | "remote">("local");
  const [timeoutSeconds, setTimeoutSeconds] = useState(15);
  const [clipboardEnabled, setClipboardEnabled] = useState(true);
  const [readOnly, setReadOnly] = useState(false);
  const [isFavorite, setIsFavorite] = useState(false);
  const [notes, setNotes] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<VncProfile | null>(null);

  const runGatewayCheck = useCallback(async (showToast = false) => {
    setCheckingGateway(true);
    try {
      const health = await remoteApiFetch<VncGatewayHealth>("/api/vnc/gateway/health");
      setGatewayHealth(health);
      if (showToast) {
        if (health.reachable && health.api_tokens_status === "ready" && health.secret_key_valid && health.public_url_browser_safe) {
          setNotice({
            type: "ok",
            text: "Guacamole gateway is reachable and /api/tokens responded (actual VNC login is verified only when a desktop session connects).",
          });
        } else {
          setNotice({ type: "warn", text: health.error || "Guacamole gateway is not ready." });
        }
      }
    } catch (err: any) {
      if (showToast) setNotice({ type: "err", text: err.message });
    } finally {
      setCheckingGateway(false);
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      const res = await remoteApiFetch<{ items: VncSessionRecord[] }>("/api/vnc/sessions?page=1&page_size=25");
      setSessions(res.items || []);
    } catch {
      // ignore transient error
    }
  }, []);

  useEffect(() => {
    runGatewayCheck(false);
    loadSessions();
  }, [runGatewayCheck, loadSessions]);

  useEffect(() => {
    onActiveCountChange(activeTabs.length);
  }, [activeTabs.length, onActiveCountChange]);

  const activeTabsRef = useRef<ActiveVncTab[]>([]);
  useEffect(() => {
    activeTabsRef.current = activeTabs;
  }, [activeTabs]);

  useEffect(() => {
    const closeOpenSessions = () => {
      const token = getToken();
      if (!token) return;
      for (const tab of activeTabsRef.current) {
        fetch(`/api/vnc/sessions/${tab.sessionUuid}/close`, {
          method: "POST",
          keepalive: true,
          headers: { Authorization: `Bearer ${token}` },
        }).catch(() => {});
      }
    };
    window.addEventListener("pagehide", closeOpenSessions);
    return () => {
      window.removeEventListener("pagehide", closeOpenSessions);
      closeOpenSessions();
    };
  }, []);

  const openCreate = () => {
    setEditing(null);
    setName("");
    setHostSource(hosts.length > 0 ? "inventory" : "manual");
    setHostId(hosts[0]?.id ?? 0);
    setManualHost("");
    setVncPort(5900);
    setDisplayNumber("");
    setServerType("tigervnc");
    setAuthMode("vnc_password");
    setEncryptionMode("standard");
    setSshProfileId("");
    setRemoteVncHost("127.0.0.1");
    setUsername("");
    setPassword("");
    setColorDepth(24);
    setCompressLevel(5);
    setCursorMode("local");
    setTimeoutSeconds(15);
    setClipboardEnabled(true);
    setReadOnly(false);
    setIsFavorite(false);
    setNotes("");
    setShowModal(true);
  };

  useEffect(() => {
    if (createTrigger > 0) {
      openCreate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createTrigger]);

  const openEdit = (p: VncProfile) => {
    setEditing(p);
    setName(p.name);
    setHostSource(p.host_source);
    setHostId(p.host_id ?? hosts[0]?.id ?? 0);
    setManualHost(p.host_source === "manual" ? p.target_host : "");
    setVncPort(p.vnc_port);
    setDisplayNumber(p.display_number !== null ? String(p.display_number) : "");
    setServerType(p.server_type);
    setAuthMode(p.auth_mode);
    setEncryptionMode(p.encryption_mode);
    setSshProfileId(p.ssh_profile_id ?? "");
    setRemoteVncHost(p.remote_vnc_host || "127.0.0.1");
    setUsername(p.username || "");
    setPassword("");
    setColorDepth(p.color_depth);
    setCompressLevel(p.compress_level);
    setCursorMode(p.cursor_mode);
    setTimeoutSeconds(p.timeout_seconds);
    setClipboardEnabled(p.clipboard_enabled);
    setReadOnly(p.read_only);
    setIsFavorite(p.is_favorite);
    setNotes(p.notes || "");
    setShowModal(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    const parsedDisplay = displayNumber.trim() === "" ? null : Number(displayNumber.trim());
    const computedPort = parsedDisplay !== null && !Number.isNaN(parsedDisplay) ? 5900 + parsedDisplay : vncPort;

    const payload: Record<string, any> = {
      name: name.trim(),
      host_source: hostSource,
      host_id: hostSource === "inventory" ? hostId : null,
      target_host: hostSource === "manual" ? manualHost.trim() : null,
      vnc_port: computedPort,
      display_number: parsedDisplay,
      clear_display_number: parsedDisplay === null,
      server_type: serverType,
      auth_mode: authMode,
      encryption_mode: encryptionMode,
      ssh_profile_id: encryptionMode === "ssh_tunnel" && sshProfileId !== "" ? Number(sshProfileId) : null,
      clear_ssh_profile: encryptionMode !== "ssh_tunnel" || sshProfileId === "",
      remote_vnc_host: remoteVncHost.trim() || "127.0.0.1",
      username: authMode === "username_password" ? username.trim() || null : null,
      color_depth: colorDepth,
      compress_level: compressLevel,
      cursor_mode: cursorMode,
      timeout_seconds: timeoutSeconds,
      clipboard_enabled: clipboardEnabled,
      read_only: readOnly,
      is_favorite: isFavorite,
      notes: notes.trim() || null,
    };
    if (authMode !== "none" && password) payload.password = password;

    try {
      if (editing) {
        await remoteApiFetch(`/api/vnc/profiles/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Updated VNC connection "${name.trim()}".` });
      } else {
        await remoteApiFetch("/api/vnc/profiles", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Created VNC connection "${name.trim()}".` });
      }
      setShowModal(false);
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleTest = async (p: VncProfile) => {
    setBusyId(`test-${p.id}`);
    setNotice(null);
    try {
      const res = await remoteApiFetch<{
        tcp_reachable: boolean;
        rfb_detected: boolean;
        rfb_version: string | null;
        vnc_auth_verified: boolean;
        check_level: "tcp_only" | "rfb_banner";
        message: string;
      }>(`/api/vnc/profiles/${p.id}/test`, { method: "POST" });
      setNotice({
        type: res.rfb_detected ? "ok" : "warn",
        text: `${p.name} — ${res.check_level === "rfb_banner" ? "RFB Banner Detected" : "TCP Only"}: ${res.message}`,
      });
    } catch (err: any) {
      setNotice({ type: "err", text: `${p.name} — Probe Failed: ${err.message}` });
    } finally {
      setBusyId(null);
    }
  };

  const handleConnect = useCallback(
    async (p: VncProfile) => {
      // Reuse already-open tab to avoid duplicate sessions.
      const existingTab = activeTabsRef.current.find((t) => t.profile.id === p.id);
      if (existingTab) {
        setActiveTabUuid(existingTab.sessionUuid);
        setShowProfilesWhileActive(false);
        return;
      }
      setBusyId(`conn-${p.id}`);
      setNotice(null);
      try {
        const res = await remoteApiFetch<{
          session_uuid: string;
          profile_name: string;
          target_host: string;
          target_port: number;
          ssh_tunneled?: boolean;
          tunnel_endpoint?: string | null;
          client_url: string;
          expires_at: string;
        }>(`/api/vnc/profiles/${p.id}/connect`, { method: "POST" });

        const tab: ActiveVncTab = {
          sessionUuid: res.session_uuid,
          profile: p,
          title: res.profile_name,
          target: `${res.target_host}:${res.target_port}`,
          sshTunneled: Boolean(res.ssh_tunneled),
          tunnelEndpoint: res.tunnel_endpoint || null,
          clientUrl: res.client_url,
          expiresAt: res.expires_at,
        };
        setActiveTabs((prev) => [...prev, tab]);
        setActiveTabUuid(tab.sessionUuid);
        setShowProfilesWhileActive(false);
        await onRefresh();
        await loadSessions();
      } catch (err: any) {
        setNotice({ type: "err", text: err.message });
        await loadSessions();
      } finally {
        setBusyId(null);
      }
    },
    [onRefresh, loadSessions]
  );

  useEffect(() => {
    if (!launchProfile || consumedLaunchRef.current === launchProfile.reqId) return;
    consumedLaunchRef.current = launchProfile.reqId;
    handleConnect(launchProfile.profile);
    onConsumeLaunchProfile?.();
  }, [launchProfile, handleConnect, onConsumeLaunchProfile]);

  const handleCloseTab = async (tab: ActiveVncTab) => {
    try {
      const res = await remoteApiFetch<{ token_revoked?: boolean; tunnel_closed?: boolean }>(
        `/api/vnc/sessions/${tab.sessionUuid}/close`,
        { method: "POST" }
      );
      if (tab.sshTunneled && res?.tunnel_closed) {
        setNotice({ type: "ok", text: `Disconnected "${tab.title}" and closed SSH tunnel cleanly.` });
      }
    } catch {
      // session may already be closed
    }
    setActiveTabs((prev) => {
      const next = prev.filter((t) => t.sessionUuid !== tab.sessionUuid);
      if (activeTabUuid === tab.sessionUuid) {
        setActiveTabUuid(next.length > 0 ? next[next.length - 1].sessionUuid : null);
      }
      return next;
    });
    await loadSessions();
  };

  const handleReconnect = async (tab: ActiveVncTab) => {
    await handleCloseTab(tab);
    await handleConnect(tab.profile);
  };

  const filtered = useMemo(() => {
    let list = profiles;
    if (viewMode === "favorites") list = list.filter((p) => p.is_favorite);
    if (viewMode === "recent") {
      list = list
        .filter((p) => Boolean(p.last_connected_at))
        .sort((a, b) => (b.last_connected_at || "").localeCompare(a.last_connected_at || ""));
    }
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          p.hostname.toLowerCase().includes(q) ||
          p.ip_address.toLowerCase().includes(q) ||
          p.server_type.toLowerCase().includes(q) ||
          (p.operating_system || "").toLowerCase().includes(q)
      );
    }
    return list;
  }, [profiles, viewMode, search]);

  const activeTab = activeTabs.find((t) => t.sessionUuid === activeTabUuid) || null;
  const showingViewer = activeTabs.length > 0 && !showProfilesWhileActive;

  return (
    <div className="space-y-4">
      {/* Honest 3-Tier Gateway Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl bg-nx-surface border border-nx text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5 font-medium text-nx-secondary">
            <span className={`h-2 w-2 rounded-full ${gatewayHealth?.configured ? "bg-emerald-400" : "bg-amber-400"}`} />
            1. Gateway Config: {gatewayHealth?.configured ? "Set" : "Missing"}
          </span>
          <span className="text-slate-600">|</span>
          <span className="inline-flex items-center gap-1.5 font-medium text-nx-secondary">
            <span
              className={`h-2 w-2 rounded-full ${
                gatewayHealth?.reachable && gatewayHealth.api_tokens_status === "ready"
                  ? "bg-emerald-400"
                  : gatewayHealth?.configured
                  ? "bg-rose-400"
                  : "bg-slate-600"
              }`}
            />
            2. Gateway Available:{" "}
            {gatewayHealth?.reachable && gatewayHealth.api_tokens_status === "ready"
              ? "Ready"
              : gatewayHealth?.api_tokens_status || "Unknown"}
          </span>
          <span className="text-slate-600">|</span>
          <span className="inline-flex items-center gap-1.5 font-medium text-nx-secondary">
            <span className={`h-2 w-2 rounded-full ${activeTabs.length > 0 ? "bg-emerald-400" : "bg-slate-600"}`} />
            3. VNC Sessions: {activeTabs.length > 0 ? `${activeTabs.length} active` : "None active"}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => runGatewayCheck(true)}
            disabled={checkingGateway}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary border border-nx"
          >
            {checkingGateway ? <LoaderCircle size={13} className="animate-spin" /> : <Activity size={13} />}
            Test Gateway
          </button>
          <button
            onClick={() => setShowHistory((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary border border-nx"
          >
            <History size={13} /> History
          </button>
          <button
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
          >
            <Plus size={13} /> Add VNC Connection
          </button>
        </div>
      </div>

      {gatewayHealth && !gatewayHealth.configured && (
        <div className="px-4 py-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs flex items-start gap-2.5">
          <AlertTriangle size={15} className="shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">Apache Guacamole is not configured.</span>{" "}
            VNC sessions run through the same Guacamole gateway and <code className="font-mono">guacd</code> container as RDP.
            Configure <code className="font-mono">GUACAMOLE_URL</code>, <code className="font-mono">GUACAMOLE_PUBLIC_URL</code>,
            and <code className="font-mono">GUACAMOLE_JSON_SECRET_KEY</code>; see{" "}
            <code className="font-mono">docs/OFFLINE_RDP_GUACAMOLE.md</code>.
          </div>
        </div>
      )}

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 px-4 py-2.5 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : notice.type === "warn"
              ? "bg-amber-500/10 border-amber-500/30 text-amber-200"
              : "bg-rose-500/10 border-rose-500/30 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.type === "ok" ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            {notice.text}
          </span>
          <button onClick={() => setNotice(null)}><X size={14} /></button>
        </div>
      )}

      {/* Active VNC Session Tabs Strip */}
      {activeTabs.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl bg-nx-surface border border-nx">
          <div className="flex items-center gap-1 overflow-x-auto">
            {activeTabs.map((t) => (
              <div
                key={t.sessionUuid}
                onClick={() => {
                  setActiveTabUuid(t.sessionUuid);
                  setShowProfilesWhileActive(false);
                }}
                className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs cursor-pointer shrink-0 ${
                  !showProfilesWhileActive && t.sessionUuid === activeTabUuid
                    ? "bg-blue-600/20 text-nx-text border border-blue-500/40"
                    : "text-nx-muted hover:text-nx-secondary hover:bg-nx-chip border border-transparent"
                }`}
              >
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                <span>{t.title}</span>
                {t.profile.read_only && (
                  <span title="Read-only"><Eye size={12} className="text-amber-700 dark:text-amber-300" /></span>
                )}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    handleCloseTab(t);
                  }}
                  className="text-nx-subtle-text hover:text-rose-400"
                >
                  <X size={12} />
                </button>
              </div>
            ))}
          </div>
          <div className="flex items-center gap-2 text-xs">
            <button
              onClick={() => setShowProfilesWhileActive((v) => !v)}
              className="px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
            >
              {showProfilesWhileActive ? "Back to Desktop" : "Manage Profiles"}
            </button>
            {activeTab && !showProfilesWhileActive && (
              <>
                <span className="hidden md:inline text-nx-muted font-mono">
                  {activeTab.target} • {SERVER_LABELS[activeTab.profile.server_type]}
                </span>
                {activeTab.sshTunneled && (
                  <span
                    className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300"
                    title={activeTab.tunnelEndpoint ? `SSH tunnel endpoint: ${activeTab.tunnelEndpoint}` : "SSH tunnel active"}
                  >
                    <Lock size={11} /> SSH Tunnel
                  </span>
                )}
                <span
                  className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded bg-nx-chip text-nx-secondary"
                  title="Clipboard sync setting for this session"
                >
                  <Clipboard size={12} />
                  {activeTab.profile.clipboard_enabled ? "Clipboard On" : "Clipboard Off"}
                </span>
                <button
                  onClick={() => handleReconnect(activeTab)}
                  title="Reconnect"
                  className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-blue-700 dark:text-blue-300"
                >
                  <RotateCcw size={13} />
                </button>
                <button
                  onClick={() => handleCloseTab(activeTab)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-rose-600/80 hover:bg-rose-600 text-white"
                >
                  <Power size={12} /> Disconnect
                </button>
                <button
                  onClick={() => setFullscreen((v) => !v)}
                  className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                  title={fullscreen ? "Exit fullscreen" : "Fullscreen"}
                >
                  {fullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                </button>
              </>
            )}
          </div>
        </div>
      )}

      {/* Full-Width VNC Desktop Viewer */}
      <div
        className={
          showingViewer
            ? fullscreen
              ? "fixed inset-0 z-50 bg-black flex flex-col"
              : "rounded-xl overflow-hidden border border-slate-800 bg-black h-[calc(100vh-290px)] min-h-[520px] flex flex-col"
            : "hidden"
        }
      >
        {fullscreen && activeTab && (
          <div className="flex items-center justify-between px-4 py-2 bg-nx-surface border-b border-nx text-xs">
            <span className="text-nx-text font-semibold">
              {activeTab.title} ({activeTab.target})
              {activeTab.profile.read_only ? " • Read-Only" : ""}
            </span>
            <div className="flex items-center gap-2">
              <button
                onClick={() => handleReconnect(activeTab)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-nx-chip text-blue-700 dark:text-blue-300"
              >
                <RotateCcw size={12} /> Reconnect
              </button>
              <button
                onClick={() => handleCloseTab(activeTab)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-rose-600 text-white"
              >
                <Power size={12} /> Disconnect
              </button>
              <button
                onClick={() => setFullscreen(false)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-nx-chip text-nx-secondary"
              >
                <Minimize2 size={13} /> Exit Fullscreen
              </button>
            </div>
          </div>
        )}
        <div className="flex-1 min-h-0">
          {activeTabs.map((t) => (
            <iframe
              key={t.sessionUuid}
              src={t.clientUrl}
              title={`VNC ${t.title}`}
              allow="clipboard-read; clipboard-write; fullscreen"
              className={`w-full h-full border-0 bg-black ${
                t.sessionUuid === activeTabUuid ? "block" : "hidden"
              }`}
            />
          ))}
        </div>
      </div>

      {/* VNC Profiles Table */}
      {!showingViewer && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="relative flex-1 max-w-sm">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-nx-subtle-text" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search VNC profiles, hosts, servers..."
                className="w-full pl-9 pr-3 py-2 text-xs rounded-lg bg-nx-surface border border-nx text-nx-text"
              />
            </div>
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-lg bg-nx-surface border border-nx p-0.5 text-xs">
                {(
                  [
                    ["all", "All"],
                    ["favorites", "Favourites"],
                    ["recent", "Recent"],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    onClick={() => setViewMode(id)}
                    className={`px-3 py-1.5 rounded-md ${
                      viewMode === id ? "bg-blue-600/20 text-blue-300 font-medium" : "text-nx-muted"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                onClick={async () => {
                  await onRefresh();
                  await loadSessions();
                }}
                className="p-2 rounded-lg bg-nx-surface border border-nx text-nx-secondary hover:bg-nx-chip"
                title="Refresh"
              >
                <RefreshCw size={14} />
              </button>
            </div>
          </div>

          <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-nx-subtle text-nx-muted uppercase text-[11px] border-b border-nx">
                  <tr>
                    <th className="py-3 px-4 font-medium">Connection</th>
                    <th className="py-3 px-4 font-medium">Target Host</th>
                    <th className="py-3 px-4 font-medium">Server / OS</th>
                    <th className="py-3 px-4 font-medium">Security &amp; Options</th>
                    <th className="py-3 px-4 font-medium">Last Connected</th>
                    <th className="py-3 px-4 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-divider">
                  {filtered.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-12 text-center text-sm text-nx-subtle-text">
                        <MonitorPlay size={24} className="mx-auto mb-2 text-slate-700" />
                        No VNC desktop profiles yet. Click Add VNC Connection to add an inventory or manual host.
                      </td>
                    </tr>
                  ) : (
                    filtered.map((p) => (
                      <tr key={p.id} className="hover:bg-nx-chip">
                        <td className="py-3.5 px-4">
                          <div className="flex items-center gap-2.5">
                            <button
                              onClick={async () => {
                                try {
                                  await remoteApiFetch(`/api/vnc/profiles/${p.id}/favorite`, { method: "POST" });
                                  await onRefresh();
                                } catch (err: any) {
                                  setNotice({ type: "err", text: err.message });
                                }
                              }}
                              className={p.is_favorite ? "text-amber-400" : "text-slate-600 hover:text-amber-400"}
                            >
                              <Star size={15} fill={p.is_favorite ? "currentColor" : "none"} />
                            </button>
                            <div>
                              <div className="text-[13px] font-semibold text-nx-text">{p.name}</div>
                              <span
                                className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${
                                  p.host_source === "inventory"
                                    ? "bg-blue-500/15 text-blue-300"
                                    : "bg-nx-chip text-nx-secondary"
                                }`}
                              >
                                {p.host_source === "inventory" ? "Inventory host" : "Manual host"}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="text-nx-secondary font-medium">{p.hostname}</div>
                          <div className="text-[11px] font-mono text-nx-muted">
                            {p.ip_address}:{p.effective_port}
                            {p.display_number !== null ? ` (:${p.display_number})` : ""}
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="text-nx-secondary">{SERVER_LABELS[p.server_type]}</div>
                          <div className="text-[11px] text-nx-muted">
                            {p.operating_system || "Unknown OS"}
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={`inline-flex items-center gap-1 text-[11px] font-medium ${
                                p.encryption_mode === "ssh_tunnel"
                                  ? "text-emerald-400"
                                  : p.encryption_mode === "tls_required"
                                  ? "text-sky-400"
                                  : "text-amber-400"
                              }`}
                            >
                              {p.encryption_mode === "ssh_tunnel" ? (
                                <>
                                  <Lock size={12} />{" "}
                                  {p.ssh_profile_name ? `SSH Tunnel (${p.ssh_profile_name})` : "SSH Tunnel"}
                                </>
                              ) : p.encryption_mode === "tls_required" ? (
                                <><Lock size={12} /> TLS Required</>
                              ) : (
                                <><ShieldAlert size={12} /> Standard RFB</>
                              )}
                            </span>
                            {p.read_only && (
                              <span className="px-1.5 py-0.5 rounded bg-nx-chip text-amber-700 dark:text-amber-300 text-[10px]">
                                Read-only
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-nx-muted mt-0.5">
                            {p.auth_mode === "none"
                              ? "No auth"
                              : p.auth_mode === "username_password"
                              ? `User + Pass ${p.has_password ? "• Saved" : "• Missing"}`
                              : `VNC Pass ${p.has_password ? "• Saved" : "• Missing"}`}
                            {" • "}
                            {p.color_depth}-bit
                          </div>
                        </td>
                        <td className="py-3.5 px-4 text-nx-muted">
                          {formatRelativeTime(p.last_connected_at)}
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex items-center justify-end gap-1.5">
                            <button
                              onClick={() => handleConnect(p)}
                              disabled={busyId === `conn-${p.id}`}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
                            >
                              {busyId === `conn-${p.id}` ? <LoaderCircle size={13} className="animate-spin" /> : <MonitorPlay size={13} />}
                              Connect
                            </button>
                            <button
                              onClick={() => handleTest(p)}
                              disabled={busyId === `test-${p.id}`}
                              title="Probe TCP and RFB banner (does not verify VNC login)"
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-amber-700 dark:text-amber-300"
                            >
                              {busyId === `test-${p.id}` ? <LoaderCircle size={13} className="animate-spin" /> : <Cable size={13} />}
                              Test
                            </button>
                            <button onClick={() => openEdit(p)} title="Edit" className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary">
                              <Pencil size={13} />
                            </button>
                            <button
                              onClick={async () => {
                                try {
                                  await remoteApiFetch(`/api/vnc/profiles/${p.id}/duplicate`, { method: "POST" });
                                  await onRefresh();
                                } catch (err: any) {
                                  setNotice({ type: "err", text: err.message });
                                }
                              }}
                              title="Duplicate"
                              className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                            >
                              <Copy size={13} />
                            </button>
                            <button onClick={() => setDeleteTarget(p)} title="Delete" className="p-1.5 rounded-lg bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400">
                              <Trash2 size={13} />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Collapsible Session History */}
      {showHistory && (
        <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden text-xs">
          <div className="px-4 py-2.5 border-b border-nx flex items-center justify-between">
            <h3 className="text-xs font-semibold text-nx-text uppercase tracking-wider">
              VNC Session History ({sessions.length})
            </h3>
            <button onClick={loadSessions} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-nx-chip text-nx-secondary">
              <RefreshCw size={12} /> Refresh
            </button>
          </div>
          <div className="overflow-x-auto max-h-56">
            <table className="w-full text-left text-xs">
              <thead className="bg-nx-subtle text-nx-muted border-b border-nx">
                <tr>
                  <th className="py-2 px-4">Profile / Host</th>
                  <th className="py-2 px-4">Destination</th>
                  <th className="py-2 px-4">Status</th>
                  <th className="py-2 px-4">Duration</th>
                  <th className="py-2 px-4">Close Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {sessions.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-nx-subtle-text">
                      No VNC sessions recorded yet.
                    </td>
                  </tr>
                ) : (
                  sessions.map((s) => (
                    <tr key={s.session_uuid}>
                      <td className="py-2 px-4 text-nx-secondary">{s.profile_name || s.hostname}</td>
                      <td className="py-2 px-4 font-mono text-nx-muted">{s.target_host}:{s.target_port}</td>
                      <td className="py-2 px-4">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[11px] ${
                            s.status === "active"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : s.status === "failed"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-nx-chip text-nx-secondary"
                          }`}
                        >
                          {s.status}
                        </span>
                      </td>
                      <td className="py-2 px-4 font-mono text-nx-muted">{formatDuration(s.duration_seconds)}</td>
                      <td className="py-2 px-4 text-nx-muted">{s.close_reason || "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Add / Edit VNC Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSave}
            className="w-full max-w-xl bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 text-xs my-8"
          >
            <div className="flex justify-between items-center">
              <h3 className="text-base font-bold text-nx-text">
                {editing ? "Edit VNC Connection" : "New VNC Connection"}
              </h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-nx-muted"><X size={18} /></button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">Connection Name</label>
                <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. lab-ubuntu-vnc" className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>

              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">Host Source</label>
                <div className="inline-flex rounded-lg bg-nx-subtle border border-nx p-0.5">
                  <button
                    type="button"
                    onClick={() => setHostSource("inventory")}
                    disabled={hosts.length === 0}
                    className={`px-3 py-1.5 rounded-md disabled:opacity-40 ${hostSource === "inventory" ? "bg-blue-600/25 text-blue-700 dark:text-blue-300 font-medium" : "text-nx-muted"}`}
                  >
                    Inventory Host
                  </button>
                  <button
                    type="button"
                    onClick={() => setHostSource("manual")}
                    className={`px-3 py-1.5 rounded-md ${hostSource === "manual" ? "bg-blue-600/25 text-blue-700 dark:text-blue-300 font-medium" : "text-nx-muted"}`}
                  >
                    Manual Host / IP
                  </button>
                </div>
                <p className="text-[11px] text-nx-subtle-text mt-1">
                  Inventory hosts are not assumed to run VNC until tested or connected.
                </p>
              </div>

              {hostSource === "inventory" ? (
                <div className="sm:col-span-2">
                  <label className="block text-nx-secondary mb-1 font-medium">Inventory Host</label>
                  <select value={hostId} onChange={(e) => setHostId(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                    {hosts.map((h) => (
                      <option key={h.id} value={h.id}>
                        {h.hostname} ({h.ip_address}) — {h.operating_system || h.connection_type}
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="sm:col-span-2">
                  <label className="block text-nx-secondary mb-1 font-medium">Manual Hostname / IP</label>
                  <input required value={manualHost} onChange={(e) => setManualHost(e.target.value)} placeholder="192.168.10.50 or 127.0.0.1" className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text font-mono" />
                </div>
              )}

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">VNC Port</label>
                <input
                  required
                  type="number"
                  min={1}
                  max={65535}
                  disabled={displayNumber.trim() !== ""}
                  value={displayNumber.trim() !== "" ? 5900 + Number(displayNumber || 0) : vncPort}
                  onChange={(e) => setVncPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text disabled:opacity-60"
                />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Display # (optional, 0–99)</label>
                <input
                  type="number"
                  min={0}
                  max={99}
                  value={displayNumber}
                  onChange={(e) => setDisplayNumber(e.target.value)}
                  placeholder="e.g. 1 → port 5901"
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">VNC Server</label>
                <select value={serverType} onChange={(e) => setServerType(e.target.value as VncProfile["server_type"])} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value="tigervnc">TigerVNC</option>
                  <option value="tightvnc">TightVNC</option>
                  <option value="realvnc">RealVNC</option>
                  <option value="ultravnc">UltraVNC</option>
                  <option value="other">Other compatible VNC</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Encryption Mode</label>
                <select value={encryptionMode} onChange={(e) => setEncryptionMode(e.target.value as VncProfile["encryption_mode"])} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value="standard">Standard RFB (LAN / trusted only)</option>
                  <option value="ssh_tunnel">SSH Tunnel (loopback only)</option>
                  <option value="tls_required">TLS / VeNCrypt Required (fail closed)</option>
                </select>
              </div>

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Authentication Method</label>
                <select value={authMode} onChange={(e) => setAuthMode(e.target.value as VncProfile["auth_mode"])} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value="vnc_password">VNC Password</option>
                  <option value="username_password">Username + Password</option>
                  <option value="none">None (loopback/tunnel only)</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Timeout (seconds)</label>
                <input type="number" min={3} max={60} value={timeoutSeconds} onChange={(e) => setTimeoutSeconds(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>

              {authMode === "username_password" && (
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">Username</label>
                  <input required value={username} onChange={(e) => setUsername(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
                </div>
              )}

              {authMode !== "none" && (
                <div className={authMode === "username_password" ? "" : "sm:col-span-2"}>
                  <label className="block text-nx-secondary mb-1 font-medium">
                    VNC Password{" "}
                    {editing?.has_password && <span className="text-emerald-700 dark:text-emerald-400 font-normal">(saved — blank keeps)</span>}
                  </label>
                  <input
                    type="password"
                    required={!editing?.has_password}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Encrypted at rest via MultiFernet"
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                  />
                </div>
              )}

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Color Depth</label>
                <select value={colorDepth} onChange={(e) => setColorDepth(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value={8}>8-bit (low bandwidth)</option>
                  <option value={16}>16-bit</option>
                  <option value={24}>24-bit</option>
                  <option value={32}>32-bit</option>
                </select>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">Compress (0–9)</label>
                  <input type="number" min={0} max={9} value={compressLevel} onChange={(e) => setCompressLevel(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
                </div>
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">Cursor</label>
                  <select value={cursorMode} onChange={(e) => setCursorMode(e.target.value as "local" | "remote")} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                    <option value="local">Local</option>
                    <option value="remote">Remote</option>
                  </select>
                </div>
              </div>
            </div>

            {encryptionMode === "ssh_tunnel" && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded-lg bg-emerald-500/5 border border-emerald-500/25">
                <div className="sm:col-span-2 text-[11px] text-emerald-200">
                  For localhost-only VNC servers (like Kali TigerVNC <code className="font-mono">:1</code> on <code className="font-mono">127.0.0.1:5901</code>), pick a pinned SSH profile below and NexusOps will establish and clean up the SSH tunnel automatically for <code className="font-mono">guacd</code>.
                </div>
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">SSH Tunnel Profile</label>
                  <select
                    value={sshProfileId}
                    onChange={(e) => setSshProfileId(e.target.value ? Number(e.target.value) : "")}
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                  >
                    <option value="">None (manual loopback tunnel)</option>
                    {sshProfiles.map((sp) => (
                      <option
                        key={sp.id}
                        value={sp.id}
                        disabled={sp.host_active === false && Number(sshProfileId) !== sp.id}
                      >
                        {sp.name} — {sp.ssh_username}@{sp.ip_address || sp.hostname}:{sp.ssh_port}
                        {sp.host_active === false
                          ? " (inactive host)"
                          : sp.fingerprint_verified
                          ? " (pinned)"
                          : " (unpinned)"}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">Remote VNC Bind Host</label>
                  <input
                    value={remoteVncHost}
                    onChange={(e) => setRemoteVncHost(e.target.value)}
                    placeholder="127.0.0.1"
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text font-mono"
                  />
                </div>
              </div>
            )}
            {encryptionMode === "standard" && (
              <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-[11px]">
                Standard RFB authentication is not strongly encrypted. For untrusted networks, forward VNC through an SSH Tunnel (127.0.0.1) and choose SSH Tunnel mode.
              </div>
            )}
            {encryptionMode === "tls_required" && (
              <div className="p-2.5 rounded-lg bg-sky-500/10 border border-sky-500/30 text-sky-200 text-[11px]">
                Connections fail closed unless <code className="font-mono">GUACAMOLE_VNC_TLS_SUPPORTED=true</code> is verified on your <code className="font-mono">guacd</code> build. NexusOps never silently downgrades to plaintext.
              </div>
            )}

            <div className="flex flex-wrap gap-4 pt-1 text-nx-secondary">
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={clipboardEnabled} onChange={(e) => setClipboardEnabled(e.target.checked)} />Clipboard sync</label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />Read-only view</label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={isFavorite} onChange={(e) => setIsFavorite(e.target.checked)} />Favourite</label>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-nx">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold">{editing ? "Save Changes" : "Create Connection"}</button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-4 text-xs">
            <h3 className="text-base font-bold text-nx-text">Delete VNC Profile</h3>
            <p className="text-nx-muted text-sm">Delete <span className="text-nx-text font-semibold">{deleteTarget.name}</span> and its encrypted credentials?</p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button
                onClick={async () => {
                  try {
                    await remoteApiFetch(`/api/vnc/profiles/${deleteTarget.id}`, { method: "DELETE" });
                    setDeleteTarget(null);
                    await onRefresh();
                  } catch (err: any) {
                    setNotice({ type: "err", text: err.message });
                  }
                }}
                className="px-3.5 py-2 rounded-lg bg-rose-600 text-white font-semibold"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
