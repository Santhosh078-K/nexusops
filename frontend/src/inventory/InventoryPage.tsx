import { useCallback, useEffect, useState } from "react";
import {
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  HelpCircle,
  Monitor,
  RefreshCw,
  Search,
  Server,
  Terminal,
  Upload,
  Wifi,
  WifiOff,
} from "lucide-react";
import {
  fetchInventoryGroups,
  fetchInventoryHosts,
  fetchInventorySummary,
  pollConnectivityJob,
} from "../services/api";
import type { InventoryGroup, InventoryHost, InventorySummary } from "../types";
import { HostDetailView } from "./HostDetailView";
import { ImportInventoryModal } from "./ImportInventoryModal";

interface InventoryPageProps {
  initialSearch?: string;
}

export function InventoryPage({ initialSearch = "" }: InventoryPageProps) {
  const [summary, setSummary] = useState<InventorySummary | null>(null);
  const [groups, setGroups] = useState<InventoryGroup[]>([]);
  const [hosts, setHosts] = useState<InventoryHost[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);

  const [search, setSearch] = useState(initialSearch);

  useEffect(() => {
    setSearch(initialSearch);
    setPage(1);
  }, [initialSearch]);
  const [groupId, setGroupId] = useState<number | "">("");
  const [osFilter, setOsFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [connFilter, setConnFilter] = useState("");
  const [sortBy, setSortBy] = useState("hostname");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const pageSize = 15;

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [testingHostId, setTestingHostId] = useState<number | null>(null);
  const [selectedHostId, setSelectedHostId] = useState<number | null>(null);
  const [showImportModal, setShowImportModal] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, grpRes, hostRes] = await Promise.all([
        fetchInventorySummary(),
        fetchInventoryGroups(),
        fetchInventoryHosts({
          search,
          group_id: groupId,
          os: osFilter,
          status: statusFilter,
          connection_type: connFilter,
          sort_by: sortBy,
          sort_dir: sortDir,
          page,
          page_size: pageSize,
        }),
      ]);
      setSummary(sumRes);
      setGroups(grpRes);
      setHosts(hostRes.items);
      setTotal(hostRes.total);
      setTotalPages(hostRes.total_pages);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load inventory");
    } finally {
      setLoading(false);
    }
  }, [search, groupId, osFilter, statusFilter, connFilter, sortBy, sortDir, page]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir("asc");
    }
    setPage(1);
  };

  const handleQuickTest = async (hostId: number) => {
    setTestingHostId(hostId);
    try {
      await pollConnectivityJob(hostId);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connectivity test failed");
    } finally {
      setTestingHostId(null);
    }
  };

  if (selectedHostId !== null) {
    return (
      <HostDetailView
        hostId={selectedHostId}
        onBack={() => setSelectedHostId(null)}
        onHostUpdated={loadData}
      />
    );
  }

  const statCards = [
    { label: "Total Hosts", value: summary?.total_hosts ?? 0, icon: Server, color: "text-teal-400" },
    { label: "Linux Hosts", value: summary?.linux_hosts ?? 0, icon: Terminal, color: "text-sky-400" },
    { label: "Windows Hosts", value: summary?.windows_hosts ?? 0, icon: Monitor, color: "text-indigo-400" },
    { label: "Online", value: summary?.online_hosts ?? 0, icon: Wifi, color: "text-emerald-400" },
    { label: "Offline", value: summary?.offline_hosts ?? 0, icon: WifiOff, color: "text-red-400" },
    { label: "Unknown", value: summary?.unknown_hosts ?? 0, icon: HelpCircle, color: "text-slate-400" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-white">Inventory Management</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Manage Linux & Windows hosts, import Ansible INI inventories, and verify connectivity.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={loadData}
            className="px-3 py-2 rounded-lg bg-[#0a1120] border border-slate-800 text-slate-300 hover:text-white text-sm flex items-center gap-2"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            onClick={() => setShowImportModal(true)}
            className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium flex items-center gap-2"
          >
            <Upload className="w-4 h-4" />
            Import Inventory
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
        {statCards.map((c) => {
          const Icon = c.icon;
          return (
            <div
              key={c.label}
              className="p-4 rounded-xl bg-[#0a1120] border border-slate-800/80 flex items-center justify-between"
            >
              <div>
                <p className="text-xs text-slate-400">{c.label}</p>
                <p className="text-2xl font-semibold text-white mt-1">{c.value}</p>
              </div>
              <Icon className={`w-6 h-6 ${c.color}`} />
            </div>
          );
        })}
      </div>

      <div className="p-4 rounded-xl bg-[#0a1120] border border-slate-800/80 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search hostname, IP, OS..."
            className="w-full pl-9 pr-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200 focus:outline-none focus:border-teal-500"
          />
        </div>

        <select
          value={groupId}
          onChange={(e) => {
            setGroupId(e.target.value ? Number(e.target.value) : "");
            setPage(1);
          }}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All Groups</option>
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name} ({g.host_count})
            </option>
          ))}
        </select>

        <select
          value={osFilter}
          onChange={(e) => {
            setOsFilter(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All OS</option>
          <option value="linux">Linux</option>
          <option value="windows">Windows</option>
        </select>

        <select
          value={connFilter}
          onChange={(e) => {
            setConnFilter(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All Connections</option>
          <option value="ssh">SSH</option>
          <option value="winrm">WinRM</option>
        </select>

        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All Statuses</option>
          <option value="online">Online</option>
          <option value="offline">Offline</option>
          <option value="unknown">Unknown</option>
        </select>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-300 text-sm">
          {error}
        </div>
      )}

      <div className="rounded-xl bg-[#0a1120] border border-slate-800/80 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-[#060b16] text-xs text-slate-400 border-b border-slate-800">
              <tr>
                {[
                  { key: "hostname", label: "Hostname" },
                  { key: "ip_address", label: "IP Address" },
                  { key: "operating_system", label: "OS" },
                  { key: "os_version", label: "OS Version" },
                  { key: "connection_type", label: "Connection" },
                  { key: "group", label: "Group" },
                  { key: "status", label: "Status" },
                  { key: "last_checked", label: "Last Checked" },
                ].map((col) => (
                  <th
                    key={col.key}
                    onClick={() => col.key !== "group" && col.key !== "os_version" && handleSort(col.key)}
                    className="px-4 py-3 font-medium cursor-pointer hover:text-white select-none"
                  >
                    <span className="inline-flex items-center gap-1">
                      {col.label}
                      {col.key !== "group" && col.key !== "os_version" && (
                        <ArrowUpDown className="w-3 h-3 opacity-60" />
                      )}
                    </span>
                  </th>
                ))}
                <th className="px-4 py-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-slate-300">
              {loading && hosts.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-400">
                    Loading inventory hosts...
                  </td>
                </tr>
              ) : hosts.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-400">
                    No hosts found. Click &ldquo;Import Inventory&rdquo; to add hosts from an Ansible INI file.
                  </td>
                </tr>
              ) : (
                hosts.map((h) => (
                  <tr key={h.id} className="hover:bg-slate-800/30 transition">
                    <td className="px-4 py-3 font-medium text-white">
                      <button
                        onClick={() => setSelectedHostId(h.id)}
                        className="hover:text-teal-300 text-left"
                      >
                        {h.hostname}
                      </button>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">{h.ip_address}</td>
                    <td className="px-4 py-3">{h.operating_system || "—"}</td>
                    <td className="px-4 py-3 text-xs">{h.os_version || "—"}</td>
                    <td className="px-4 py-3 uppercase text-xs">{h.connection_type}</td>
                    <td className="px-4 py-3 text-xs">{h.group_name || "—"}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${
                          h.status === "online"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : h.status === "offline"
                            ? "bg-red-500/15 text-red-300"
                            : "bg-slate-700/60 text-slate-300"
                        }`}
                      >
                        {h.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-400">
                      {h.last_checked ? new Date(h.last_checked).toLocaleString() : "Never"}
                    </td>
                    <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                      <button
                        onClick={() => handleQuickTest(h.id)}
                        disabled={testingHostId === h.id}
                        className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 disabled:opacity-50"
                      >
                        {testingHostId === h.id ? "Testing..." : "Test"}
                      </button>
                      <button
                        onClick={() => setSelectedHostId(h.id)}
                        className="px-2.5 py-1 rounded-md bg-teal-500/15 hover:bg-teal-500/25 text-xs text-teal-300"
                      >
                        Details
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between px-4 py-3 border-t border-slate-800 bg-[#060b16] text-xs text-slate-400">
          <span>
            Showing {hosts.length} of {total} hosts (Page {page} of {totalPages})
          </span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1}
              className="p-1.5 rounded-lg bg-slate-800 text-slate-300 disabled:opacity-40"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <button
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
              className="p-1.5 rounded-lg bg-slate-800 text-slate-300 disabled:opacity-40"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>

      {showImportModal && (
        <ImportInventoryModal
          onClose={() => setShowImportModal(false)}
          onImported={loadData}
        />
      )}
    </div>
  );
}
