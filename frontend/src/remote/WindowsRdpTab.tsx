import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Cable,
  CheckCircle2,
  Copy,
  History,
  LoaderCircle,
  Maximize2,
  Minimize2,
  Monitor,
  Pencil,
  Plus,
  Power,
  RefreshCw,
  Search,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { getToken } from "../services/api";
import {
  formatDuration,
  formatRelativeTime,
  remoteApiFetch,
  type RdpGatewayHealth,
  type RdpProfile,
  type RdpSessionRecord,
  type WindowsHost,
} from "./types";
import { runConfirmedDelete } from "./deleteDialog";

interface ActiveRdpTab {
  sessionUuid: string;
  profileId: number;
  title: string;
  hostname: string;
  clientUrl: string;
  expiresAt: string;
}

interface WindowsRdpTabProps {
  hosts: WindowsHost[];
  profiles: RdpProfile[];
  createTrigger?: number;
  launchProfile?: { profile: RdpProfile; reqId: number } | null;
  onConsumeLaunchProfile?: () => void;
  onRefresh: () => Promise<void>;
  onActiveCountChange: (count: number) => void;
}

export function WindowsRdpTab({
  hosts,
  profiles,
  createTrigger = 0,
  launchProfile,
  onConsumeLaunchProfile,
  onRefresh,
  onActiveCountChange,
}: WindowsRdpTabProps) {
  const [gatewayHealth, setGatewayHealth] = useState<RdpGatewayHealth | null>(null);
  const [checkingGateway, setCheckingGateway] = useState(false);
  const [sessions, setSessions] = useState<RdpSessionRecord[]>([]);
  const [showHistory, setShowHistory] = useState(false);

  const [activeTabs, setActiveTabs] = useState<ActiveRdpTab[]>([]);
  const [activeTabUuid, setActiveTabUuid] = useState<string | null>(null);
  const [showProfilesWhileActive, setShowProfilesWhileActive] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);

  const [viewMode, setViewMode] = useState<"all" | "favorites" | "recent">("all");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<{ type: "ok" | "err" | "warn"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const consumedLaunchRef = useRef<number | null>(null);

  // Add/Edit Modal
  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState<RdpProfile | null>(null);
  const [name, setName] = useState("");
  const [hostId, setHostId] = useState<number>(hosts[0]?.id ?? 0);
  const [rdpPort, setRdpPort] = useState(3389);
  const [username, setUsername] = useState("Administrator");
  const [domain, setDomain] = useState("");
  const [password, setPassword] = useState("");
  const [resolution, setResolution] = useState("1920x1080");
  const [colorDepth, setColorDepth] = useState(24);
  const [nlaEnabled, setNlaEnabled] = useState(true);
  const [clipboardEnabled, setClipboardEnabled] = useState(true);
  const [fileTransferEnabled, setFileTransferEnabled] = useState(true);
  const [isFavorite, setIsFavorite] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<RdpProfile | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const deletingRef = useRef(false);

  const runGatewayCheck = useCallback(async (showToast = false) => {
    setCheckingGateway(true);
    try {
      const health = await remoteApiFetch<RdpGatewayHealth>("/api/rdp/gateway/health");
      setGatewayHealth(health);
      if (showToast) {
        if (health.reachable && health.api_tokens_status === "ready" && health.secret_key_valid && health.public_url_browser_safe) {
          setNotice({ type: "ok", text: "Guacamole gateway is reachable and /api/tokens responded (note: Windows RDP auth is verified only when a session connects)." });
        } else {
          setNotice({ type: "warn", text: health.error || "Guacamole gateway is not fully ready." });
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
      const res = await remoteApiFetch<{ items: RdpSessionRecord[] }>("/api/rdp/sessions?page=1&page_size=25");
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

  const activeTabsRef = useRef<ActiveRdpTab[]>([]);
  useEffect(() => {
    activeTabsRef.current = activeTabs;
  }, [activeTabs]);

  useEffect(() => {
    const closeOpenSessions = () => {
      const token = getToken();
      if (!token) return;
      for (const tab of activeTabsRef.current) {
        fetch(`/api/rdp/sessions/${tab.sessionUuid}/close`, {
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
    setHostId(hosts[0]?.id ?? 0);
    setRdpPort(3389);
    setUsername("Administrator");
    setDomain("");
    setPassword("");
    setResolution("1920x1080");
    setColorDepth(24);
    setNlaEnabled(true);
    setClipboardEnabled(true);
    setFileTransferEnabled(true);
    setIsFavorite(false);
    setShowModal(true);
  };

  useEffect(() => {
    if (createTrigger > 0 && hosts.length > 0) {
      openCreate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createTrigger]);

  const openEdit = (p: RdpProfile) => {
    setEditing(p);
    setName(p.name);
    setHostId(p.host_id);
    setRdpPort(p.rdp_port);
    setUsername(p.username);
    setDomain(p.domain || "");
    setPassword("");
    setResolution(p.resolution);
    setColorDepth(p.color_depth);
    setNlaEnabled(p.nla_enabled);
    setClipboardEnabled(p.clipboard_enabled);
    setFileTransferEnabled(p.file_transfer_enabled);
    setIsFavorite(p.is_favorite);
    setShowModal(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    try {
      const payload: Record<string, any> = {
        name: name.trim(),
        host_id: hostId,
        rdp_port: rdpPort,
        username: username.trim(),
        domain: domain.trim() || null,
        resolution: resolution.trim(),
        color_depth: colorDepth,
        nla_enabled: nlaEnabled,
        clipboard_enabled: clipboardEnabled,
        file_transfer_enabled: fileTransferEnabled,
        is_favorite: isFavorite,
      };
      if (password) payload.password = password;

      if (editing) {
        await remoteApiFetch(`/api/rdp/profiles/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Updated RDP profile "${name.trim()}".` });
      } else {
        await remoteApiFetch("/api/rdp/profiles", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Created RDP profile "${name.trim()}".` });
      }
      setShowModal(false);
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleTestTcp = async (p: RdpProfile) => {
    setBusyId(`tcp-${p.id}`);
    setNotice(null);
    try {
      const res = await remoteApiFetch<{ tcp_reachable: boolean; rdp_auth_verified: boolean; message: string }>(
        `/api/rdp/profiles/${p.id}/test`,
        { method: "POST" }
      );
      setNotice({ type: "warn", text: `${p.name} — TCP Only Check: ${res.message}` });
    } catch (err: any) {
      setNotice({ type: "err", text: `${p.name} — TCP Check Failed: ${err.message}` });
    } finally {
      setBusyId(null);
    }
  };

  const handleConnect = useCallback(
    async (p: RdpProfile) => {
      setBusyId(`conn-${p.id}`);
      setNotice(null);
      try {
        const res = await remoteApiFetch<{
          session_uuid: string;
          profile_id: number;
          profile_name: string;
          hostname: string;
          client_url: string;
          expires_at: string;
        }>(`/api/rdp/profiles/${p.id}/connect`, { method: "POST" });

        const tab: ActiveRdpTab = {
          sessionUuid: res.session_uuid,
          profileId: res.profile_id,
          title: res.profile_name,
          hostname: res.hostname,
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

  const handleCloseTab = async (tab: ActiveRdpTab) => {
    await remoteApiFetch(`/api/rdp/sessions/${tab.sessionUuid}/close`, {
      method: "POST",
    }).catch(() => {});
    setActiveTabs((prev) => {
      const next = prev.filter((t) => t.sessionUuid !== tab.sessionUuid);
      if (activeTabUuid === tab.sessionUuid) {
        setActiveTabUuid(next.length > 0 ? next[next.length - 1].sessionUuid : null);
      }
      return next;
    });
    await loadSessions();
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
          (p.hostname || "").toLowerCase().includes(q) ||
          (p.ip_address || "").toLowerCase().includes(q) ||
          p.username.toLowerCase().includes(q)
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
            <span
              className={`h-2 w-2 rounded-full ${
                gatewayHealth?.configured ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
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
            <span
              className={`h-2 w-2 rounded-full ${
                activeTabs.length > 0 ? "bg-emerald-400" : "bg-slate-600"
              }`}
            />
            3. RDP Sessions: {activeTabs.length > 0 ? `${activeTabs.length} active` : "None active"}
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
            disabled={hosts.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
          >
            <Plus size={13} /> Add RDP Profile
          </button>
        </div>
      </div>

      {gatewayHealth && !gatewayHealth.configured && (
        <div className="px-4 py-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs flex items-start gap-2.5">
          <AlertTriangle size={15} className="shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">Apache Guacamole is not configured.</span>{" "}
            Set <code className="font-mono">GUACAMOLE_URL</code>,{" "}
            <code className="font-mono">GUACAMOLE_PUBLIC_URL</code>, and{" "}
            <code className="font-mono">GUACAMOLE_JSON_SECRET_KEY</code> in{" "}
            <code className="font-mono">backend/.env</code>, place{" "}
            <code className="font-mono">guacamole-auth-json-1.5.5.jar</code> in{" "}
            <code className="font-mono">guacamole/extensions/</code>, and see{" "}
            <code className="font-mono">docs/OFFLINE_RDP_GUACAMOLE.md</code>.
          </div>
        </div>
      )}

      {gatewayHealth?.configured && !gatewayHealth.public_url_browser_safe && (
        <div className="px-4 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs flex items-center gap-2">
          <AlertTriangle size={14} />
          <code className="font-mono">GUACAMOLE_PUBLIC_URL</code> appears to use a Docker-internal hostname.
          Set it to a browser-reachable HTTPS URL.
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

      {/* Active RDP Session Tabs Strip (when sessions exist) */}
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

      {/* Full-Width Remote Desktop Viewer (hidden when browsing profiles so iframes stay alive!) */}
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
            <span className="text-nx-text font-semibold">{activeTab.title} ({activeTab.hostname})</span>
            <div className="flex items-center gap-2">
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
              title={`RDP ${t.title}`}
              allow="clipboard-read; clipboard-write; fullscreen"
              className={`w-full h-full border-0 bg-black ${
                t.sessionUuid === activeTabUuid ? "block" : "hidden"
              }`}
            />
          ))}
        </div>
      </div>

      {/* Full-Width Windows RDP Profiles Table */}
      {!showingViewer && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="relative flex-1 max-w-sm">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-nx-subtle-text" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search Windows RDP profiles..."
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
                    <th className="py-3 px-4 font-medium">Profile</th>
                    <th className="py-3 px-4 font-medium">Windows Host</th>
                    <th className="py-3 px-4 font-medium">Account</th>
                    <th className="py-3 px-4 font-medium">Display &amp; Security</th>
                    <th className="py-3 px-4 font-medium">Last Used</th>
                    <th className="py-3 px-4 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-divider">
                  {filtered.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-12 text-center text-sm text-nx-subtle-text">
                        <Monitor size={24} className="mx-auto mb-2 text-slate-700" />
                        {hosts.length === 0
                          ? "No Windows hosts found in inventory yet."
                          : "No RDP profiles match this filter."}
                      </td>
                    </tr>
                  ) : (
                    filtered.map((p) => (
                      <tr key={p.id} className="hover:bg-nx-chip">
                        <td className="py-3.5 px-4">
                          <div className="flex items-center gap-2.5">
                            <button
                              onClick={async () => {
                                setNotice(null);
                                try {
                                  await remoteApiFetch(`/api/rdp/profiles/${p.id}/favorite`, { method: "POST" });
                                  await onRefresh();
                                } catch (err: any) {
                                  setNotice({ type: "err", text: err?.message || "Failed to update favourite" });
                                }
                              }}
                              className={p.is_favorite ? "text-amber-400" : "text-slate-600 hover:text-amber-400"}
                            >
                              <Star size={15} fill={p.is_favorite ? "currentColor" : "none"} />
                            </button>
                            <span className="text-[13px] font-semibold text-nx-text">{p.name}</span>
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="text-nx-secondary font-medium">{p.hostname || `host#${p.host_id}`}</div>
                          <div className="text-[11px] text-nx-muted font-mono">{p.ip_address || "—"}:{p.rdp_port}</div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="font-mono text-nx-secondary">
                            {p.domain ? `${p.domain}\\` : ""}{p.username}
                          </div>
                          <div className="text-[11px] text-nx-muted">
                            {p.has_password ? "Password saved" : "Prompt at sign-in"}
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="text-nx-secondary">{p.resolution} • {p.color_depth}-bit</div>
                          <div className="text-[11px] text-nx-muted">
                            {p.nla_enabled ? "NLA" : "Any security"}
                            {p.clipboard_enabled ? " • Clipboard" : ""}
                            {p.file_transfer_enabled ? " • Drive" : ""}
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
                              {busyId === `conn-${p.id}` ? <LoaderCircle size={13} className="animate-spin" /> : <Monitor size={13} />}
                              Connect
                            </button>
                            <button
                              onClick={() => handleTestTcp(p)}
                              disabled={busyId === `tcp-${p.id}`}
                              title="TCP port check only (does not test RDP login)"
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-amber-700 dark:text-amber-300"
                            >
                              {busyId === `tcp-${p.id}` ? <LoaderCircle size={13} className="animate-spin" /> : <Cable size={13} />}
                              TCP
                            </button>
                            <button onClick={() => openEdit(p)} title="Edit" className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary">
                              <Pencil size={13} />
                            </button>
                            <button
                              onClick={async () => {
                                setNotice(null);
                                try {
                                  await remoteApiFetch(`/api/rdp/profiles/${p.id}/duplicate`, { method: "POST" });
                                  await onRefresh();
                                } catch (err: any) {
                                  setNotice({ type: "err", text: err?.message || "Failed to duplicate RDP profile" });
                                }
                              }}
                              title="Duplicate"
                              className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                            >
                              <Copy size={13} />
                            </button>
                            <button
                              onClick={() => {
                                setDeleteError(null);
                                setDeleteTarget(p);
                              }}
                              title="Delete"
                              className="p-1.5 rounded-lg bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400"
                            >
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

      {/* Collapsible RDP Session History */}
      {showHistory && (
        <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden text-xs">
          <div className="px-4 py-2.5 border-b border-nx flex items-center justify-between">
            <h3 className="text-xs font-semibold text-nx-text uppercase tracking-wider">
              RDP Session History ({sessions.length})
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
                  <th className="py-2 px-4">Status</th>
                  <th className="py-2 px-4">Started</th>
                  <th className="py-2 px-4">Duration</th>
                  <th className="py-2 px-4">Close Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {sessions.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-nx-subtle-text">
                      No RDP sessions recorded yet.
                    </td>
                  </tr>
                ) : (
                  sessions.map((s) => (
                    <tr key={s.session_uuid}>
                      <td className="py-2 px-4 text-nx-secondary">{s.profile_name || s.hostname || `host#${s.host_id}`}</td>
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
                      <td className="py-2 px-4 text-nx-muted">{formatRelativeTime(s.started_at)}</td>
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

      {/* Add/Edit RDP Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSave}
            className="w-full max-w-lg bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 text-xs my-8"
          >
            <div className="flex justify-between items-center">
              <h3 className="text-base font-bold text-nx-text">
                {editing ? "Edit Windows RDP Profile" : "New Windows RDP Profile"}
              </h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-nx-muted"><X size={18} /></button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">Profile Name</label>
                <input required value={name} onChange={(e) => setName(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Windows Host</label>
                <select value={hostId} onChange={(e) => setHostId(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  {hosts.map((h) => (
                    <option key={h.id} value={h.id}>{h.hostname} ({h.ip_address})</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">RDP Port</label>
                <input required type="number" min={1} max={65535} value={rdpPort} onChange={(e) => setRdpPort(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Username</label>
                <input required value={username} onChange={(e) => setUsername(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Domain (optional)</label>
                <input value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="CORP" className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">
                  Password {editing?.has_password && <span className="text-emerald-700 dark:text-emerald-400 font-normal">(saved — leave blank to keep)</span>}
                </label>
                <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Leave blank to prompt at Windows sign-in" className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Resolution</label>
                <select value={resolution} onChange={(e) => setResolution(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value="1280x720">1280x720</option>
                  <option value="1366x768">1366x768</option>
                  <option value="1600x900">1600x900</option>
                  <option value="1920x1080">1920x1080</option>
                  <option value="2560x1440">2560x1440</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Color Depth</label>
                <select value={colorDepth} onChange={(e) => setColorDepth(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text">
                  <option value={16}>16-bit</option>
                  <option value={24}>24-bit</option>
                  <option value={32}>32-bit</option>
                </select>
              </div>
            </div>
            <div className="flex flex-wrap gap-4 pt-1 text-nx-secondary">
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={nlaEnabled} onChange={(e) => setNlaEnabled(e.target.checked)} />Require NLA</label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={clipboardEnabled} onChange={(e) => setClipboardEnabled(e.target.checked)} />Clipboard</label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={fileTransferEnabled} onChange={(e) => setFileTransferEnabled(e.target.checked)} />File Transfer</label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={isFavorite} onChange={(e) => setIsFavorite(e.target.checked)} />Favourite</label>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-nx">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold">{editing ? "Save Changes" : "Create Profile"}</button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-4 text-xs">
            <h3 className="text-base font-bold text-nx-text">Delete RDP Profile</h3>
            <p className="text-nx-muted text-sm">Delete <span className="text-nx-text font-semibold">{deleteTarget.name}</span> and its stored password?</p>
            {deleteError && (
              <div
                role="alert"
                className="flex items-start gap-2 p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300"
              >
                <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                <span>{deleteError}</span>
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={deleting}
                onClick={() => {
                  if (deletingRef.current) return;
                  setDeleteError(null);
                  setDeleteTarget(null);
                }}
                className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary disabled:opacity-40"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={async () => {
                  if (deletingRef.current) return;
                  deletingRef.current = true;
                  setNotice(null);
                  try {
                    await runConfirmedDelete(
                      deleteTarget,
                      false,
                      (target) =>
                        remoteApiFetch(`/api/rdp/profiles/${target.id}`, {
                          method: "DELETE",
                        }),
                      async (target) => {
                        setNotice({ type: "ok", text: `Deleted RDP profile "${target.name}".` });
                        await onRefresh();
                      },
                      {
                        setDeleting,
                        setError: setDeleteError,
                        setTarget: setDeleteTarget,
                      },
                      "Failed to delete RDP profile"
                    );
                  } finally {
                    deletingRef.current = false;
                  }
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white font-semibold"
              >
                {deleting && <LoaderCircle size={12} className="animate-spin" />}
                {deleting ? "Deleting..." : deleteError ? "Retry Delete" : "Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
