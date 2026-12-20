import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  CheckCircle2,
  Cpu,
  Globe,
  History,
  RefreshCw,
  Server,
  XCircle,
} from "lucide-react";
import {
  ConnectivityPollError,
  fetchHostDetail,
  pollConnectivityJob,
} from "../services/api";
import type { HostDetail } from "../types";

interface HostDetailViewProps {
  hostId: number;
  onBack: () => void;
  onHostUpdated: () => void;
}

export function HostDetailView({ hostId, onBack, onHostUpdated }: HostDetailViewProps) {
  const [host, setHost] = useState<HostDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [testing, setTesting] = useState(false);
  const [pendingJobId, setPendingJobId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [testBanner, setTestBanner] = useState<{ state: "ok" | "pending" | "error"; msg: string } | null>(null);

  const pollAbortRef = useRef<AbortController | null>(null);
  const testInFlightRef = useRef(false);
  const activeHostIdRef = useRef(hostId);

  const loadDetail = useCallback(async (targetHostId: number = hostId) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchHostDetail(targetHostId);
      if (activeHostIdRef.current !== targetHostId) return;
      setHost(data);
    } catch (err) {
      if (activeHostIdRef.current !== targetHostId) return;
      setError(err instanceof Error ? err.message : "Failed to load host details");
    } finally {
      if (activeHostIdRef.current === targetHostId) {
        setLoading(false);
      }
    }
  }, [hostId]);

  useEffect(() => {
    activeHostIdRef.current = hostId;
    setTestBanner(null);
    setPendingJobId(null);
    setTesting(false);
    testInFlightRef.current = false;
    loadDetail(hostId);

    return () => {
      if (pollAbortRef.current) {
        pollAbortRef.current.abort();
        pollAbortRef.current = null;
      }
      testInFlightRef.current = false;
    };
  }, [hostId, loadDetail]);

  const handleTest = async (resumeJobId?: number) => {
    if (testInFlightRef.current) return;
    testInFlightRef.current = true;
    const targetHostId = hostId;
    const ac = new AbortController();
    pollAbortRef.current = ac;

    setTesting(true);
    setTestBanner({
      state: "pending",
      msg: resumeJobId
        ? `Resuming check for connectivity job #${resumeJobId}...`
        : "Starting connectivity test...",
    });

    try {
      const job = await pollConnectivityJob(targetHostId, {
        jobId: resumeJobId,
        signal: ac.signal,
        onUpdate: (current) => {
          if (ac.signal.aborted || activeHostIdRef.current !== targetHostId) return;
          if (current.status === "queued" || current.status === "running") {
            setPendingJobId(current.id);
            setTestBanner({
              state: "pending",
              msg: `Connectivity job #${current.id} is ${current.status}...`,
            });
          }
        },
      });
      if (ac.signal.aborted || activeHostIdRef.current !== targetHostId) return;
      setPendingJobId(null);
      setTestBanner({
        state: job.status === "successful" ? "ok" : "error",
        msg: job.error_message || `Connectivity job #${job.id} ${job.status}`,
      });
      await loadDetail(targetHostId);
      onHostUpdated();
    } catch (err) {
      if (err instanceof ConnectivityPollError && err.code === "aborted") {
        return;
      }
      if (ac.signal.aborted || activeHostIdRef.current !== targetHostId) return;
      if (err instanceof ConnectivityPollError) {
        const nextJobId = err.job?.id ?? resumeJobId ?? null;
        setPendingJobId(nextJobId);
        setTestBanner({
          state: err.code === "timeout" ? "pending" : "error",
          msg:
            err.code === "timeout"
              ? `${err.message} Click "Resume Checking" to keep polling the same job.`
              : `Network error checking connectivity job${nextJobId ? ` #${nextJobId}` : ""}: ${err.message}`,
        });
      } else {
        setTestBanner({
          state: "error",
          msg: err instanceof Error ? err.message : "Connectivity test failed",
        });
      }
    } finally {
      if (pollAbortRef.current === ac) {
        pollAbortRef.current = null;
      }
      if (activeHostIdRef.current === targetHostId) {
        testInFlightRef.current = false;
        setTesting(false);
      }
    }
  };

  if (loading) {
    return (
      <div className="p-8 rounded-xl bg-[#0a1120] border border-slate-800/80 text-center text-slate-400 text-sm">
        Loading host details...
      </div>
    );
  }

  if (error || !host) {
    return (
      <div className="p-6 rounded-xl bg-[#0a1120] border border-red-500/30 text-red-300 space-y-3">
        <p className="text-sm">{error || "Host not found"}</p>
        <button
          onClick={onBack}
          className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs hover:bg-slate-700"
        >
          Back to Inventory
        </button>
      </div>
    );
  }

  const facts = host.facts || {};
  const defaultIpv4 = facts.ansible_default_ipv4 as Record<string, unknown> | undefined;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="p-2 rounded-lg bg-[#0a1120] border border-slate-800 text-slate-400 hover:text-white"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5">
              <h2 className="text-xl font-semibold text-white">{host.hostname}</h2>
              <span
                className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${
                  host.status === "online"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : host.status === "offline"
                    ? "bg-red-500/15 text-red-300"
                    : "bg-slate-700/60 text-slate-300"
                }`}
              >
                {host.status}
              </span>
            </div>
            <p className="text-xs text-slate-400 font-mono mt-0.5">{host.ip_address}</p>
          </div>
        </div>

        <button
          onClick={() => handleTest(pendingJobId ?? undefined)}
          disabled={testing}
          className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium flex items-center gap-2 disabled:opacity-50"
        >
          <RefreshCw className={`w-4 h-4 ${testing ? "animate-spin" : ""}`} />
          {testing
            ? "Testing..."
            : pendingJobId
            ? `Resume Checking Job #${pendingJobId}`
            : `Test ${host.connection_type.toUpperCase()} Connectivity`}
        </button>
      </div>

      {testBanner && (
        <div
          className={`p-3.5 rounded-xl border text-sm flex flex-wrap items-center justify-between gap-2.5 ${
            testBanner.state === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : testBanner.state === "pending"
              ? "bg-amber-500/10 border-amber-500/30 text-amber-200"
              : "bg-red-500/10 border-red-500/30 text-red-300"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {testBanner.state === "ok" ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : testBanner.state === "pending" ? (
              <RefreshCw className={`w-4 h-4 shrink-0 ${testing ? "animate-spin" : ""}`} />
            ) : (
              <XCircle className="w-4 h-4 shrink-0" />
            )}
            <span>{testBanner.msg}</span>
          </div>
          {!testing && pendingJobId && (
            <button
              type="button"
              onClick={() => handleTest(pendingJobId)}
              className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs font-medium"
            >
              Resume Checking
            </button>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Server className="w-4 h-4 text-teal-400" />
            Host Information
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-400">Group</dt>
              <dd className="text-slate-200">{host.group_name || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Connection Type</dt>
              <dd className="text-slate-200 uppercase">{host.connection_type}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Ansible Port</dt>
              <dd className="text-slate-200">{host.ansible_port ?? "Default"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Ansible User</dt>
              <dd className="text-slate-200">{host.ansible_user || "Default"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Last Checked</dt>
              <dd className="text-slate-200">
                {host.last_checked ? new Date(host.last_checked).toLocaleString() : "Never"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Cpu className="w-4 h-4 text-sky-400" />
            OS Information (Collected Facts)
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-400">Operating System</dt>
              <dd className="text-slate-200">{host.operating_system || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">OS Version</dt>
              <dd className="text-slate-200">{host.os_version || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Kernel</dt>
              <dd className="text-slate-200">{String(facts.ansible_kernel ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Architecture</dt>
              <dd className="text-slate-200">{String(facts.ansible_architecture ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Memory / vCPUs</dt>
              <dd className="text-slate-200">
                {facts.ansible_memtotal_mb
                  ? `${facts.ansible_memtotal_mb} MB / ${facts.ansible_processor_vcpus ?? "?"} vCPU`
                  : "—"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Globe className="w-4 h-4 text-indigo-400" />
            Network Information (Collected Facts)
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-slate-400">FQDN</dt>
              <dd className="text-slate-200">{String(facts.ansible_fqdn ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Default IPv4</dt>
              <dd className="text-slate-200 font-mono">
                {defaultIpv4?.address ? String(defaultIpv4.address) : host.ip_address}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Interface</dt>
              <dd className="text-slate-200">
                {defaultIpv4?.interface ? String(defaultIpv4.interface) : "—"}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-400">Interfaces</dt>
              <dd className="text-slate-200 truncate max-w-[180px]">
                {Array.isArray(facts.ansible_interfaces)
                  ? (facts.ansible_interfaces as string[]).join(", ")
                  : "—"}
              </dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Activity className="w-4 h-4 text-teal-400" />
            Connectivity Check History
          </div>
          {host.connectivity_history.length === 0 ? (
            <p className="text-xs text-slate-400">No connectivity checks recorded yet.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {host.connectivity_history.map((c) => (
                <div
                  key={c.id}
                  className="p-3 rounded-lg bg-[#060b16] border border-slate-800/70 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between">
                    <span
                      className={`font-medium ${
                        c.status === "online" ? "text-emerald-300" : "text-red-300"
                      }`}
                    >
                      {c.status.toUpperCase()} {c.error_type ? `(${c.error_type})` : ""}
                    </span>
                    <span className="text-slate-400">
                      {new Date(c.checked_at).toLocaleString()}
                    </span>
                  </div>
                  {c.message && <p className="text-slate-300">{c.message}</p>}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <History className="w-4 h-4 text-sky-400" />
            Automation History
          </div>
          {host.automation_history.length === 0 ? (
            <p className="text-xs text-slate-400">No playbook runs recorded for this host yet.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {host.automation_history.map((a) => (
                <div
                  key={a.job_id}
                  className="p-3 rounded-lg bg-[#060b16] border border-slate-800/70 text-xs flex items-center justify-between"
                >
                  <div>
                    <div className="font-medium text-slate-200">
                      {a.playbook_name || `Job #${a.job_id}`}
                    </div>
                    <div className="text-slate-400">
                      {a.started_at ? new Date(a.started_at).toLocaleString() : "—"}
                    </div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                      a.failed
                        ? "bg-red-500/15 text-red-300"
                        : "bg-emerald-500/15 text-emerald-300"
                    }`}
                  >
                    {a.status}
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
