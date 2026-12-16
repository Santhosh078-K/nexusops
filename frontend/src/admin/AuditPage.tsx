import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { getToken } from "../services/api";

export function AuditPage() {
  const [logs, setLogs] = useState<any[]>([]);
  const [checks, setChecks] = useState<any[]>([]);
  const [actionFilter, setActionFilter] = useState("");
  const [loading, setLoading] = useState(true);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const token = getToken();
      const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
      const qs = actionFilter ? `?action=${encodeURIComponent(actionFilter)}` : "";
      const [lRes, cRes] = await Promise.all([
        fetch(`/api/audit-logs${qs}`, { headers }),
        fetch("/api/compliance/summary", { headers }),
      ]);
      if (lRes.ok) setLogs(await lRes.json());
      if (cRes.ok) setChecks((await cRes.json()).checks || []);
    } finally {
      setLoading(false);
    }
  }, [actionFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <ShieldAlert size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">Audit Logs &amp; Compliance</h1>
            <p className="text-xs text-slate-400">
              Immutable security audit trail and measured infrastructure compliance.
            </p>
          </div>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700"
        >
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {checks.map((c) => (
          <div key={c.name} className="p-3.5 rounded-xl bg-[#0b1324] border border-slate-800/80 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-white flex items-center gap-1.5">
                <ShieldCheck size={14} className={c.status === "measured" ? "text-emerald-400" : "text-slate-500"} />
                {c.name}
              </span>
              <span className={`px-2 py-0.5 rounded text-[10px] ${c.status === "measured" ? "bg-emerald-500/20 text-emerald-400" : "bg-slate-800 text-slate-400"}`}>
                {c.status}
              </span>
            </div>
            <div className="text-[11px] text-slate-400 mt-1">{c.detail}</div>
          </div>
        ))}
      </div>

      <div className="p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 space-y-3">
        <input
          type="text"
          value={actionFilter}
          onChange={(e) => setActionFilter(e.target.value)}
          placeholder="Filter by action (e.g. LOGIN, SOFTWARE, JOB)..."
          className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-200 w-72"
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-400">
                <th className="pb-2">Timestamp</th>
                <th className="pb-2">Action</th>
                <th className="pb-2">Target</th>
                <th className="pb-2">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="py-2 text-slate-400">{new Date(l.timestamp).toLocaleString()}</td>
                  <td className="py-2 font-medium text-cyan-400">{l.action}</td>
                  <td className="py-2 text-white">{l.target || "—"}</td>
                  <td className="py-2 text-slate-400">{l.details || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
