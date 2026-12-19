import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Cable,
  CheckCircle2,
  Copy,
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
import {
  formatDuration,
  formatRelativeTime,
  remoteApiFetch,
  type RdpGatewayStatus,
  type RdpProfile,
  type RdpSessionRecord,
  type WindowsHost,
} from "./types";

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
  onRefresh: () => Promise<void>;
  onActiveCountChange: (count: number) => void;
}

export function WindowsRdpTab({
  hosts,
  profiles,
  onRefresh,
  onActiveCountChange,
}: WindowsRdpTabProps) {
  const [gatewayStatus, setGatewayStatus] = useState<RdpGatewayStatus | null>(null);
  const [sessions, setSessions] = useState<RdpSessionRecord[]>([]);
  const [activeTabs, setActiveTabs] = useState<ActiveRdpTab[]>([]);
  const [activeTabUuid, setActiveTabUuid] = useState<string | null>(null);
  const [fullscreen, setFullscreen] = useState(false);

  const [viewMode, setViewMode] = useState<"all" | "favorites" | "recent">("all");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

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

  const loadMeta = useCallback(async () => {
    try {
      const [st, sess] = await Promise.all([
        remoteApiFetch<RdpGatewayStatus>("/api/rdp/status"),
        remoteApiFetch<{ items: RdpSessionRecord[] }>("/api/rdp/sessions?page=1&page_size=25"),
      ]);
      setGatewayStatus(st);
      setSessions(sess.items || []);
    } catch {
      // keep silent if transient
    }
  }, []);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    onActiveCountChange(activeTabs.length);
  }, [activeTabs.length, onActiveCountChange]);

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

  const handleTest = async (p: RdpProfile) => {
    setBusyId(`test-${p.id}`);
    setNotice(null);
    try {
      const res = await remoteApiFetch<{ reachable: boolean; message: string }>(
        `/api/rdp/profiles/${p.id}/test`,
        { method: "POST" }
      );
      setNotice({ type: "ok", text: `${p.name}: ${res.message}` });
    } catch (err: any) {
      setNotice({ type: "err", text: `${p.name}: ${err.message}` });
    } finally {
      setBusyId(null);
    }
  };

  const handleConnect = async (p: RdpProfile) => {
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
      await onRefresh();
      await loadMeta();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
      await loadMeta();
    } finally {
      setBusyId(null);
    }
  };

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
    await loadMeta();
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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-white">Windows Remote Desktop (RDP)</h2>
          <p className="text-xs text-slate-400">
            Apache Guacamole HTML5 gateway with encrypted auth-json tokens, NLA, and session auditing.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={openCreate}
            disabled={hosts.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
          >
            <Plus size={14} /> Add RDP Profile
          </button>
          <button
            onClick={async () => {
              await onRefresh();
              await loadMeta();
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700"
          >
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      {/* Honest Gateway Status Banner */}
      {gatewayStatus && !gatewayStatus.configured && (
        <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs flex items-start gap-2">
          <AlertTriangle size={15} className="shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">Apache Guacamole Gateway Not Configured</div>
            <p className="text-[11px] text-amber-200/80 mt-0.5">
              Set <code className="font-mono">GUACAMOLE_URL</code> and{" "}
              <code className="font-mono">GUACAMOLE_JSON_SECRET_KEY</code> in{" "}
              <code className="font-mono">backend/.env</code> and start{" "}
              <code className="font-mono">docker-compose.guacamole.yml</code> to enable live RDP sessions.
              See <code className="font-mono">docs/OFFLINE_RDP_GUACAMOLE.md</code>.
            </p>
          </div>
        </div>
      )}

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 p-3 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : "bg-rose-500/10 border-rose-500/30 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.type === "ok" ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            {notice.text}
          </span>
          <button onClick={() => setNotice(null)}><X size={13} /></button>
        </div>
      )}

      {/* Split Workspace */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <div className="xl:col-span-4 rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <div className="inline-flex rounded-lg bg-[#070d19] border border-slate-800 p-0.5 text-[11px]">
              {(
                [
                  ["all", "All"],
                  ["favorites", "Favs"],
                  ["recent", "Recent"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  onClick={() => setViewMode(id)}
                  className={`px-2.5 py-1 rounded ${
                    viewMode === id ? "bg-blue-600/25 text-blue-300 font-medium" : "text-slate-400"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <span className="text-[11px] text-slate-500">{filtered.length}</span>
          </div>

          <div className="relative">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search RDP profiles..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
          </div>

          <div className="space-y-2 max-h-[460px] overflow-y-auto">
            {filtered.length === 0 ? (
              <div className="py-8 text-center text-slate-500">
                {hosts.length === 0
                  ? "No Windows hosts in inventory yet."
                  : "No RDP profiles match this filter."}
              </div>
            ) : (
              filtered.map((p) => (
                <div
                  key={p.id}
                  className="p-3 rounded-lg bg-[#070d19] border border-slate-800 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold text-white">{p.name}</div>
                      <div className="text-[11px] text-slate-400">
                        {p.hostname || `host#${p.host_id}`} ({p.ip_address || "—"})
                      </div>
                    </div>
                    <button
                      onClick={async () => {
                        await remoteApiFetch(`/api/rdp/profiles/${p.id}/favorite`, { method: "POST" });
                        await onRefresh();
                      }}
                      className={p.is_favorite ? "text-amber-400" : "text-slate-600 hover:text-amber-400"}
                    >
                      <Star size={13} fill={p.is_favorite ? "currentColor" : "none"} />
                    </button>
                  </div>
                  <div className="text-[11px] text-slate-400 font-mono">
                    {p.domain ? `${p.domain}\\` : ""}{p.username} • :{p.rdp_port} • {p.resolution}
                  </div>
                  <div className="flex flex-wrap gap-1 text-[10px]">
                    <span className={`px-1.5 py-0.5 rounded ${p.has_password ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"}`}>
                      {p.has_password ? "Password saved" : "Prompt login"}
                    </span>
                    {p.nla_enabled && (
                      <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300">NLA</span>
                    )}
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <div className="flex gap-1">
                      <button
                        onClick={() => handleTest(p)}
                        disabled={busyId === `test-${p.id}`}
                        title="Test TCP port reachability (not RDP auth)"
                        className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-emerald-400"
                      >
                        {busyId === `test-${p.id}` ? <LoaderCircle size={12} className="animate-spin" /> : <Cable size={12} />}
                      </button>
                      <button onClick={() => openEdit(p)} title="Edit" className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300">
                        <Pencil size={12} />
                      </button>
                      <button
                        onClick={async () => {
                          await remoteApiFetch(`/api/rdp/profiles/${p.id}/duplicate`, { method: "POST" });
                          await onRefresh();
                        }}
                        title="Duplicate"
                        className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                      >
                        <Copy size={12} />
                      </button>
                      <button
                        onClick={() => setDeleteTarget(p)}
                        title="Delete"
                        className="p-1.5 rounded bg-slate-800 hover:bg-rose-500/20 text-rose-400"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <button
                      onClick={() => handleConnect(p)}
                      disabled={busyId === `conn-${p.id}`}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-[11px] font-medium"
                    >
                      {busyId === `conn-${p.id}` && <LoaderCircle size={11} className="animate-spin" />}
                      Connect
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Multi-Session RDP Viewer */}
        <div
          className={
            fullscreen
              ? "fixed inset-0 z-50 bg-[#060b16] p-4 flex flex-col gap-2"
              : "xl:col-span-8 rounded-xl bg-[#060b16] border border-slate-800/90 flex flex-col overflow-hidden"
          }
        >
          <div className="flex items-center justify-between gap-2 px-3 py-2 bg-[#0b1324] border-b border-slate-800 overflow-x-auto">
            <div className="flex items-center gap-1">
              {activeTabs.length === 0 ? (
                <span className="text-[11px] text-slate-500">No active RDP sessions</span>
              ) : (
                activeTabs.map((t) => (
                  <div
                    key={t.sessionUuid}
                    onClick={() => setActiveTabUuid(t.sessionUuid)}
                    className={`flex items-center gap-2 px-3 py-1 rounded-lg text-xs cursor-pointer shrink-0 ${
                      t.sessionUuid === activeTabUuid
                        ? "bg-[#060b16] text-white border border-slate-700"
                        : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    <span className="h-2 w-2 rounded-full bg-emerald-400" />
                    <span>{t.title}</span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleCloseTab(t);
                      }}
                      className="text-slate-500 hover:text-rose-400"
                    >
                      <X size={12} />
                    </button>
                  </div>
                ))
              )}
            </div>
            {activeTab && (
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  onClick={() => handleCloseTab(activeTab)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-rose-600/80 hover:bg-rose-600 text-white text-[11px]"
                >
                  <Power size={12} /> Disconnect
                </button>
                <button
                  onClick={() => setFullscreen((v) => !v)}
                  className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                  title={fullscreen ? "Exit fullscreen" : "Fullscreen"}
                >
                  {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                </button>
              </div>
            )}
          </div>

          <div className="flex-1 min-h-[460px] relative">
            {activeTabs.length === 0 ? (
              <div className="h-[460px] flex flex-col items-center justify-center text-slate-500 text-xs gap-2 p-6 text-center">
                <Monitor size={28} className="text-slate-700" />
                <p>Select a Windows RDP profile and click Connect to launch an isolated Guacamole HTML5 session.</p>
                <p className="text-[11px] text-slate-600">
                  Credentials are encrypted at rest and exchanged server-side using guacamole-auth-json (AES-128-CBC + HMAC-SHA256).
                </p>
              </div>
            ) : (
              activeTabs.map((t) => (
                <iframe
                  key={t.sessionUuid}
                  src={t.clientUrl}
                  title={`RDP ${t.title}`}
                  allow="clipboard-read; clipboard-write; fullscreen"
                  className={`w-full h-full min-h-[460px] bg-black border-0 ${
                    t.sessionUuid === activeTabUuid ? "block" : "hidden"
                  }`}
                />
              ))
            )}
          </div>
        </div>
      </div>

      {/* RDP Session History */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2 text-xs">
        <h3 className="text-xs font-semibold text-white uppercase tracking-wider">
          RDP Session History ({sessions.length})
        </h3>
        <div className="overflow-x-auto max-h-56">
          <table className="w-full text-left text-[11px]">
            <thead className="text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Profile / Host</th>
                <th className="py-1.5 pr-3">Status</th>
                <th className="py-1.5 pr-3">Started</th>
                <th className="py-1.5 pr-3">Duration</th>
                <th className="py-1.5">Close Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-4 text-center text-slate-500">
                    No RDP sessions recorded yet.
                  </td>
                </tr>
              ) : (
                sessions.map((s) => (
                  <tr key={s.session_uuid}>
                    <td className="py-1.5 pr-3 text-slate-200">
                      {s.profile_name || s.hostname || `host#${s.host_id}`}
                    </td>
                    <td className="py-1.5 pr-3">
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] ${
                          s.status === "active"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : s.status === "failed"
                            ? "bg-rose-500/15 text-rose-300"
                            : "bg-slate-800 text-slate-300"
                        }`}
                      >
                        {s.status}
                      </span>
                    </td>
                    <td className="py-1.5 pr-3 text-slate-400">{formatRelativeTime(s.started_at)}</td>
                    <td className="py-1.5 pr-3 font-mono text-slate-400">
                      {formatDuration(s.duration_seconds)}
                    </td>
                    <td className="py-1.5 text-slate-500">{s.close_reason || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Add/Edit Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSave}
            className="w-full max-w-lg bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-3 text-xs my-8"
          >
            <div className="flex justify-between items-center">
              <h3 className="text-sm font-bold text-white">
                {editing ? "Edit Windows RDP Profile" : "Add Windows RDP Profile"}
              </h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-slate-400">
                <X size={16} />
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="sm:col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">Profile Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Windows Host</label>
                <select
                  value={hostId}
                  onChange={(e) => setHostId(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  {hosts.map((h) => (
                    <option key={h.id} value={h.id}>
                      {h.hostname} ({h.ip_address})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">RDP Port</label>
                <input
                  required
                  type="number"
                  min={1}
                  max={65535}
                  value={rdpPort}
                  onChange={(e) => setRdpPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Username</label>
                <input
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Domain (optional)</label>
                <input
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  placeholder="CORP"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">
                  Password{" "}
                  {editing?.has_password && (
                    <span className="text-emerald-400">(saved — leave blank to keep)</span>
                  )}
                </label>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Leave blank to prompt at Windows sign-in"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Resolution</label>
                <select
                  value={resolution}
                  onChange={(e) => setResolution(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  <option value="1280x720">1280x720</option>
                  <option value="1366x768">1366x768</option>
                  <option value="1600x900">1600x900</option>
                  <option value="1920x1080">1920x1080</option>
                  <option value="2560x1440">2560x1440</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Color Depth</label>
                <select
                  value={colorDepth}
                  onChange={(e) => setColorDepth(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  <option value={16}>16-bit</option>
                  <option value={24}>24-bit</option>
                  <option value={32}>32-bit</option>
                </select>
              </div>
            </div>
            <div className="flex flex-wrap gap-4 pt-1 text-slate-300">
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={nlaEnabled} onChange={(e) => setNlaEnabled(e.target.checked)} />
                Require NLA
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={clipboardEnabled} onChange={(e) => setClipboardEnabled(e.target.checked)} />
                Clipboard sharing
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={fileTransferEnabled} onChange={(e) => setFileTransferEnabled(e.target.checked)} />
                File transfer
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={isFavorite} onChange={(e) => setIsFavorite(e.target.checked)} />
                Favourite
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 text-white font-medium">
                {editing ? "Save Changes" : "Create Profile"}
              </button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Delete RDP Profile</h3>
            <p className="text-slate-400">
              Delete <span className="text-white font-semibold">{deleteTarget.name}</span> and its encrypted password?
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button
                onClick={async () => {
                  await remoteApiFetch(`/api/rdp/profiles/${deleteTarget.id}`, { method: "DELETE" });
                  setDeleteTarget(null);
                  await onRefresh();
                }}
                className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-medium"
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
