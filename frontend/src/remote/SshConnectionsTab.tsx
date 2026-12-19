import React, { useMemo, useState } from "react";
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
  RefreshCw,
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
  onRefresh,
  onOpenTerminal,
  onOpenSftp,
}: SshConnectionsTabProps) {
  const [search, setSearch] = useState("");
  const [viewMode, setViewMode] = useState<"all" | "favorites" | "recent">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);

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

  // Delete confirmation modal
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
      if (formAuth === "password" && formPassword) {
        payload.password = formPassword;
      }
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
        text: `SSH authentication succeeded for "${p.name}" (${res.hostname}).`,
      });
    } catch (err: any) {
      setNotice({ type: "err", text: `Test failed for "${p.name}": ${err.message}` });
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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-white">SSH Client Manager</h2>
          <p className="text-xs text-slate-400">
            Saved SSH profiles with encrypted credentials, fail-closed auth, and pinned SHA-256 host keys.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => openCreateModal()}
            disabled={hosts.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-medium transition-colors"
          >
            <Plus size={14} /> Add SSH Profile
          </button>
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs border border-slate-700"
          >
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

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
          <button onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
            <X size={13} />
          </button>
        </div>
      )}

      {/* Search & Filter */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-lg bg-[#0b1324] border border-slate-800 p-0.5 text-xs">
          {(
            [
              ["all", "All Profiles"],
              ["favorites", "Favourites"],
              ["recent", "Recent"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              onClick={() => setViewMode(id)}
              className={`px-3 py-1 rounded-md transition-colors ${
                viewMode === id
                  ? "bg-blue-600/25 text-blue-300 font-medium"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, host, IP, user, tag..."
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg bg-[#0b1324] border border-slate-800 text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500"
          />
        </div>
      </div>

      {/* Saved SSH Profiles Table */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#070d19] text-slate-400 uppercase text-[10px] tracking-wider border-b border-slate-800">
              <tr>
                <th className="py-2.5 px-3">Profile</th>
                <th className="py-2.5 px-3">Host</th>
                <th className="py-2.5 px-3">Account</th>
                <th className="py-2.5 px-3">Auth / Security</th>
                <th className="py-2.5 px-3">Last Connected</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {filteredProfiles.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-10 text-center text-slate-500">
                    No saved SSH profiles match this filter. Click{" "}
                    <span className="text-slate-300 font-medium">Add SSH Profile</span> to create one.
                  </td>
                </tr>
              ) : (
                filteredProfiles.map((p) => {
                  const hasCred =
                    p.auth_method === "password" ? p.has_password : p.has_private_key;
                  return (
                    <tr key={p.id} className="hover:bg-slate-800/25 transition-colors">
                      <td className="py-3 px-3">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => handleToggleFav(p)}
                            title={p.is_favorite ? "Remove from favourites" : "Add to favourites"}
                            className={
                              p.is_favorite
                                ? "text-amber-400"
                                : "text-slate-600 hover:text-amber-400"
                            }
                          >
                            <Star size={14} fill={p.is_favorite ? "currentColor" : "none"} />
                          </button>
                          <div>
                            <div className="font-semibold text-white">{p.name}</div>
                            {p.tags && (
                              <div className="text-[10px] text-slate-400 mt-0.5">{p.tags}</div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        <div className="text-slate-200 font-medium">
                          {p.hostname || `host#${p.host_id}`}
                        </div>
                        <div className="text-[11px] text-slate-500">{p.ip_address || "—"}</div>
                      </td>
                      <td className="py-3 px-3 font-mono text-[11px] text-slate-300">
                        {p.ssh_username}:{p.ssh_port}
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px]">
                            {p.auth_method === "ssh_key" ? (
                              <KeyRound size={11} />
                            ) : (
                              <Lock size={11} />
                            )}
                            {p.auth_method === "ssh_key" ? "SSH Key" : "Password"}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                              hasCred
                                ? "bg-emerald-500/15 text-emerald-300"
                                : "bg-amber-500/15 text-amber-300"
                            }`}
                          >
                            {hasCred ? "Creds saved" : "No creds"}
                          </span>
                          {p.fingerprint_verified ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-500/15 text-blue-300 text-[10px]">
                              <ShieldCheck size={11} /> Key pinned
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 text-[10px]">
                              <ShieldAlert size={11} /> Unverified
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-3 text-slate-400">
                        {formatRelativeTime(p.last_connected_at)}
                      </td>
                      <td className="py-3 px-3">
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
                                : "Verify host fingerprint first"
                            }
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium text-[11px]"
                          >
                            <Terminal size={12} /> Connect
                          </button>
                          <button
                            onClick={() => onOpenSftp({ hostId: p.host_id, profileId: p.id })}
                            disabled={!p.fingerprint_verified}
                            title="Open SFTP File Manager"
                            className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-300"
                          >
                            <FolderOpen size={13} />
                          </button>
                          <button
                            onClick={() => handleTestProfile(p)}
                            disabled={busyId === `test-${p.id}` || !p.fingerprint_verified}
                            title="Test real SSH authentication"
                            className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-emerald-400"
                          >
                            {busyId === `test-${p.id}` ? (
                              <LoaderCircle size={13} className="animate-spin" />
                            ) : (
                              <Cable size={13} />
                            )}
                          </button>
                          <button
                            onClick={() => openEditModal(p)}
                            title="Edit profile"
                            className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-300"
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            onClick={() => handleDuplicate(p)}
                            disabled={busyId === `dup-${p.id}`}
                            title="Duplicate profile"
                            className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-300"
                          >
                            <Copy size={13} />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(p)}
                            title="Delete profile"
                            className="p-1.5 rounded-md bg-slate-800 hover:bg-rose-500/20 text-rose-400"
                          >
                            <Trash2 size={13} />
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

      {/* Inventory Linux Hosts & Host Key Verification */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-xs font-semibold text-white uppercase tracking-wider">
              Linux Inventory Hosts — SSH Host-Key Trust
            </h3>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Unknown or changed SSH host keys are rejected until verified out-of-band by an administrator.
            </p>
          </div>
          <span className="text-[11px] text-slate-500">{hosts.length} hosts</span>
        </div>

        {hosts.length === 0 ? (
          <div className="text-xs text-slate-500 py-4 text-center">
            No Linux SSH hosts found in inventory. Onboard a Linux host first.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2.5">
            {hosts.map((h) => (
              <div
                key={h.id}
                className="p-3 rounded-lg bg-[#070d19] border border-slate-800/80 flex flex-col gap-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold text-white">{h.hostname}</div>
                    <div className="text-[11px] text-slate-400">
                      {h.ip_address} • {h.operating_system || "Linux"}
                    </div>
                  </div>
                  {h.fingerprint_verified ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 text-[10px] shrink-0">
                      <ShieldCheck size={11} /> Verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[10px] shrink-0">
                      <ShieldAlert size={11} /> Unverified
                    </span>
                  )}
                </div>
                {h.fingerprint_sha256 && (
                  <div className="font-mono text-[10px] text-slate-500 truncate" title={h.fingerprint_sha256}>
                    {h.fingerprint_sha256}
                  </div>
                )}
                <div className="flex items-center gap-2 pt-1">
                  <button
                    onClick={() => openFingerprintModal(h)}
                    className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] border border-slate-700"
                  >
                    {h.fingerprint_verified ? "Rotate / Verify Key" : "Verify Host Key"}
                  </button>
                  <button
                    onClick={() => openCreateModal(h)}
                    className="px-2.5 py-1 rounded bg-blue-600/20 hover:bg-blue-600/30 text-blue-300 text-[11px]"
                  >
                    New Profile
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add / Edit SSH Profile Modal */}
      {showProfileModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSaveProfile}
            className="w-full max-w-lg bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-3 text-xs my-8"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-white">
                {editingProfile ? "Edit SSH Connection Profile" : "Add SSH Connection Profile"}
              </h3>
              <button
                type="button"
                onClick={() => setShowProfileModal(false)}
                className="text-slate-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="sm:col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">Profile Name</label>
                <input
                  required
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  placeholder="e.g. prod-web-01 admin"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Inventory Host</label>
                <select
                  required
                  value={formHostId}
                  onChange={(e) => setFormHostId(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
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
                  <label className="block text-[11px] text-slate-400 mb-1">SSH Username</label>
                  <input
                    required
                    value={formUser}
                    onChange={(e) => setFormUser(e.target.value)}
                    placeholder="ansible"
                    className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Port</label>
                  <input
                    required
                    type="number"
                    min={1}
                    max={65535}
                    value={formPort}
                    onChange={(e) => setFormPort(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Authentication Method</label>
                <select
                  value={formAuth}
                  onChange={(e) => setFormAuth(e.target.value as "ssh_key" | "password")}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  <option value="ssh_key">Private Key (PEM / OpenSSH)</option>
                  <option value="password">Password</option>
                </select>
              </div>

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Terminal Font Size</label>
                <input
                  type="number"
                  min={10}
                  max={24}
                  value={formFontSize}
                  onChange={(e) => setFormFontSize(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>

              {formAuth === "password" ? (
                <div className="sm:col-span-2">
                  <label className="block text-[11px] text-slate-400 mb-1">
                    SSH Password{" "}
                    {editingProfile?.has_password && (
                      <span className="text-emerald-400">(saved — leave blank to keep)</span>
                    )}
                  </label>
                  <input
                    type="password"
                    required={!editingProfile?.has_password}
                    value={formPassword}
                    onChange={(e) => setFormPassword(e.target.value)}
                    placeholder="Encrypted at rest via MultiFernet"
                    className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                  />
                </div>
              ) : (
                <>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] text-slate-400 mb-1">
                      Private Key (PEM / OpenSSH){" "}
                      {editingProfile?.has_private_key && (
                        <span className="text-emerald-400">(saved — leave blank to keep)</span>
                      )}
                    </label>
                    <textarea
                      rows={4}
                      required={!editingProfile?.has_private_key}
                      value={formPrivateKey}
                      onChange={(e) => setFormPrivateKey(e.target.value)}
                      placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                      className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white font-mono text-[11px]"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-[11px] text-slate-400 mb-1">
                      Key Passphrase (optional)
                    </label>
                    <input
                      type="password"
                      value={formPassphrase}
                      onChange={(e) => setFormPassphrase(e.target.value)}
                      placeholder={
                        editingProfile?.has_passphrase
                          ? "Saved — leave blank to keep"
                          : "Leave blank if unencrypted"
                      }
                      className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Tags</label>
                <input
                  value={formTags}
                  onChange={(e) => setFormTags(e.target.value)}
                  placeholder="prod, web, ubuntu"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>

              <div className="flex items-end pb-2">
                <label className="inline-flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={formFavorite}
                    onChange={(e) => setFormFavorite(e.target.checked)}
                    className="rounded border-slate-700"
                  />
                  Mark as favourite
                </label>
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">Description</label>
                <input
                  value={formDesc}
                  onChange={(e) => setFormDesc(e.target.value)}
                  placeholder="Optional note for this connection profile"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
            </div>

            <div className="text-[10px] text-slate-500">
              Credentials are write-only, encrypted at rest, and never returned by APIs. Missing or invalid
              credentials fail closed with no fallback key.
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowProfileModal(false)}
                className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
              >
                {saving && <LoaderCircle size={13} className="animate-spin" />}
                {editingProfile ? "Save Changes" : "Create Profile"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Out-of-band Host Fingerprint Verification Modal */}
      {fpHost && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form
            onSubmit={approveFingerprint}
            className="w-full max-w-lg bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-4 text-xs"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-white">
                Verify SSH Host Key — {fpHost.hostname}
              </h3>
              <button
                type="button"
                onClick={() => setFpHost(null)}
                className="text-slate-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 text-[11px] space-y-1">
              <div className="font-semibold flex items-center gap-1.5">
                <AlertTriangle size={13} /> Independent Verification Required
              </div>
              <p>
                Verify the SHA-256 fingerprint out-of-band (for example on the server console with{" "}
                <code className="font-mono">ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code>) before
                typing/pasting it below. Do not trust an unverified network response blindly.
              </p>
            </div>

            <div className="grid grid-cols-3 gap-2 items-end">
              <div className="col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">Host IP</label>
                <div className="px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-slate-300 font-mono">
                  {fpHost.ip_address}
                </div>
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">SSH Port</label>
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={fpPort}
                  onChange={(e) => setFpPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
            </div>

            {fpHost.fingerprint_sha256 && (
              <div>
                <div className="text-[11px] text-slate-400 mb-1">Currently Approved Fingerprint</div>
                <div className="px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-emerald-300 font-mono text-[11px] break-all">
                  {fpHost.fingerprint_sha256}
                </div>
              </div>
            )}

            <div className="space-y-1.5">
              <button
                type="button"
                onClick={inspectFingerprint}
                disabled={fpBusy}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
              >
                {fpBusy && <LoaderCircle size={13} className="animate-spin" />}
                Inspect Presented Key (For Comparison)
              </button>
              {fpPresented && (
                <div className="px-3 py-2 rounded-lg bg-slate-900 border border-slate-700 text-slate-200 font-mono text-[11px] break-all">
                  Presented: {fpPresented}
                </div>
              )}
            </div>

            <div>
              <label className="block text-[11px] text-slate-400 mb-1">
                Expected Trusted SHA-256 Fingerprint (paste independently verified value)
              </label>
              <input
                required
                value={fpExpectedInput}
                onChange={(e) => setFpExpectedInput(e.target.value)}
                placeholder="SHA256:..."
                className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white font-mono text-[11px]"
              />
            </div>

            {fpHost.fingerprint_verified && (
              <label className="flex items-start gap-2 text-amber-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={fpRotate}
                  onChange={(e) => setFpRotate(e.target.checked)}
                  className="mt-0.5"
                />
                <span>Explicitly rotate existing pinned host key (required if the key changed)</span>
              </label>
            )}

            <label className="flex items-start gap-2 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                required
                checked={fpConfirmed}
                onChange={(e) => setFpConfirmed(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                I independently verified this host&apos;s SHA-256 fingerprint out-of-band and approve pinning it.
              </span>
            </label>

            {fpError && (
              <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-[11px]">
                {fpError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setFpHost(null)}
                className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={fpBusy || !fpConfirmed || !fpExpectedInput.trim()}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
              >
                Approve &amp; Pin Key
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Delete SSH Profile</h3>
            <p className="text-slate-400">
              Permanently delete <span className="text-white font-semibold">{deleteTarget.name}</span> and its
              stored encrypted credentials?
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setDeleteTarget(null)}
                className="px-3.5 py-1.5 rounded-lg bg-slate-800 text-slate-300"
              >
                Cancel
              </button>
              <button
                onClick={handleDelete}
                className="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-medium"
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
