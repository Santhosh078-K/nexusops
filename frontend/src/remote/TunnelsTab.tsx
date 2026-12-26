import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  LoaderCircle,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Shield,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  formatRelativeTime,
  remoteApiFetch,
  type ActiveTunnel,
  type LinuxHost,
  type SshProfile,
  type TunnelProfile,
} from "./types";
import { runConfirmedDelete } from "./deleteDialog";

interface TunnelsTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  createTrigger?: number;
  onActiveCountChange: (count: number) => void;
}

const TUNNEL_HELP: Record<"local" | "remote" | "dynamic", string> = {
  local:
    "Forwards a loopback port on the NexusOps control node through SSH to a destination reachable from the remote host (ssh -L).",
  remote:
    "Listens on a loopback port on the remote SSH host and forwards traffic back to a destination reachable from the control node (ssh -R).",
  dynamic:
    "Starts a loopback SOCKS5 proxy on the NexusOps control node that routes client connections through the SSH host (ssh -D).",
};

export function TunnelsTab({
  hosts,
  profiles,
  createTrigger = 0,
  onActiveCountChange,
}: TunnelsTabProps) {
  const verifiedHosts = hosts.filter((h) => h.fingerprint_verified);
  const [tunnelProfiles, setTunnelProfiles] = useState<TunnelProfile[]>([]);
  const [activeTunnels, setActiveTunnels] = useState<ActiveTunnel[]>([]);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState<TunnelProfile | null>(null);
  const [name, setName] = useState("");
  const [hostId, setHostId] = useState<number>(verifiedHosts[0]?.id ?? hosts[0]?.id ?? 0);
  const [profileId, setProfileId] = useState<string>("");
  const [sshUser, setSshUser] = useState("ansible");
  const [sshPort, setSshPort] = useState(22);
  const [tunnelType, setTunnelType] = useState<"local" | "remote" | "dynamic">("local");
  const [bindAddress, setBindAddress] = useState<"127.0.0.1" | "localhost">("127.0.0.1");
  const [listenPort, setListenPort] = useState(15432);
  const [targetHost, setTargetHost] = useState("127.0.0.1");
  const [targetPort, setTargetPort] = useState(5432);
  const [deleteTarget, setDeleteTarget] = useState<TunnelProfile | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const deletingRef = useRef(false);

  const loadAll = useCallback(async () => {
    try {
      const [tp, act] = await Promise.all([
        remoteApiFetch<TunnelProfile[]>("/api/terminal/tunnels/profiles"),
        remoteApiFetch<ActiveTunnel[]>("/api/terminal/tunnels"),
      ]);
      setTunnelProfiles(tp);
      setActiveTunnels(act);
      onActiveCountChange(act.length);
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  }, [onActiveCountChange]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const openCreate = () => {
    setEditing(null);
    setName("");
    setHostId(verifiedHosts[0]?.id ?? hosts[0]?.id ?? 0);
    setProfileId("");
    setSshUser("ansible");
    setSshPort(22);
    setTunnelType("local");
    setBindAddress("127.0.0.1");
    setListenPort(15432);
    setTargetHost("127.0.0.1");
    setTargetPort(5432);
    setShowModal(true);
  };

  useEffect(() => {
    if (createTrigger > 0 && hosts.length > 0) {
      openCreate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createTrigger]);

  const openEdit = (tp: TunnelProfile) => {
    setEditing(tp);
    setName(tp.name);
    setHostId(tp.host_id);
    setProfileId(tp.profile_id ? String(tp.profile_id) : "");
    setSshUser(tp.ssh_username);
    setSshPort(tp.ssh_port);
    setTunnelType(tp.tunnel_type);
    setBindAddress(tp.bind_address === "localhost" ? "localhost" : "127.0.0.1");
    setListenPort(tp.listen_port);
    setTargetHost(tp.target_host || "127.0.0.1");
    setTargetPort(tp.target_port || 5432);
    setShowModal(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    const body = {
      name: name.trim(),
      host_id: hostId,
      profile_id: profileId ? Number(profileId) : null,
      ssh_username: sshUser.trim(),
      ssh_port: sshPort,
      tunnel_type: tunnelType,
      bind_address: bindAddress,
      listen_port: listenPort,
      target_host: tunnelType === "dynamic" ? null : targetHost.trim(),
      target_port: tunnelType === "dynamic" ? null : targetPort,
    };
    try {
      if (editing) {
        await remoteApiFetch(`/api/terminal/tunnels/profiles/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(body),
        });
        setNotice({ type: "ok", text: `Updated tunnel "${name.trim()}".` });
      } else {
        await remoteApiFetch("/api/terminal/tunnels/profiles", {
          method: "POST",
          body: JSON.stringify(body),
        });
        setNotice({ type: "ok", text: `Saved tunnel "${name.trim()}".` });
      }
      setShowModal(false);
      await loadAll();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleStart = async (tp: TunnelProfile) => {
    setBusyId(`start-${tp.id}`);
    setNotice(null);
    try {
      await remoteApiFetch(`/api/terminal/tunnels/profiles/${tp.id}/start`, { method: "POST" });
      setNotice({ type: "ok", text: `Tunnel "${tp.name}" is now listening on ${tp.bind_address}:${tp.listen_port}.` });
      await loadAll();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
      await loadAll();
    } finally {
      setBusyId(null);
    }
  };

  const handleStopProfile = async (tp: TunnelProfile) => {
    setBusyId(`stop-${tp.id}`);
    try {
      await remoteApiFetch(`/api/terminal/tunnels/profiles/${tp.id}/stop`, { method: "POST" });
      setNotice({ type: "ok", text: `Stopped tunnel "${tp.name}".` });
      await loadAll();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    } finally {
      setBusyId(null);
    }
  };

  const hostProfiles = profiles.filter((p) => p.host_id === hostId);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-xs text-nx-muted">
          <Shield size={14} className="text-emerald-700 dark:text-emerald-400" />
          All listeners bind strictly to loopback (<span className="font-mono text-nx-secondary">127.0.0.1</span> /{" "}
          <span className="font-mono text-nx-secondary">localhost</span>).
        </div>
        <div className="flex gap-2">
          <button
            onClick={openCreate}
            disabled={hosts.length === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-text text-xs font-medium border border-nx"
          >
            <Plus size={14} /> Add Tunnel
          </button>
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-nx-surface hover:bg-nx-chip text-nx-secondary text-xs border border-nx"
          >
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 px-4 py-2.5 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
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

      <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-nx-subtle text-nx-muted uppercase text-[11px] border-b border-nx">
              <tr>
                <th className="py-3 px-4 font-medium">Tunnel</th>
                <th className="py-3 px-4 font-medium">Type</th>
                <th className="py-3 px-4 font-medium">Forwarding Path</th>
                <th className="py-3 px-4 font-medium">SSH Jump Host</th>
                <th className="py-3 px-4 font-medium">Status</th>
                <th className="py-3 px-4 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-nx-divider">
              {tunnelProfiles.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-sm text-nx-subtle-text">
                    No SSH tunnel profiles configured yet. Click Add Tunnel to create one.
                  </td>
                </tr>
              ) : (
                tunnelProfiles.map((tp) => {
                  const isRunning = activeTunnels.some((a) => a.tunnel_profile_id === tp.id);
                  const typeLabel =
                    tp.tunnel_type === "local"
                      ? "Local (-L)"
                      : tp.tunnel_type === "remote"
                      ? "Remote (-R)"
                      : "Dynamic (-D)";
                  return (
                    <tr key={tp.id} className="hover:bg-nx-chip">
                      <td className="py-3.5 px-4">
                        <div className="text-[13px] font-semibold text-nx-text">{tp.name}</div>
                        <div className="text-[11px] text-nx-subtle-text">
                          Last started: {formatRelativeTime(tp.last_started_at)}
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <span className="px-2 py-0.5 rounded bg-nx-chip text-blue-700 dark:text-blue-300 font-medium text-[11px]">
                          {typeLabel}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 font-mono text-nx-secondary">
                        <span className="inline-flex items-center gap-1.5">
                          {tp.bind_address}:{tp.listen_port}
                          <ArrowRight size={12} className="text-nx-subtle-text" />
                          {tp.tunnel_type === "dynamic"
                            ? "SOCKS5 proxy"
                            : `${tp.target_host}:${tp.target_port}`}
                        </span>
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="text-nx-secondary">{tp.hostname || `host#${tp.host_id}`}</div>
                        <div className="text-[11px] font-mono text-nx-muted">
                          {tp.ssh_username}:{tp.ssh_port}
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <span
                          className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-medium ${
                            isRunning
                              ? "bg-emerald-500/15 text-emerald-300"
                              : tp.status === "failed"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-nx-chip text-nx-muted"
                          }`}
                        >
                          {isRunning ? "Active" : tp.status}
                        </span>
                        {!isRunning && tp.last_error && (
                          <div className="text-[11px] text-rose-700 dark:text-rose-400 mt-1 max-w-xs truncate" title={tp.last_error}>
                            {tp.last_error}
                          </div>
                        )}
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex items-center justify-end gap-1.5">
                          {isRunning ? (
                            <button
                              onClick={() => handleStopProfile(tp)}
                              disabled={busyId === `stop-${tp.id}`}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-medium"
                            >
                              <Square size={12} /> Stop
                            </button>
                          ) : (
                            <button
                              onClick={() => handleStart(tp)}
                              disabled={busyId === `start-${tp.id}`}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium"
                            >
                              {busyId === `start-${tp.id}` ? (
                                <LoaderCircle size={12} className="animate-spin" />
                              ) : (
                                <Play size={12} />
                              )}
                              Start
                            </button>
                          )}
                          <button
                            onClick={() => openEdit(tp)}
                            disabled={isRunning}
                            title={isRunning ? "Stop tunnel before editing" : "Edit tunnel"}
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-secondary"
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            onClick={() => {
                              setDeleteError(null);
                              setDeleteTarget(tp);
                            }}
                            title="Delete tunnel"
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400"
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

      {/* Add / Edit Tunnel Wizard Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={handleSave}
            className="w-full max-w-lg bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 text-xs my-8"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-nx-text">
                {editing ? "Edit SSH Tunnel" : "Add SSH Tunnel"}
              </h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-nx-muted">
                <X size={18} />
              </button>
            </div>

            <div className="p-3 rounded-lg bg-nx-subtle border border-nx text-nx-secondary leading-relaxed">
              {TUNNEL_HELP[tunnelType]}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className="sm:col-span-2">
                <label className="block text-nx-secondary mb-1 font-medium">Tunnel Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Internal Postgres DB"
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">SSH Jump Host</label>
                <select
                  value={hostId}
                  onChange={(e) => {
                    setHostId(Number(e.target.value));
                    setProfileId("");
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  {hosts.map((h) => (
                    <option key={h.id} value={h.id}>
                      {h.hostname} ({h.ip_address})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Saved Credentials</label>
                <select
                  value={profileId}
                  onChange={(e) => {
                    const v = e.target.value;
                    setProfileId(v);
                    const p = hostProfiles.find((x) => x.id === Number(v));
                    if (p) {
                      setSshUser(p.ssh_username);
                      setSshPort(p.ssh_port);
                    }
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="">Control-node SSH key</option>
                  {hostProfiles.map((p) => (
                    <option key={p.id} value={String(p.id)}>
                      {p.name} ({p.auth_method})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">SSH Username</label>
                <input
                  required
                  value={sshUser}
                  onChange={(e) => setSshUser(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">SSH Port</label>
                <input
                  required
                  type="number"
                  min={1}
                  max={65535}
                  value={sshPort}
                  onChange={(e) => setSshPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Forwarding Type</label>
                <select
                  value={tunnelType}
                  onChange={(e) => setTunnelType(e.target.value as "local" | "remote" | "dynamic")}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="local">Local Forwarding (-L)</option>
                  <option value="remote">Remote Forwarding (-R)</option>
                  <option value="dynamic">Dynamic SOCKS5 (-D)</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Bind Address (loopback)</label>
                <select
                  value={bindAddress}
                  onChange={(e) => setBindAddress(e.target.value as "127.0.0.1" | "localhost")}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="127.0.0.1">127.0.0.1</option>
                  <option value="localhost">localhost</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-secondary mb-1 font-medium">Listen Port (1024–65535)</label>
                <input
                  required
                  type="number"
                  min={1024}
                  max={65535}
                  value={listenPort}
                  onChange={(e) => setListenPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              {tunnelType !== "dynamic" && (
                <>
                  <div>
                    <label className="block text-nx-secondary mb-1 font-medium">Destination Host</label>
                    <input
                      required
                      value={targetHost}
                      onChange={(e) => setTargetHost(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                    />
                  </div>
                  <div>
                    <label className="block text-nx-secondary mb-1 font-medium">Destination Port</label>
                    <input
                      required
                      type="number"
                      min={1}
                      max={65535}
                      value={targetPort}
                      onChange={(e) => setTargetPort(Number(e.target.value))}
                      className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                    />
                  </div>
                </>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-nx">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-semibold">
                {editing ? "Save Changes" : "Save Tunnel"}
              </button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-4 text-xs">
            <h3 className="text-base font-bold text-nx-text">Delete Tunnel</h3>
            <p className="text-nx-muted text-sm">
              Delete <span className="text-nx-text font-semibold">{deleteTarget.name}</span>? Any active listener will be stopped.
            </p>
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
                        remoteApiFetch(`/api/terminal/tunnels/profiles/${target.id}`, {
                          method: "DELETE",
                        }),
                      async (target) => {
                        setNotice({ type: "ok", text: `Deleted tunnel "${target.name}".` });
                        await loadAll();
                      },
                      {
                        setDeleting,
                        setError: setDeleteError,
                        setTarget: setDeleteTarget,
                      },
                      "Failed to delete tunnel profile"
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
