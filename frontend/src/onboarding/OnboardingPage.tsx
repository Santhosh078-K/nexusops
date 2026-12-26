import React, { useCallback, useEffect, useState } from "react";
import { Monitor, Plus, RefreshCw, Server, Terminal } from "lucide-react";
import { getToken } from "../services/api";

interface OnboardingPageProps {
  initialOs?: "windows" | "linux";
}

export function OnboardingPage({ initialOs = "windows" }: OnboardingPageProps) {
  const [osTab, setOsTab] = useState<"windows" | "linux">(initialOs);
  const [hostname, setHostname] = useState("");
  const [ip, setIp] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [port, setPort] = useState(initialOs === "linux" ? 22 : 5985);
  const [reactivateExisting, setReactivateExisting] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [enrollments, setEnrollments] = useState<any[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setOsTab(initialOs);
    setPort(initialOs === "linux" ? 22 : 5985);
  }, [initialOs]);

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
    if (res.status === 204 || res.status === 205) return null;
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  };

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const data = await apiFetch("/api/onboarding/enrollments");
      setEnrollments(Array.isArray(data) ? data : []);
    } catch (e: any) {
      setErr(e?.message || "Failed to load enrollment history");
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleEnroll = async (e: React.FormEvent) => {
    e.preventDefault();
    if (enrolling) return;
    setMsg(null);
    setErr(null);
    setEnrolling(true);
    try {
      const res = await apiFetch(`/api/onboarding/${osTab}`, {
        method: "POST",
        body: JSON.stringify({
          hostname: hostname.trim(),
          ip_address: ip.trim(),
          username: username.trim(),
          password,
          port,
          reactivate_existing: reactivateExisting,
        }),
      });
      setPassword("");
      if (res?.status === "completed") {
        setMsg(
          res.reactivated
            ? `Reactivated existing host ${hostname.trim()} (ID #${res.inventory_host_id}) preserving history and configuration.`
            : `Enrolled ${hostname.trim()} successfully!`
        );
      } else {
        setErr(res?.error_message || "Enrollment failed");
      }
      await loadHistory();
    } catch (e: any) {
      setErr(e?.message || "Enrollment request failed");
    } finally {
      setEnrolling(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <Server size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Smart Host Onboarding</h1>
            <p className="text-xs text-nx-muted">
              Automated Windows (WinRM) &amp; Linux (SSH/ED25519) enrollment into Ansible inventory.
            </p>
          </div>
        </div>
        <button onClick={loadHistory} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip text-nx-secondary text-xs border border-nx">
          <RefreshCw size={13} className={loadingHistory ? "animate-spin" : ""} /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <form onSubmit={handleEnroll} className="lg:col-span-5 p-5 rounded-xl bg-nx-surface border border-nx space-y-3 text-xs">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => { setOsTab("windows"); setPort(5985); }}
              className={`flex-1 py-2 rounded-lg border font-medium flex items-center justify-center gap-1.5 ${osTab === "windows" ? "bg-blue-600/20 border-blue-500 text-nx-text" : "bg-nx-subtle border-nx text-nx-muted"}`}
            >
              <Monitor size={14} /> Add Windows PC
            </button>
            <button
              type="button"
              onClick={() => { setOsTab("linux"); setPort(22); }}
              className={`flex-1 py-2 rounded-lg border font-medium flex items-center justify-center gap-1.5 ${osTab === "linux" ? "bg-blue-600/20 border-blue-500 text-nx-text" : "bg-nx-subtle border-nx text-nx-muted"}`}
            >
              <Terminal size={14} /> Add Linux PC
            </button>
          </div>

          {msg && <div className="p-2.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">{msg}</div>}
          {err && <div role="alert" className="p-2.5 rounded bg-rose-500/15 text-rose-700 dark:text-rose-300">{err}</div>}

          <input required placeholder="Hostname (e.g. win-pc-01)" value={hostname} onChange={(e) => setHostname(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
          <input required placeholder="IP Address (e.g. 192.168.1.50)" value={ip} onChange={(e) => setIp(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
          <input required placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
          <input required type="password" placeholder="Password (never stored)" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />
          <input required type="number" min={1} max={65535} placeholder="Port" value={port} onChange={(e) => setPort(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text" />

          <label className="flex items-start gap-2 text-[11px] text-nx-secondary cursor-pointer pt-1">
            <input
              type="checkbox"
              checked={reactivateExisting}
              onChange={(e) => setReactivateExisting(e.target.checked)}
              className="mt-0.5"
            />
            <span>Reactivate existing inactive host if hostname, IP, and connection type match (preserves ID &amp; history).</span>
          </label>

          <button
            type="submit"
            disabled={enrolling}
            className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white font-medium flex items-center justify-center gap-1.5"
          >
            {enrolling ? <RefreshCw size={14} className="animate-spin" /> : <Plus size={14} />}
            {enrolling ? "Enrolling..." : "Enroll Host"}
          </button>
        </form>

        <div className="lg:col-span-7 p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <h3 className="text-xs font-semibold text-nx-text">Host Enrollment History ({enrollments.length})</h3>
          {loadingHistory && enrollments.length === 0 ? (
            <div className="py-8 text-center text-xs text-nx-muted">Loading enrollment history...</div>
          ) : enrollments.length === 0 ? (
            <div className="py-8 text-center text-xs text-nx-muted">No host enrollments recorded yet.</div>
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto">
              {enrollments.map((e) => (
                <div key={e.id} className="p-3 rounded-lg bg-nx-subtle border border-nx flex justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <div className="font-semibold text-nx-text">{e.hostname} ({e.ip_address})</div>
                    <div className="text-[11px] text-nx-muted break-words">{e.os_type.toUpperCase()} • {e.step_detail || e.error_message}</div>
                  </div>
                  <span className={`px-2 py-0.5 rounded text-[10px] self-start shrink-0 ${e.status === "completed" ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400" : "bg-rose-500/20 text-rose-700 dark:text-rose-400"}`}>
                    {e.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
