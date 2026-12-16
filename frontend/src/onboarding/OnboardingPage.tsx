import React, { useCallback, useEffect, useState } from "react";
import { Monitor, Plus, RefreshCw, Server, Terminal } from "lucide-react";
import { getToken } from "../services/api";

export function OnboardingPage() {
  const [osTab, setOsTab] = useState<"windows" | "linux">("windows");
  const [hostname, setHostname] = useState("");
  const [ip, setIp] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [port, setPort] = useState(5985);
  const [enrollments, setEnrollments] = useState<any[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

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
    return res.json();
  };

  const loadHistory = useCallback(async () => {
    const data = await apiFetch("/api/onboarding/enrollments");
    setEnrollments(data);
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleEnroll = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    setErr(null);
    try {
      const res = await apiFetch(`/api/onboarding/${osTab}`, {
        method: "POST",
        body: JSON.stringify({ hostname, ip_address: ip, username, password, port }),
      });
      setPassword("");
      if (res.status === "completed") {
        setMsg(`Enrolled ${hostname} successfully!`);
      } else {
        setErr(res.error_message || "Enrollment failed");
      }
      await loadHistory();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <Server size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">Smart Host Onboarding</h1>
            <p className="text-xs text-slate-400">
              Automated Windows (WinRM) &amp; Linux (SSH/ED25519) enrollment into Ansible inventory.
            </p>
          </div>
        </div>
        <button onClick={loadHistory} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700">
          <RefreshCw size={13} /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <form onSubmit={handleEnroll} className="lg:col-span-5 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80 space-y-3 text-xs">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => { setOsTab("windows"); setPort(5985); }}
              className={`flex-1 py-2 rounded-lg border font-medium flex items-center justify-center gap-1.5 ${osTab === "windows" ? "bg-blue-600/20 border-blue-500 text-white" : "bg-slate-900 border-slate-800 text-slate-400"}`}
            >
              <Monitor size={14} /> Add Windows PC
            </button>
            <button
              type="button"
              onClick={() => { setOsTab("linux"); setPort(22); }}
              className={`flex-1 py-2 rounded-lg border font-medium flex items-center justify-center gap-1.5 ${osTab === "linux" ? "bg-blue-600/20 border-blue-500 text-white" : "bg-slate-900 border-slate-800 text-slate-400"}`}
            >
              <Terminal size={14} /> Add Linux PC
            </button>
          </div>

          {msg && <div className="p-2.5 rounded bg-emerald-500/15 text-emerald-300">{msg}</div>}
          {err && <div className="p-2.5 rounded bg-rose-500/15 text-rose-300">{err}</div>}

          <input required placeholder="Hostname (e.g. win-pc-01)" value={hostname} onChange={(e) => setHostname(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
          <input required placeholder="IP Address (e.g. 192.168.1.50)" value={ip} onChange={(e) => setIp(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
          <input required placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
          <input required type="password" placeholder="Password (never stored)" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />
          <input required type="number" placeholder="Port" value={port} onChange={(e) => setPort(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-white" />

          <button type="submit" className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium flex items-center justify-center gap-1.5">
            <Plus size={14} /> Enroll Host
          </button>
        </form>

        <div className="lg:col-span-7 p-5 rounded-xl bg-[#0b1324] border border-slate-800/80 space-y-3">
          <h3 className="text-xs font-semibold text-white">Host Enrollment History ({enrollments.length})</h3>
          <div className="space-y-2 max-h-80 overflow-y-auto">
            {enrollments.map((e) => (
              <div key={e.id} className="p-3 rounded-lg bg-slate-900/60 border border-slate-800 flex justify-between text-xs">
                <div>
                  <div className="font-semibold text-white">{e.hostname} ({e.ip_address})</div>
                  <div className="text-[11px] text-slate-400">{e.os_type.toUpperCase()} • {e.step_detail || e.error_message}</div>
                </div>
                <span className={`px-2 py-0.5 rounded text-[10px] self-start ${e.status === "completed" ? "bg-emerald-500/20 text-emerald-400" : "bg-rose-500/20 text-rose-400"}`}>
                  {e.status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
