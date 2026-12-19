import React, { useCallback, useEffect, useState } from "react";
import { Monitor, Plus, Power, RefreshCw, Search, Star, Trash2, X } from "lucide-react";
import { getToken } from "../services/api";

export function RdpPage() {
  const [hosts, setHosts] = useState<any[]>([]);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [search, setSearch] = useState("");
  const [activeUrl, setActiveUrl] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [name, setName] = useState("");
  const [hostId, setHostId] = useState<number | null>(null);
  const [username, setUsername] = useState("Administrator");
  const [password, setPassword] = useState("");
  const [port, setPort] = useState(3389);
  const [error, setError] = useState<string | null>(null);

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

  const loadAll = useCallback(async () => {
    try {
      const [h, p] = await Promise.all([apiFetch("/api/rdp/hosts"), apiFetch("/api/rdp/profiles")]);
      setHosts(h);
      setProfiles(p);
      if (h.length > 0 && !hostId) setHostId(h[0].id);
    } catch (e: any) {
      setError(e.message);
    }
  }, [hostId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!hostId) return;
    setError(null);
    try {
      await apiFetch("/api/rdp/profiles", {
        method: "POST",
        body: JSON.stringify({ name, host_id: hostId, rdp_port: port, username, password: password || null }),
      });
      setShowModal(false);
      setPassword("");
      await loadAll();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const filtered = profiles.filter((p) => !search || p.name.toLowerCase().includes(search.toLowerCase()));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <Monitor size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">Windows Remote Desktop (RDP)</h1>
            <p className="text-xs text-slate-400">
              Apache Guacamole HTML5 RDP workspace with NLA and encrypted credentials.
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <button onClick={() => setShowModal(true)} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium">
            <Plus size={13} /> Add RDP Connection
          </button>
          <button onClick={loadAll} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700">
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      {error && <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">{error}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 space-y-3 text-xs">
          <div className="relative">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search RDP connections..." className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white" />
          </div>
          <div className="space-y-2 max-h-[440px] overflow-y-auto">
            {filtered.map((p) => (
              <div key={p.id} className="p-3 rounded-lg bg-slate-900/70 border border-slate-800 space-y-2">
                <div className="flex justify-between items-center">
                  <span className="font-semibold text-white">{p.name}</span>
                  <button onClick={async () => { await apiFetch(`/api/rdp/profiles/${p.id}/favorite`, { method: "POST" }); await loadAll(); }} className={p.is_favorite ? "text-amber-400" : "text-slate-500"}>
                    <Star size={13} />
                  </button>
                </div>
                <div className="text-[11px] text-slate-400">{p.username} • Port {p.rdp_port} • {p.resolution}</div>
                <div className="flex justify-between pt-1">
                  <button onClick={async () => { if (window.confirm(`Delete "${p.name}"?`)) { await apiFetch(`/api/rdp/profiles/${p.id}`, { method: "DELETE" }); await loadAll(); } }} className="p-1 rounded bg-slate-800 text-rose-400">
                    <Trash2 size={12} />
                  </button>
                  <button
                    onClick={async () => {
                      const res = await apiFetch(`/api/rdp/profiles/${p.id}/connect`, { method: "POST" });
                      setActiveUrl(res.guacamole_url);
                    }}
                    className="px-3 py-1 rounded bg-blue-600 text-white text-[11px] font-medium"
                  >
                    Connect RDP
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 p-3 rounded-xl bg-[#060b16] border border-slate-800 flex flex-col">
          {activeUrl ? (
            <>
              <div className="flex justify-between items-center pb-2 text-xs">
                <span className="text-emerald-400">Guacamole RDP Workspace Active</span>
                <button onClick={() => setActiveUrl(null)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-rose-600 text-white">
                  <Power size={12} /> Disconnect
                </button>
              </div>
              <iframe src={activeUrl} title="Guacamole RDP" className="w-full h-[440px] rounded-lg border border-slate-800 bg-black" />
            </>
          ) : (
            <div className="h-[460px] flex items-center justify-center text-xs text-slate-500">
              Select a Windows RDP profile and click Connect RDP to launch the Guacamole HTML5 desktop.
            </div>
          )}
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form onSubmit={handleSave} className="w-full max-w-md bg-[#0b1324] border border-slate-800 rounded-2xl p-6 space-y-3 text-xs">
            <div className="flex justify-between items-center">
              <h3 className="text-sm font-bold text-white">Add Windows RDP Profile</h3>
              <button type="button" onClick={() => setShowModal(false)} className="text-slate-400"><X size={16} /></button>
            </div>
            <input required placeholder="Connection Name" value={name} onChange={(e) => setName(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            <select value={hostId ?? ""} onChange={(e) => setHostId(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white">
              {hosts.map((h) => (<option key={h.id} value={h.id}>{h.hostname} ({h.ip_address})</option>))}
            </select>
            <input required placeholder="Windows Username" value={username} onChange={(e) => setUsername(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            <input type="password" placeholder="Windows Password (encrypted)" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            <input required type="number" value={port} onChange={(e) => setPort(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-blue-600 text-white font-medium">Save</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
