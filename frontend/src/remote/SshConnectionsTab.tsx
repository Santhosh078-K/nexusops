import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Cable,
  CheckCircle2,
  Copy,
  FolderOpen,
  KeyRound,
  LoaderCircle,
  Lock,
  Pencil,
  Plus,
  Search,
  ShieldAlert,
  ShieldCheck,
  Star,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import {
  formatRelativeTime,
  remoteApiFetch,
  type LinuxHost,
  type SshProfile,
} from "./types";

interface SshConnectionsTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  createTrigger?: number;
  onRefresh: () => Promise<void>;
  onOpenTerminal: (opts: {
    hostId: number;
    profileId?: number | null;
    label: string;
    hostname: string;
    sshUsername: string;
    sshPort: number;
    fontSize?: number;
  }) => void;
  onOpenSftp: (opts: { hostId: number; profileId?: number | null }) => void;
}

export function SshConnectionsTab({
  hosts,
  profiles,
  createTrigger = 0,
  onRefresh,
  onOpenTerminal,
  onOpenSftp,
}: SshConnectionsTabProps) {
  const [search, setSearch] = useState("");
  const [viewMode, setViewMode] = useState<"all" | "favorites" | "recent">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [showHostKeys, setShowHostKeys] = useState(
    hosts.some((h) => !h.fingerprint_verified)
  );

  // Add / Edit Profile Modal
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [editingProfile, setEditingProfile] = useState<SshProfile | null>(null);
  const [formName, setFormName] = useState("");
  const [formHostId, setFormHostId] = useState<number>(hosts[0]?.id ?? 0);
  const [formUser, setFormUser] = useState("ansible");
  const [formPort, setFormPort] = useState(22);
  const [formAuth, setFormAuth] = useState<"ssh_key" | "password">("ssh_key");
  const [formFontSize, setFormFontSize] = useState(13);
  const [formDesc, setFormDesc] = useState("");
  const [formTags, setFormTags] = useState("");
  const [formFavorite, setFormFavorite] = useState(false);
  const [formPassword, setFormPassword] = useState("");
  const [formPrivateKey, setFormPrivateKey] = useState("");
  const [formPassphrase, setFormPassphrase] = useState("");
  const [saving, setSaving] = useState(false);

  // Out-of-band fingerprint verification modal
  const [fpHost, setFpHost] = useState<LinuxHost | null>(null);
  const [fpPort, setFpPort] = useState(22);
  const [fpPresented, setFpPresented] = useState<string | null>(null);
  const [fpExpectedInput, setFpExpectedInput] = useState("");
  const [fpConfirmed, setFpConfirmed] = useState(false);
  const [fpRotate, setFpRotate] = useState(false);
  const [fpBusy, setFpBusy] = useState(false);
  const [fpError, setFpError] = useState<string | null>(null);

  const [deleteTarget, setDeleteTarget] = useState<SshProfile | null>(null);

  const openCreateModal = (host?: LinuxHost) => {
    setEditingProfile(null);
    setFormName(host ? `${host.hostname} SSH` : "");
    setFormHostId(host?.id ?? hosts[0]?.id ?? 0);
    setFormUser("ansible");
    setFormPort(host?.fingerprint_port ?? 22);
    setFormAuth("ssh_key");
    setFormFontSize(13);
    setFormDesc("");
    setFormTags("");
    setFormFavorite(false);
    setFormPassword("");
    setFormPrivateKey("");
    setFormPassphrase("");
    setShowProfileModal(true);
  };

  useEffect(() => {
    if (createTrigger > 0 && hosts.length > 0) {
      openCreateModal();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createTrigger]);

  useEffect(() => {
    if (hosts.some((h) => !h.fingerprint_verified)) {
      setShowHostKeys(true);
    }
  }, [hosts]);

  const openEditModal = (p: SshProfile) => {
    setEditingProfile(p);
    setFormName(p.name);
    setFormHostId(p.host_id);
    setFormUser(p.ssh_username);
    setFormPort(p.ssh_port);
    setFormAuth(p.auth_method);
    setFormFontSize(p.font_size);
    setFormDesc(p.description || "");
    setFormTags(p.tags || "");
    setFormFavorite(p.is_favorite);
    setFormPassword("");
    setFormPrivateKey("");
    setFormPassphrase("");
    setShowProfileModal(true);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formHostId) {
      setNotice({ type: "err", text: "Select a Linux inventory host." });
      return;
    }
    setSaving(true);
    setNotice(null);
    try {
      const payload: Record<string, any> = {
        name: formName.trim(),
        host_id: formHostId,
        ssh_username: formUser.trim(),
        ssh_port: formPort,
        auth_method: formAuth,
        font_size: formFontSize,
        description: formDesc.trim() || null,
        tags: formTags.trim() || null,
        is_favorite: formFavorite,
      };
      if (formAuth === "password" && formPassword) payload.password = formPassword;
      if (formAuth === "ssh_key" && formPrivateKey.trim()) {
        payload.private_key = formPrivateKey.trim();
        if (formPassphrase) payload.passphrase = formPassphrase;
      }

      if (editingProfile) {
        await remoteApiFetch(`/api/terminal/profiles/${editingProfile.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Updated SSH profile "${formName.trim()}".` });
      } else {
        await remoteApiFetch("/api/terminal/profiles", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setNotice({ type: "ok", text: `Created SSH profile "${formName.trim()}".` });
      }
      setShowProfileModal(false);
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    } finally {
      setSaving(false);
    }
  };

  const handleTestProfile = async (p: SshProfile) => {
    setBusyId(`test-${p.id}`);
    setNotice(null);
    try {
      const res = await remoteApiFetch<{ connected: boolean; profile_id: number; hostname: string }>(
        `/api/terminal/profiles/${p.id}/test`,
        { method: "POST" }
      );
      setNotice({
        type: "ok",
        text: `SSH authentication and host-key verification succeeded for "${p.name}" (${res.hostname}).`,
      });
    } catch (err: any) {
      setNotice({ type: "err", text: `SSH test failed for "${p.name}": ${err.message}` });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleFav = async (p: SshProfile) => {
    try {
      await remoteApiFetch(`/api/terminal/profiles/${p.id}/favorite`, { method: "POST" });
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleDuplicate = async (p: SshProfile) => {
    setBusyId(`dup-${p.id}`);
    try {
      await remoteApiFetch(`/api/terminal/profiles/${p.id}/duplicate`, { method: "POST" });
      setNotice({ type: "ok", text: `Duplicated "${p.name}".` });
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    try {
      await remoteApiFetch(`/api/terminal/profiles/${deleteTarget.id}`, { method: "DELETE" });
      setNotice({ type: "ok", text: `Deleted SSH profile "${deleteTarget.name}".` });
      setDeleteTarget(null);
      await onRefresh();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const openFingerprintModal = (host: LinuxHost) => {
    setFpHost(host);
    setFpPort(host.fingerprint_port ?? 22);
    setFpPresented(null);
    setFpExpectedInput("");
    setFpConfirmed(false);
    setFpRotate(false);
    setFpError(null);
  };

  const inspectFingerprint = async () => {
    if (!fpHost) return;
    setFpBusy(true);
    setFpError(null);
    try {
      const res = await remoteApiFetch<{ fingerprint_sha256: string }>(
        `/api/terminal/hosts/${fpHost.id}/fingerprint/inspect?port=${fpPort}`
      );
      setFpPresented(res.fingerprint_sha256);
    } catch (err: any) {
      setFpError(err.message);
    } finally {
      setFpBusy(false);
    }
  };

  const approveFingerprint = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!fpHost) return;
    setFpBusy(true);
    setFpError(null);
    try {
      await remoteApiFetch(`/api/terminal/hosts/${fpHost.id}/fingerprint/approve`, {
        method: "POST",
        body: JSON.stringify({
          port: fpPort,
          expected_fingerprint: fpExpectedInput.trim(),
          confirmed: fpConfirmed,
          rotate: fpRotate,
        }),
      });
      setNotice({ type: "ok", text: `Verified and pinned SSH host key for ${fpHost.hostname}.` });
      setFpHost(null);
      await onRefresh();
    } catch (err: any) {
      setFpError(err.message);
    } finally {
      setFpBusy(false);
    }
  };

  const filteredProfiles = useMemo(() => {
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
          p.ssh_username.toLowerCase().includes(q) ||
          (p.tags || "").toLowerCase().includes(q)
      );
    }
    return list;
  }, [profiles, search, viewMode]);

  const unverifiedCount = hosts.filter((h) => !h.fingerprint_verified).length;

  return (
    <div className="space-y-4">
      {notice && (
        <div
          className={`flex items-center justify-between gap-2 px-4 py-2.5 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : "bg-rose-500/10 border-rose-500/30 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.type === "ok" ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
            {notice.text}
          </span>
          <button onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
            <X size={14} />
          </button>
        </div>
      )}

      {/* Search, Filter & Primary Add */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-[260px]">
          <div className="relative flex-1 max-w-sm">
            <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-nx-subtle-text" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name, host, IP, user, tag..."
              className="w-full pl-9 pr-3 py-2 text-xs rounded-lg bg-nx-surface border border-nx text-nx-text placeholder:text-nx-subtle-text focus:outline-none focus:border-blue-500"
            />
          </div>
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
                className={`px-3 py-1.5 rounded-md transition-colors ${
                  viewMode === id
                    ? "bg-blue-600/20 text-blue-300 font-medium"
                    : "text-nx-muted hover:text-nx-secondary"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <button
          onClick={() => openCreateModal()}
          disabled={hosts.length === 0}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-text text-xs font-medium border border-nx"
        >
          <Plus size={14} /> Add SSH Connection
        </button>
      </div>

      {/* Clean Connection Table */}
      <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-nx-subtle text-nx-muted border-b border-nx text-[11px] uppercase tracking-wider">
              <tr>
                <th className="py-3 px-4 font-medium">Connection</th>
                <th className="py-3 px-4 font-medium">Target Host</th>
                <th className="py-3 px-4 font-medium">Authentication</th>
                <th className="py-3 px-4 font-medium">Host Key</th>
                <th className="py-3 px-4 font-medium">Last Used</th>
                <th className="py-3 px-4 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-nx-divider">
              {filteredProfiles.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-sm text-nx-subtle-text">
                    {hosts.length === 0
                      ? "No Linux SSH hosts exist in inventory yet. Onboard a Linux host first."
                      : "No SSH connections match this filter."}
                  </td>
                </tr>
              ) : (
                filteredProfiles.map((p) => {
                  const hasCred =
                    p.auth_method === "password" ? p.has_password : p.has_private_key;
                  return (
                    <tr key={p.id} className="hover:bg-nx-chip transition-colors">
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-2.5">
                          <button
                            onClick={() => handleToggleFav(p)}
                            title={p.is_favorite ? "Remove from favourites" : "Add to favourites"}
                            className={
                              p.is_favorite
                                ? "text-amber-400"
                                : "text-slate-600 hover:text-amber-400"
                            }
                          >
                            <Star size={15} fill={p.is_favorite ? "currentColor" : "none"} />
                          </button>
                          <div>
                            <div className="text-[13px] font-semibold text-nx-text">{p.name}</div>
                            {p.tags && <div className="text-[11px] text-nx-muted">{p.tags}</div>}
                          </div>
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="text-nx-secondary font-medium">
                          {p.hostname || `host#${p.host_id}`}
                        </div>
                        <div className="text-[11px] text-nx-muted font-mono">
                          {p.ssh_username}@{p.ip_address || "—"}:{p.ssh_port}
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex items-center gap-1.5 text-nx-secondary">
                            {p.auth_method === "ssh_key" ? (
                              <KeyRound size={13} className="text-blue-700 dark:text-blue-400" />
                            ) : (
                              <Lock size={13} className="text-nx-muted" />
                            )}
                            {p.auth_method === "ssh_key" ? "SSH Key" : "Password"}
                          </span>
                          <span
                            className={`text-[11px] font-medium ${
                              hasCred ? "text-emerald-400" : "text-amber-400"
                            }`}
                          >
                            {hasCred ? "• Saved" : "• Missing"}
                          </span>
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        {p.fingerprint_verified ? (
                          <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400 font-medium">
                            <ShieldCheck size={14} /> Verified
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 text-amber-700 dark:text-amber-400 font-medium">
                            <ShieldAlert size={14} /> Unverified
                          </span>
                        )}
                      </td>
                      <td className="py-3.5 px-4 text-nx-muted">
                        {formatRelativeTime(p.last_connected_at)}
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() =>
                              onOpenTerminal({
                                hostId: p.host_id,
                                profileId: p.id,
                                label: p.name,
                                hostname: p.hostname || `host#${p.host_id}`,
                                sshUsername: p.ssh_username,
                                sshPort: p.ssh_port,
                                fontSize: p.font_size,
                              })
                            }
                            disabled={!p.fingerprint_verified}
                            title={
                              p.fingerprint_verified
                                ? "Open SSH Terminal"
                                : "Verify host key before connecting"
                            }
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
                          >
                            <Terminal size={13} /> Connect
                          </button>
                          <button
                            onClick={() => onOpenSftp({ hostId: p.host_id, profileId: p.id })}
                            disabled={!p.fingerprint_verified}
                            title="Open SFTP Files"
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-secondary"
                          >
                            <FolderOpen size={13} /> SFTP
                          </button>
                          <button
                            onClick={() => handleTestProfile(p)}
                            disabled={busyId === `test-${p.id}` || !p.fingerprint_verified}
                            title="Test real SSH authentication"
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-emerald-700 dark:text-emerald-400"
                          >
                            {busyId === `test-${p.id}` ? (
                              <LoaderCircle size={14} className="animate-spin" />
                            ) : (
                              <Cable size={14} />
                            )}
                          </button>
                          <button
                            onClick={() => openEditModal(p)}
                            title="Edit connection"
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                          >
                            <Pencil size={14} />
                          </button>
                          <button
                            onClick={() => handleDuplicate(p)}
                            disabled={busyId === `dup-${p.id}`}
                            title="Duplicate connection"
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                          >
                            <Copy size={14} />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(p)}
                            title="Delete connection"
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Collapsible Host Key Verification Section */}
      <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
        <button
          onClick={() => setShowHostKeys((v) => !v)}
          className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-nx-chip transition-colors"
        >
          <div className="flex items-center gap-2.5">
            <ShieldCheck
              size={16}
              className={unverifiedCount > 0 ? "text-amber-400" : "text-emerald-400"}
            />
            <span className="text-sm font-semibold text-nx-text">
              SSH Host-Key Verification
            </span>
            <span
              className={`text-xs px-2 py-0.5 rounded-full ${
                unverifiedCount > 0
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-emerald-500/15 text-emerald-300"
              }`}
            >
              {unverifiedCount > 0 ? `${unverifiedCount} unverified` : `All ${hosts.length} verified`}
            </span>
          </div>
          <span className="text-xs text-nx-muted">{showHostKeys ? "Hide" : "Manage"}</span>
        </button>

        {showHostKeys && (
          <div className="border-t border-nx divide-y divide-nx-divider">
            {hosts.length === 0 ? (
              <div className="p-6 text-center text-xs text-nx-subtle-text">
                No Linux SSH inventory hosts found.
              </div>
            ) : (
              hosts.map((h) => (
                <div
                  key={h.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-nx-text">{h.hostname}</span>
                      <span className="font-mono text-nx-muted">{h.ip_address}</span>
                      {h.fingerprint_verified ? (
                        <span className="text-emerald-700 dark:text-emerald-400 text-[11px] font-medium">Pinned</span>
                      ) : (
                        <span className="text-amber-700 dark:text-amber-400 text-[11px] font-medium">Unverified</span>
                      )}
                    </div>
                    {h.fingerprint_sha256 && (
                      <div className="font-mono text-[11px] text-nx-subtle-text break-all">
                        {h.fingerprint_sha256}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => openFingerprintModal(h)}
                      className="px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary border border-nx"
                    >
                      {h.fingerprint_verified ? "Rotate Key" : "Verify Host Key"}
                    </button>
                    <button
                      onClick={() => openCreateModal(h)}
                      className="px-3 py-1.5 rounded-lg bg-blue-600/20 hover:bg-blue-600/30 text-blue-700 dark:text-blue-300"
                    >
                      Create Profile
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      {/* Add / Edit SSH Profile Modal */}
      {showProfileModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSaveProfile}
            className="w-full max-w-lg bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 text-xs my-8"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-nx-text">
                {editingProfile ? "Edit SSH Connection" : "New SSH Connection"}
              </h3>
              <button
                type="button"
                onClick={() => setShowProfileModal(false)}
                className="text-nx-muted hover:text-nx-text"
              >
                <X size={18} />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">Connection Name</label>
                <input
                  required
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  placeholder="e.g. prod-web-01"
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text focus:outline-none focus:border-blue-500"
                />
              </div>

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Inventory Host</label>
                <select
                  required
                  value={formHostId}
                  onChange={(e) => setFormHostId(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  {hosts.map((h) => (
                    <option key={h.id} value={h.id}>
                      {h.hostname} ({h.ip_address})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2">
                  <label className="block text-nx-secondary mb-1 font-medium">SSH User</label>
                  <input
                    required
                    value={formUser}
                    onChange={(e) => setFormUser(e.target.value)}
                    placeholder="ansible"
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                  />
                </div>
                <div>
                  <label className="block text-nx-secondary mb-1 font-medium">Port</label>
                  <input
                    required
                    type="number"
                    min={1}
                    max={65535}
                    value={formPort}
                    onChange={(e) => setFormPort(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                  />
                </div>
              </div>

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Auth Method</label>
                <select
                  value={formAuth}
                  onChange={(e) => setFormAuth(e.target.value as "ssh_key" | "password")}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="ssh_key">Private Key (PEM / OpenSSH)</option>
                  <option value="password">Password</option>
                </select>
              </div>

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Font Size</label>
                <input
                  type="number"
                  min={10}
                  max={24}
                  value={formFontSize}
                  onChange={(e) => setFormFontSize(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>

              {formAuth === "password" ? (
                <div className="sm:col-span-2">
                  <label className="block text-nx-secondary mb-1 font-medium">
                    Password{" "}
                    {editingProfile?.has_password && (
                      <span className="text-emerald-700 dark:text-emerald-400 font-normal">(saved — leave blank to keep)</span>
                    )}
                  </label>
                  <input
                    type="password"
                    required={!editingProfile?.has_password}
                    value={formPassword}
                    onChange={(e) => setFormPassword(e.target.value)}
                    placeholder="Encrypted at rest via MultiFernet"
                    className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                  />
                </div>
              ) : (
                <>
                  <div className="sm:col-span-2">
                    <label className="block text-nx-secondary mb-1 font-medium">
                      Private Key (PEM / OpenSSH){" "}
                      {editingProfile?.has_private_key && (
                        <span className="text-emerald-700 dark:text-emerald-400 font-normal">(saved — leave blank to keep)</span>
                      )}
                    </label>
                    <textarea
                      rows={4}
                      required={!editingProfile?.has_private_key}
                      value={formPrivateKey}
                      onChange={(e) => setFormPrivateKey(e.target.value)}
                      placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                      className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text font-mono text-[11px]"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-nx-secondary mb-1 font-medium">
                      Passphrase (optional)
                    </label>
                    <input
                      type="password"
                      value={formPassphrase}
                      onChange={(e) => setFormPassphrase(e.target.value)}
                      placeholder={
                        editingProfile?.has_passphrase
                          ? "Saved — leave blank to keep"
                          : "Leave blank if key is unencrypted"
                      }
                      className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Tags</label>
                <input
                  value={formTags}
                  onChange={(e) => setFormTags(e.target.value)}
                  placeholder="prod, web, ubuntu"
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>

              <div className="flex items-end pb-2">
                <label className="inline-flex items-center gap-2 text-nx-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    checked={formFavorite}
                    onChange={(e) => setFormFavorite(e.target.checked)}
                  />
                  Mark as favourite
                </label>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-nx">
              <button
                type="button"
                onClick={() => setShowProfileModal(false)}
                className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary hover:bg-nx-hover"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold"
              >
                {saving && <LoaderCircle size={14} className="animate-spin" />}
                {editingProfile ? "Save Changes" : "Create Connection"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Out-of-band Host Fingerprint Verification Modal */}
      {fpHost && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <form
            onSubmit={approveFingerprint}
            className="w-full max-w-lg bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 text-xs"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-nx-text">
                Verify SSH Host Key — {fpHost.hostname}
              </h3>
              <button type="button" onClick={() => setFpHost(null)} className="text-nx-muted hover:text-nx-text">
                <X size={18} />
              </button>
            </div>

            <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 space-y-1">
              <div className="font-semibold flex items-center gap-1.5">
                <AlertTriangle size={14} /> Out-of-Band Verification Required
              </div>
              <p>
                Confirm this host&apos;s SHA-256 fingerprint via console (
                <code className="font-mono">ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code>)
                before entering it below.
              </p>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <label className="block text-nx-muted mb-1">Host IP</label>
                <div className="px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-secondary font-mono">
                  {fpHost.ip_address}
                </div>
              </div>
              <div>
                <label className="block text-nx-muted mb-1">Port</label>
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={fpPort}
                  onChange={(e) => setFpPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
            </div>

            {fpHost.fingerprint_sha256 && (
              <div>
                <div className="text-nx-muted mb-1">Currently Pinned</div>
                <div className="px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-emerald-700 dark:text-emerald-300 font-mono break-all">
                  {fpHost.fingerprint_sha256}
                </div>
              </div>
            )}

            <div className="space-y-2">
              <button
                type="button"
                onClick={inspectFingerprint}
                disabled={fpBusy}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary border border-nx"
              >
                {fpBusy && <LoaderCircle size={13} className="animate-spin" />}
                Inspect Presented Key
              </button>
              {fpPresented && (
                <div className="px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-secondary font-mono break-all">
                  Presented: {fpPresented}
                </div>
              )}
            </div>

            <div>
              <label className="block text-nx-secondary mb-1 font-medium">
                Trusted SHA-256 Fingerprint
              </label>
              <input
                required
                value={fpExpectedInput}
                onChange={(e) => setFpExpectedInput(e.target.value)}
                placeholder="SHA256:..."
                className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text font-mono"
              />
            </div>

            {fpHost.fingerprint_verified && (
              <label className="flex items-start gap-2 text-amber-800 dark:text-amber-200 cursor-pointer">
                <input type="checkbox" checked={fpRotate} onChange={(e) => setFpRotate(e.target.checked)} className="mt-0.5" />
                <span>Explicitly rotate existing pinned host key</span>
              </label>
            )}

            <label className="flex items-start gap-2 text-nx-secondary cursor-pointer">
              <input type="checkbox" required checked={fpConfirmed} onChange={(e) => setFpConfirmed(e.target.checked)} className="mt-0.5" />
              <span>I independently verified this SHA-256 fingerprint out-of-band.</span>
            </label>

            {fpError && (
              <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300">
                {fpError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2 border-t border-nx">
              <button type="button" onClick={() => setFpHost(null)} className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary">
                Cancel
              </button>
              <button
                type="submit"
                disabled={fpBusy || !fpConfirmed || !fpExpectedInput.trim()}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-semibold"
              >
                Approve &amp; Pin Key
              </button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-4 text-xs">
            <h3 className="text-base font-bold text-nx-text">Delete SSH Connection</h3>
            <p className="text-nx-muted text-sm">
              Delete <span className="text-nx-text font-semibold">{deleteTarget.name}</span> and its stored encrypted credentials?
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">
                Cancel
              </button>
              <button onClick={handleDelete} className="px-3.5 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-semibold">
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
