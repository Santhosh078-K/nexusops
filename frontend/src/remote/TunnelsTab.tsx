import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  LoaderCircle,
  Play,
  Plus,
  RefreshCw,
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

interface TunnelsTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  onActiveCountChange: (count: number) => void;
}

export function TunnelsTab({ hosts, profiles, onActiveCountChange }: TunnelsTabProps) {
  const verifiedHosts = hosts.filter((h) => h.fingerprint_verified);
  const [tunnelProfiles, setTunnelProfiles] = useState<TunnelProfile[]>([]);
  const [activeTunnels, setActiveTunnels] = useState<ActiveTunnel[]>([]);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [showModal, setShowModal] = useState(false);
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

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice(null);
    try {
      await remoteApiFetch("/api/terminal/tunnels/profiles", {
        method: "POST",
        body: JSON.stringify({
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
        }),
      });
      setShowModal(false);
      setName("");
      setNotice({ type: "ok", text: "Tunnel profile saved." });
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
      setNotice({ type: "ok", text: `Tunnel "${tp.name}" started.` });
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
      setNotice({ type: "ok", text: `Tunnel "${tp.name}" stopped.` });
      await loadAll();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    } finally {
      setBusyId(null);
    }
  };

  const handleStopActive = async (tid: string) => {
    setBusyId(`act-${tid}`);
    try {
      await remoteApiFetch(`/api/terminal/tunnels/${tid}/stop`, { method: "POST" });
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
        <div>
          <h2 className="text-base font-bold text-white">SSH Port Forwarding &amp; Tunnels</h2>
          <p className="text-xs text-slate-400">
            Real AsyncSSH local, remote, and dynamic SOCKS tunnels bound strictly to loopback interfaces.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => {
              setHostId(verifiedHosts[0]?.id ?? hosts[0]?.id ?? 0);
              setProfileId("");
              setShowModal(true);
            }}
            disabled={hosts.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
          >
            <Plus size={14} /> New Tunnel Profile
          </button>
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700"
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
          <button onClick={() => setNotice(null)}><X size={13} /></button>
        </div>
      )}

      {/* Saved Tunnel Profiles */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 overflow-hidden">
        <div className="px-4 py-2.5 border-b border-slate-800 text-xs font-semibold text-white">
          Saved Tunnel Profiles
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#070d19] text-slate-400 uppercase text-[10px] border-b border-slate-800">
              <tr>
                <th className="py-2 px-3">Name</th>
                <th className="py-2 px-3">Host</th>
                <th className="py-2 px-3">Type</th>
                <th className="py-2 px-3">Mapping</th>
                <th className="py-2 px-3">Status</th>
                <th className="py-2 px-3">Last Started</th>
                <th className="py-2 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {tunnelProfiles.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-500">
                    No saved tunnel profiles yet.
                  </td>
                </tr>
              ) : (
                tunnelProfiles.map((tp) => {
                  const isRunning = activeTunnels.some((a) => a.tunnel_profile_id === tp.id);
                  return (
                    <tr key={tp.id} className="hover:bg-slate-800/25">
                      <td className="py-2.5 px-3 font-semibold text-white">{tp.name}</td>
                      <td className="py-2.5 px-3 text-slate-300">
                        {tp.hostname || `host#${tp.host_id}`}
                        <span className="text-[10px] text-slate-500 block font-mono">
                          {tp.ssh_username}:{tp.ssh_port}
                        </span>
                      </td>
                      <td className="py-2.5 px-3">
                        <span className="px-2 py-0.5 rounded bg-slate-800 text-blue-300 text-[10px] uppercase">
                          {tp.tunnel_type}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 font-mono text-[11px] text-slate-300">
                        {tp.bind_address}:{tp.listen_port}
                        {tp.tunnel_type !== "dynamic" && (
                          <>
                            <ArrowLeftRight size={10} className="inline mx-1.5 text-slate-500" />
                            {tp.target_host}:{tp.target_port}
                          </>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                            isRunning
                              ? "bg-emerald-500/15 text-emerald-300"
                              : tp.status === "failed"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-slate-800 text-slate-400"
                          }`}
                        >
                          {isRunning ? "active" : tp.status}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-slate-500">
                        {formatRelativeTime(tp.last_started_at)}
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center justify-end gap-1.5">
                          {isRunning ? (
                            <button
                              onClick={() => handleStopProfile(tp)}
                              disabled={busyId === `stop-${tp.id}`}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-rose-600 hover:bg-rose-500 text-white text-[11px]"
                            >
                              <Square size={11} /> Stop
                            </button>
                          ) : (
                            <button
                              onClick={() => handleStart(tp)}
                              disabled={busyId === `start-${tp.id}`}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-[11px]"
                            >
                              {busyId === `start-${tp.id}` ? (
                                <LoaderCircle size={11} className="animate-spin" />
                              ) : (
                                <Play size={11} />
                              )}
                              Start
                            </button>
                          )}
                          <button
                            onClick={() => setDeleteTarget(tp)}
                            className="p-1.5 rounded bg-slate-800 hover:bg-rose-500/20 text-rose-400"
                            title="Delete tunnel profile"
                          >
                            <Trash2 size={12} />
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

      {/* Live Active Tunnels */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2 text-xs">
        <h3 className="text-xs font-semibold text-white uppercase tracking-wider">
          Active Tunnel Listeners ({activeTunnels.length})
        </h3>
        {activeTunnels.length === 0 ? (
          <div className="text-slate-500 py-2">No active SSH tunnels running.</div>
        ) : (
          <div className="space-y-1.5">
            {activeTunnels.map((a) => (
              <div
                key={a.tunnel_id}
                className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-[#070d19] border border-slate-800"
              >
                <div className="font-mono text-[11px] text-slate-200">
                  <span className="text-emerald-400 uppercase mr-2">{a.tunnel_type}</span>
                  {a.bind_address}:{a.listen_port}
                  {a.target_host ? ` -> ${a.target_host}:${a.target_port}` : " (SOCKS)"}
                </div>
                <button
                  onClick={() => handleStopActive(a.tunnel_id)}
                  disabled={busyId === `act-${a.tunnel_id}`}
                  className="px-2.5 py-1 rounded bg-rose-600/80 hover:bg-rose-600 text-white text-[11px]"
                >
                  Stop Listener
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Create Tunnel Profile Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreate}
            className="w-full max-w-lg bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-3 text-xs"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-white">New SSH Tunnel Profile</h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-slate-400">
                <X size={16} />
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="sm:col-span-2">
                <label className="block text-[11px] text-slate-400 mb-1">Tunnel Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Postgres Read Replica"
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Jump SSH Host</label>
                <select
                  value={hostId}
                  onChange={(e) => {
                    setHostId(Number(e.target.value));
                    setProfileId("");
                  }}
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
                <label className="block text-[11px] text-slate-400 mb-1">Saved SSH Profile (optional)</label>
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
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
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
                <label className="block text-[11px] text-slate-400 mb-1">SSH Username</label>
                <input
                  required
                  value={sshUser}
                  onChange={(e) => setSshUser(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">SSH Port</label>
                <input
                  required
                  type="number"
                  min={1}
                  max={65535}
                  value={sshPort}
                  onChange={(e) => setSshPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Forwarding Type</label>
                <select
                  value={tunnelType}
                  onChange={(e) => setTunnelType(e.target.value as "local" | "remote" | "dynamic")}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  <option value="local">Local Forwarding (-L)</option>
                  <option value="remote">Remote Forwarding (-R)</option>
                  <option value="dynamic">Dynamic SOCKS (-D)</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Bind Address (loopback only)</label>
                <select
                  value={bindAddress}
                  onChange={(e) => setBindAddress(e.target.value as "127.0.0.1" | "localhost")}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                >
                  <option value="127.0.0.1">127.0.0.1</option>
                  <option value="localhost">localhost</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Listen Port (1024-65535)</label>
                <input
                  required
                  type="number"
                  min={1024}
                  max={65535}
                  value={listenPort}
                  onChange={(e) => setListenPort(Number(e.target.value))}
                  className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                />
              </div>
              {tunnelType !== "dynamic" && (
                <>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Target Host</label>
                    <input
                      required
                      value={targetHost}
                      onChange={(e) => setTargetHost(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Target Port</label>
                    <input
                      required
                      type="number"
                      min={1}
                      max={65535}
                      value={targetPort}
                      onChange={(e) => setTargetPort(Number(e.target.value))}
                      className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
                    />
                  </div>
                </>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 text-white font-medium">Save Tunnel</button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Delete Tunnel Profile</h3>
            <p className="text-slate-400">
              Delete <span className="text-white font-semibold">{deleteTarget.name}</span>? Any running listener
              will be stopped.
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button
                onClick={async () => {
                  await remoteApiFetch(`/api/terminal/tunnels/profiles/${deleteTarget.id}`, { method: "DELETE" });
                  setDeleteTarget(null);
                  await loadAll();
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
