import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Play,
  RefreshCw,
  Server,
  Settings,
  XCircle,
} from "lucide-react";
import { getToken } from "../services/api";
import type { User } from "../types";

interface MonitoringPageProps {
  user: User;
}

export function MonitoringPage({ user }: MonitoringPageProps) {
  const [config, setConfig] = useState<any>(null);
  const [dash, setDash] = useState<any>(null);
  const [hosts, setHosts] = useState<any[]>([]);
  const [problems, setProblems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const isAdmin = user.role === "administrator";
  const canOperate = isAdmin || user.role === "operator";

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
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Request failed");
    }
    if (res.status === 204) return null;
    return res.json();
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [c, d, h, p] = await Promise.all([
        apiFetch("/api/zabbix/config"),
        apiFetch("/api/zabbix/dashboard"),
        apiFetch("/api/zabbix/hosts"),
        apiFetch("/api/zabbix/problems"),
      ]);
      setConfig(c);
      setDash(d);
      setHosts(h);
      setProblems(p);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Zabbix data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <Activity size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Zabbix Infrastructure Monitoring</h1>
            <p className="text-xs text-nx-muted">
              {config?.is_connected
                ? `Connected to ${config.server_url} (API v${config.api_version})`
                : "Zabbix not connected — configure server URL and API token."}
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip text-nx-secondary text-xs border border-nx"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
          {isAdmin && (
            <button
              onClick={async () => {
                const server_url = window.prompt("Zabbix Server URL (e.g. https://zabbix.company.lan):");
                const api_token = window.prompt("Zabbix API Token:");
                if (server_url && api_token) {
                  try {
                    setError(null);
                    await apiFetch("/api/zabbix/config", {
                      method: "POST",
                      body: JSON.stringify({ server_url, api_token, verify_tls: true }),
                    });
                    await loadAll();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Failed to save Zabbix config");
                  }
                }
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium"
            >
              <Settings size={13} /> Configure Zabbix
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
          {error}
        </div>
      )}

      {dash && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="p-4 rounded-xl bg-nx-surface border border-nx">
            <div className="text-[11px] text-nx-muted">Monitored Hosts</div>
            <div className="text-xl font-bold text-nx-text mt-1">{dash.total_monitored_hosts}</div>
          </div>
          <div className="p-4 rounded-xl bg-nx-surface border border-emerald-500/20">
            <div className="text-[11px] text-nx-muted">Available</div>
            <div className="text-xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">{dash.available_hosts}</div>
          </div>
          <div className="p-4 rounded-xl bg-nx-surface border border-rose-500/20">
            <div className="text-[11px] text-nx-muted">Unavailable</div>
            <div className="text-xl font-bold text-rose-700 dark:text-rose-400 mt-1">{dash.unavailable_hosts}</div>
          </div>
          <div className="p-4 rounded-xl bg-nx-surface border border-amber-500/20">
            <div className="text-[11px] text-nx-muted">Active Problems</div>
            <div className="text-xl font-bold text-amber-700 dark:text-amber-400 mt-1">{dash.active_problems}</div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          <h3 className="text-xs font-semibold text-nx-text flex items-center gap-1.5">
            <Server size={14} className="text-blue-700 dark:text-blue-400" /> Synchronized Zabbix Hosts ({hosts.length})
          </h3>
          {hosts.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading Zabbix hosts..." : "No Zabbix hosts synchronized yet."}
            </div>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {hosts.map((h) => (
                <div key={h.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx flex justify-between text-xs">
                  <div>
                    <div className="font-semibold text-nx-text">{h.zabbix_host_name}</div>
                    <div className="text-[11px] text-nx-muted">
                      ID: {h.zabbix_host_id} • Mapped Inv ID: {h.inventory_host_id || "Unmatched"}
                    </div>
                  </div>
                  <span className={`px-2 py-0.5 rounded text-[10px] self-start ${h.availability === "available" ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400" : "bg-rose-500/20 text-rose-700 dark:text-rose-400"}`}>
                    {h.availability}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          <h3 className="text-xs font-semibold text-nx-text flex items-center gap-1.5">
            <AlertTriangle size={14} className="text-amber-700 dark:text-amber-400" /> Active Problems ({problems.length})
          </h3>
          {problems.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading Zabbix problems..." : "No active Zabbix problems."}
            </div>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {problems.map((p) => (
                <div key={p.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx flex justify-between items-center text-xs">
                  <div>
                    <div className="font-semibold text-nx-text">{p.problem_name}</div>
                    <div className="text-[11px] text-nx-muted">
                      Host: {p.hostname} • Severity: {p.severity} • {p.acknowledged ? "Acknowledged" : "Unacknowledged"}
                    </div>
                  </div>
                  {canOperate && !p.acknowledged && (
                    <button
                      onClick={async () => {
                        try {
                          setError(null);
                          await apiFetch(`/api/zabbix/problems/${p.id}/acknowledge`, {
                            method: "POST",
                            body: JSON.stringify({ message: "Acknowledged via NexusOps" }),
                          });
                          await loadAll();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : "Failed to acknowledge problem");
                        }
                      }}
                      className="px-2 py-1 rounded bg-amber-600/20 text-amber-700 dark:text-amber-300 text-[11px]"
                    >
                      Ack
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
