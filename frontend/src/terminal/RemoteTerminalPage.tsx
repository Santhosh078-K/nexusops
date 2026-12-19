import { useCallback, useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import {
  Cable,
  Copy,
  KeyRound,
  Plus,
  Power,
  RefreshCw,
  Search,
  ShieldCheck,
  Star,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { getToken } from "../services/api";

interface LinuxHost {
  id: number;
  hostname: string;
  ip_address: string;
  status: string;
  fingerprint_verified: boolean;
  fingerprint_sha256: string | null;
}

interface SshProfile {
  id: number;
  name: string;
  host_id: number;
  ssh_username: string;
  ssh_port: number;
  auth_method: "ssh_key" | "password";
  font_size: number;
  is_favorite?: boolean;
  last_connected_at?: string | null;
}

export function RemoteTerminalPage() {
  const [hosts, setHosts] = useState<LinuxHost[]>([]);
  const [profiles, setProfiles] = useState<SshProfile[]>([]);
  const [filterTab, setFilterTab] = useState<"all" | "favorites" | "recent">("all");
  const [search, setSearch] = useState("");
  const [selectedHostId, setSelectedHostId] = useState<number | null>(null);
  const [sshUser, setSshUser] = useState("ansible");
  const [sshPort, setSshPort] = useState(22);
  const [status, setStatus] = useState<"disconnected" | "connecting" | "connected">("disconnected");
  const [sessionUuid, setSessionUuid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Add Profile Modal
  const [showModal, setShowModal] = useState(false);
  const [profName, setProfName] = useState("");
  const [profHostId, setProfHostId] = useState<number | null>(null);
  const [profUser, setProfUser] = useState("ansible");
  const [profPort, setProfPort] = useState(22);
  const [profAuth, setProfAuth] = useState<"ssh_key" | "password">("ssh_key");
  const [profPassword, setProfPassword] = useState("");
  const [profKey, setProfKey] = useState("");
  const [profPassphrase, setProfPassphrase] = useState("");

  const termRef = useRef<HTMLDivElement | null>(null);
  const xtermRef = useRef<XTerm | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const onDataDispRef = useRef<{ dispose: () => void } | null>(null);

  const apiFetch = async (url: string, opts: RequestInit = {}) => {
    const token = getToken();
    const res = await fetch(url, {
      ...opts,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(e.detail || "Request failed");
    }
    if (res.status === 204) return null;
    return res.json();
  };

  const loadData = useCallback(async () => {
    try {
      const [hData, pData] = await Promise.all([
        apiFetch("/api/terminal/hosts"),
        apiFetch("/api/terminal/profiles"),
      ]);
      setHosts(hData);
      setProfiles(pData);
      if (hData.length > 0 && !selectedHostId) {
        setSelectedHostId(hData[0].id);
        setProfHostId(hData[0].id);
      }
    } catch (e: any) {
      setError(e.message);
    }
  }, [selectedHostId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (!termRef.current || xtermRef.current) return;
    const term = new XTerm({
      cursorBlink: true,
      fontSize: 13,
      theme: { background: "#060b16", foreground: "#e2e8f0" },
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(termRef.current);
    fitAddon.fit();
    term.writeln("NexusOps SSH Client Manager — Select a saved profile or verified host to connect.");
    xtermRef.current = term;

    const onResize = () => {
      fitAddon.fit();
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ resize: { cols: term.cols, rows: term.rows } }));
      }
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      onDataDispRef.current?.dispose();
      wsRef.current?.close();
      term.dispose();
      xtermRef.current = null;
    };
  }, []);

  const openWsSession = (sUuid: string, wsTicket: string) => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/ws/terminal/${sUuid}?ticket=${encodeURIComponent(wsTicket)}`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    onDataDispRef.current?.dispose();
    onDataDispRef.current =
      xtermRef.current?.onData((data) => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(data);
        }
      }) || null;

    ws.onopen = () => {
      xtermRef.current?.clear();
      xtermRef.current?.focus();
    };
    ws.onmessage = (ev) => {
      setStatus("connected");
      xtermRef.current?.write(ev.data);
    };
    ws.onclose = () => {
      onDataDispRef.current?.dispose();
      onDataDispRef.current = null;
      setStatus("disconnected");
    };
    ws.onerror = () => {
      setError("WebSocket terminal error");
      setStatus("disconnected");
    };
  };

  const handleDisconnect = async () => {
    onDataDispRef.current?.dispose();
    onDataDispRef.current = null;
    wsRef.current?.close();
    wsRef.current = null;
    if (sessionUuid) {
      await apiFetch(`/api/terminal/sessions/${sessionUuid}/close`, { method: "POST" }).catch(() => {});
    }
    setSessionUuid(null);
    setStatus("disconnected");
  };

  const handleConnect = async () => {
    if (!selectedHostId) return;
    if (!sshUser.trim()) {
      setError("SSH username is required");
      return;
    }
    setError(null);
    setStatus("connecting");
    try {
      const res = await apiFetch("/api/terminal/sessions", {
        method: "POST",
        body: JSON.stringify({
          host_id: selectedHostId,
          ssh_username: sshUser.trim(),
          ssh_port: sshPort,
        }),
      });
      setSessionUuid(res.session_uuid);
      openWsSession(res.session_uuid, res.ws_ticket);
    } catch (e: any) {
      setError(e.message);
      setStatus("disconnected");
    }
  };

  const handleConnectProfile = async (pid: number) => {
    setError(null);
    setStatus("connecting");
    try {
      const res = await apiFetch(`/api/terminal/profiles/${pid}/connect`, { method: "POST" });
      setSessionUuid(res.session_uuid);
      openWsSession(res.session_uuid, res.ws_ticket);
    } catch (e: any) {
      setError(e.message);
      setStatus("disconnected");
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profHostId) return;
    setError(null);
    try {
      const created = await apiFetch("/api/terminal/profiles", {
        method: "POST",
        body: JSON.stringify({
          name: profName,
          host_id: profHostId,
          ssh_username: profUser,
          ssh_port: profPort,
          auth_method: profAuth,
        }),
      });
      if (profPassword || profKey || profPassphrase) {
        await apiFetch(`/api/terminal/profiles/${created.id}/credentials`, {
          method: "PUT",
          body: JSON.stringify({
            password: profPassword || null,
            private_key: profKey || null,
            passphrase: profPassphrase || null,
          }),
        });
      }
      setShowModal(false);
      setProfPassword("");
      setProfKey("");
      setProfPassphrase("");
      await loadData();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const filteredProfiles = profiles.filter((p) => {
    if (filterTab === "favorites" && !p.is_favorite) return false;
    if (search && !p.name.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  const selectedHost = hosts.find((h) => h.id === selectedHostId) || null;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <Terminal size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">SSH Client Manager &amp; Terminal</h1>
            <p className="text-xs text-slate-400">
              Saved SSH profiles, encrypted credentials, host-key pinning, and browser terminal.
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setShowModal(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
          >
            <Plus size={13} /> Add Connection
          </button>
          <button
            onClick={loadData}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700"
          >
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Saved Connections Sidebar */}
        <div className="lg:col-span-4 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 space-y-3 text-xs">
          <div className="relative">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search saved connections..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white"
            />
          </div>
          <div className="flex gap-1.5">
            {(["all", "favorites", "recent"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setFilterTab(t)}
                className={`px-2.5 py-1 rounded capitalize ${filterTab === t ? "bg-blue-600/20 text-blue-400" : "text-slate-400"}`}
              >
                {t}
              </button>
            ))}
          </div>

          <div className="space-y-2 max-h-[420px] overflow-y-auto">
            {filteredProfiles.length === 0 ? (
              <div className="py-8 text-center text-slate-500">No saved connections.</div>
            ) : (
              filteredProfiles.map((p) => (
                <div key={p.id} className="p-3 rounded-lg bg-slate-900/70 border border-slate-800 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-white">{p.name}</span>
                    <button
                      onClick={async () => {
                        await apiFetch(`/api/terminal/profiles/${p.id}/favorite`, { method: "POST" });
                        await loadData();
                      }}
                      className={p.is_favorite ? "text-amber-400" : "text-slate-500"}
                      title="Toggle Favourite"
                    >
                      <Star size={13} />
                    </button>
                  </div>
                  <div className="text-[11px] text-slate-400">
                    {p.ssh_username} • Port {p.ssh_port} • {p.auth_method}
                  </div>
                  <div className="flex items-center justify-between pt-1">
                    <div className="flex gap-1.5">
                      <button
                        onClick={async () => {
                          await apiFetch(`/api/terminal/profiles/${p.id}/duplicate`, { method: "POST" });
                          await loadData();
                        }}
                        className="p-1 rounded bg-slate-800 text-slate-300"
                        title="Duplicate"
                      >
                        <Copy size={12} />
                      </button>
                      <button
                        onClick={async () => {
                          if (window.confirm(`Delete profile "${p.name}"?`)) {
                            await apiFetch(`/api/terminal/profiles/${p.id}`, { method: "DELETE" });
                            await loadData();
                          }
                        }}
                        className="p-1 rounded bg-slate-800 text-rose-400"
                        title="Delete"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                    <button
                      onClick={() => handleConnectProfile(p.id)}
                      className="px-2.5 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-medium"
                    >
                      Connect
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Main Terminal Panel */}
        <div className="lg:col-span-8 space-y-3">
          <div className="p-3.5 rounded-xl bg-[#0b1324] border border-slate-800/80 flex flex-wrap items-center gap-2.5 text-xs">
            <select
              value={selectedHostId ?? ""}
              onChange={(e) => setSelectedHostId(Number(e.target.value))}
              className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white"
            >
              {hosts.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.hostname} ({h.ip_address}) {h.fingerprint_verified ? "✓ Verified" : "⚠ Unverified"}
                </option>
              ))}
            </select>

            <input
              value={sshUser}
              onChange={(e) => setSshUser(e.target.value)}
              placeholder="SSH Username"
              className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white w-28"
            />
            <input
              type="number"
              value={sshPort}
              onChange={(e) => setSshPort(Number(e.target.value))}
              className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white w-20"
            />

            {selectedHost && !selectedHost.fingerprint_verified && (
              <button
                onClick={async () => {
                  setError(null);
                  try {
                    const inspected = await apiFetch(
                      `/api/terminal/hosts/${selectedHost.id}/fingerprint/inspect?port=${sshPort}`
                    );
                    if (!window.confirm(`Verify SSH Fingerprint:\n\n${inspected.fingerprint_sha256}`)) return;
                    await apiFetch(`/api/terminal/hosts/${selectedHost.id}/fingerprint/approve`, {
                      method: "POST",
                      body: JSON.stringify({
                        port: sshPort,
                        expected_fingerprint: inspected.fingerprint_sha256,
                        confirmed: true,
                      }),
                    });
                    await loadData();
                  } catch (e: any) {
                    setError(e.message);
                  }
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-amber-600/20 text-amber-300"
              >
                <KeyRound size={13} /> Approve Key
              </button>
            )}

            {status === "disconnected" ? (
              <button
                disabled={!selectedHost || !selectedHost.fingerprint_verified}
                onClick={handleConnect}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 disabled:opacity-40 text-white font-medium"
              >
                <Cable size={13} /> Connect
              </button>
            ) : (
              <button
                onClick={handleDisconnect}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600 text-white font-medium"
              >
                <Power size={13} /> Disconnect
              </button>
            )}

            <span className="ml-auto flex items-center gap-1 text-[11px] text-slate-400">
              <ShieldCheck size={13} className={status === "connected" ? "text-emerald-400" : "text-slate-500"} />
              {status.toUpperCase()}
            </span>
          </div>

          <div className="p-2 rounded-xl bg-[#060b16] border border-slate-800">
            <div ref={termRef} className="h-[440px] w-full" />
          </div>
        </div>
      </div>

      {/* Add Connection Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form onSubmit={handleSaveProfile} className="w-full max-w-md bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-3 text-xs">
            <div className="flex justify-between items-center">
              <h3 className="text-sm font-bold text-white">Add SSH Connection Profile</h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-slate-400">
                <X size={16} />
              </button>
            </div>
            <input required placeholder="Profile Name" value={profName} onChange={(e) => setProfName(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            <select value={profHostId ?? ""} onChange={(e) => setProfHostId(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white">
              {hosts.map((h) => (
                <option key={h.id} value={h.id}>{h.hostname} ({h.ip_address})</option>
              ))}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <input required placeholder="Username" value={profUser} onChange={(e) => setProfUser(e.target.value)} className="px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
              <input required type="number" value={profPort} onChange={(e) => setProfPort(Number(e.target.value))} className="px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            </div>
            <select value={profAuth} onChange={(e) => setProfAuth(e.target.value as "ssh_key" | "password")} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white">
              <option value="ssh_key">Private Key</option>
              <option value="password">Password</option>
            </select>
            {profAuth === "password" ? (
              <input type="password" placeholder="SSH Password (encrypted)" value={profPassword} onChange={(e) => setProfPassword(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            ) : (
              <>
                <textarea rows={3} placeholder="Private Key PEM (optional, encrypted)" value={profKey} onChange={(e) => setProfKey(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
                <input type="password" placeholder="Key Passphrase (optional)" value={profPassphrase} onChange={(e) => setProfPassphrase(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
              </>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 text-white font-medium">Save Profile</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
