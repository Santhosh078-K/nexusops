import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  RefreshCw,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import { getToken } from "../services/api";

interface ReportExecutionItem {
  id: number;
  job_name: string;
  playbook_id: number | null;
  playbook_name: string;
  status: string;
  target_hosts: string;
  initiated_by: string;
  started_at: string | null;
  completed_at: string | null;
  execution_duration: number | null;
}

interface ReportSummary {
  total_runs: number;
  successful_runs: number;
  failed_runs: number;
  avg_duration: number;
  success_rate: number;
}

export function ReportsPage() {
  const [summary, setSummary] = useState<ReportSummary>({
    total_runs: 0,
    successful_runs: 0,
    failed_runs: 0,
    avg_duration: 0,
    success_rate: 0,
  });
  const [items, setItems] = useState<ReportExecutionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState("");
  const [hostFilter, setHostFilter] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [previewItem, setPreviewItem] = useState<ReportExecutionItem | null>(null);

  const buildQuery = useCallback(() => {
    const qs = new URLSearchParams();
    if (statusFilter) qs.set("status", statusFilter);
    if (hostFilter) qs.set("host", hostFilter);
    if (startDate) qs.set("start_date", new Date(`${startDate}T00:00:00`).toISOString());
    if (endDate) qs.set("end_date", new Date(`${endDate}T23:59:59.999`).toISOString());
    return qs.toString() ? `?${qs.toString()}` : "";
  }, [statusFilter, hostFilter, startDate, endDate]);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token = getToken();
      const res = await fetch(`/api/reports/executions${buildQuery()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error("Failed to load execution reports");
      const data = await res.json();
      setSummary(data.summary);
      setItems(data.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load reports");
    } finally {
      setLoading(false);
    }
  }, [buildQuery]);

  useEffect(() => {
    loadReports();
  }, [loadReports]);

  const downloadBlob = async (url: string, filename: string) => {
    const token = getToken();
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      setError(err.detail || "Failed to download report");
      return;
    }
    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(objUrl);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <FileText size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Reports &amp; Export Center</h1>
            <p className="text-xs text-nx-muted">
              Playbook execution history, CSV exports, and paginated PDF audit reports.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={loadReports}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary text-xs font-medium border border-nx"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
          <button
            onClick={() =>
              downloadBlob(`/api/reports/executions/export/csv${buildQuery()}`, "nexusops_executions.csv")
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
          >
            <FileSpreadsheet size={14} /> Export CSV
          </button>
          <button
            onClick={() =>
              downloadBlob(`/api/reports/executions/export/pdf${buildQuery()}`, "nexusops_executions_summary.pdf")
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
          >
            <Download size={14} /> Export Summary PDF
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
          {error}
        </div>
      )}

      {/* Summary KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="p-4 rounded-xl bg-nx-surface border border-nx">
          <div className="text-[11px] text-nx-muted flex items-center gap-1">
            <Terminal size={13} className="text-blue-700 dark:text-blue-400" /> Total Runs
          </div>
          <div className="text-xl font-bold text-nx-text mt-1">{summary.total_runs}</div>
        </div>
        <div className="p-4 rounded-xl bg-nx-surface border border-emerald-500/20">
          <div className="text-[11px] text-nx-muted flex items-center gap-1">
            <CheckCircle2 size={13} className="text-emerald-700 dark:text-emerald-400" /> Successful
          </div>
          <div className="text-xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">{summary.successful_runs}</div>
        </div>
        <div className="p-4 rounded-xl bg-nx-surface border border-rose-500/20">
          <div className="text-[11px] text-nx-muted flex items-center gap-1">
            <XCircle size={13} className="text-rose-700 dark:text-rose-400" /> Failed
          </div>
          <div className="text-xl font-bold text-rose-700 dark:text-rose-400 mt-1">{summary.failed_runs}</div>
        </div>
        <div className="p-4 rounded-xl bg-nx-surface border border-nx">
          <div className="text-[11px] text-nx-muted flex items-center gap-1">
            <Clock size={13} className="text-amber-700 dark:text-amber-400" /> Avg Duration
          </div>
          <div className="text-xl font-bold text-nx-text mt-1">{summary.avg_duration}s</div>
        </div>
        <div className="p-4 rounded-xl bg-nx-surface border border-nx">
          <div className="text-[11px] text-nx-muted">Success Rate</div>
          <div className="text-xl font-bold text-cyan-700 dark:text-cyan-400 mt-1">{summary.success_rate}%</div>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3 p-4 rounded-xl bg-nx-surface border border-nx text-xs">
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary"
        >
          <option value="">All Statuses</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
          <option value="running">Running</option>
          <option value="cancelled">Cancelled</option>
        </select>
        <input
          type="text"
          value={hostFilter}
          onChange={(e) => setHostFilter(e.target.value)}
          placeholder="Filter by host..."
          className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary"
        />
        <input
          type="date"
          value={startDate}
          onChange={(e) => setStartDate(e.target.value)}
          className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary"
        />
        <input
          type="date"
          value={endDate}
          onChange={(e) => setEndDate(e.target.value)}
          className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary"
        />
      </div>

      {/* Execution History Table */}
      <div className="p-4 rounded-xl bg-nx-surface border border-nx overflow-x-auto">
        {loading && items.length === 0 ? (
          <div className="py-10 text-center text-xs text-nx-muted">
            Loading execution reports...
          </div>
        ) : items.length === 0 ? (
          <div className="py-10 text-center text-xs text-nx-muted">
            No execution records match the selected filters.
          </div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-nx text-nx-muted">
                <th className="pb-2">ID</th>
                <th className="pb-2">Playbook</th>
                <th className="pb-2">Target</th>
                <th className="pb-2">Initiated By</th>
                <th className="pb-2">Status</th>
                <th className="pb-2">Duration</th>
                <th className="pb-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-nx-divider">
              {items.map((item) => (
                <tr key={item.id} className="hover:bg-nx-chip">
                  <td className="py-2.5 text-nx-secondary">#{item.id}</td>
                  <td className="py-2.5 font-medium text-nx-text">{item.playbook_name}</td>
                  <td className="py-2.5 text-nx-muted">{item.target_hosts}</td>
                  <td className="py-2.5 text-nx-secondary">{item.initiated_by}</td>
                  <td className="py-2.5">
                    <span
                      className={`px-2 py-0.5 rounded text-[10px] ${
                        item.status === "completed" || item.status === "success"
                          ? "bg-emerald-500/20 text-emerald-400"
                          : item.status === "failed"
                          ? "bg-rose-500/20 text-rose-400"
                          : item.status === "running"
                          ? "bg-blue-500/20 text-blue-300"
                          : "bg-nx-chip text-nx-secondary"
                      }`}
                    >
                      {item.status}
                    </span>
                  </td>
                  <td className="py-2.5 text-nx-muted">
                    {item.execution_duration != null ? `${item.execution_duration.toFixed(2)}s` : "—"}
                  </td>
                  <td className="py-2.5 text-right space-x-2">
                    <button
                      onClick={() => setPreviewItem(item)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-nx-chip hover:bg-nx-hover text-nx-secondary text-[11px]"
                    >
                      <Eye size={12} /> View
                    </button>
                    <button
                      onClick={() =>
                        downloadBlob(
                          `/api/reports/executions/${item.id}/pdf`,
                          `nexusops_execution_${item.id}.pdf`
                        )
                      }
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-blue-600/20 hover:bg-blue-600/30 text-blue-700 dark:text-blue-300 text-[11px]"
                    >
                      <Download size={12} /> PDF
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Preview Modal */}
      {previewItem && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-nx-surface border border-nx rounded-2xl p-6 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-nx-text">Execution #{previewItem.id}</h3>
              <button onClick={() => setPreviewItem(null)} className="text-nx-muted hover:text-nx-text">
                <X size={16} />
              </button>
            </div>
            <div><span className="text-nx-muted">Playbook:</span> {previewItem.playbook_name}</div>
            <div><span className="text-nx-muted">Status:</span> {previewItem.status}</div>
            <div><span className="text-nx-muted">Target Hosts:</span> {previewItem.target_hosts}</div>
            <div><span className="text-nx-muted">Initiated By:</span> {previewItem.initiated_by}</div>
            <div><span className="text-nx-muted">Started:</span> {previewItem.started_at || "—"}</div>
            <div><span className="text-nx-muted">Completed:</span> {previewItem.completed_at || "—"}</div>
          </div>
        </div>
      )}
    </div>
  );
}
