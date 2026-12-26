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
      <div className="p-8 rounded-xl bg-nx-surface border border-nx text-center text-nx-muted text-sm">
        Loading host details...
      </div>
    );
  }

  if (error || !host) {
    return (
      <div className="p-6 rounded-xl bg-nx-surface border border-red-500/30 text-red-300 space-y-3">
        <p className="text-sm">{error || "Host not found"}</p>
        <button
          onClick={onBack}
          className="px-3 py-1.5 rounded-lg bg-nx-chip text-nx-secondary text-xs hover:bg-nx-hover"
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
            className="p-2 rounded-lg bg-nx-surface border border-nx text-nx-muted hover:text-nx-text"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5">
              <h2 className="text-xl font-semibold text-nx-text">{host.hostname}</h2>
              <span
                className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${
                  host.status === "online"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : host.status === "offline"
                    ? "bg-red-500/15 text-red-300"
                    : "bg-slate-700/60 text-nx-secondary"
                }`}
              >
                {host.status}
              </span>
            </div>
            <p className="text-xs text-nx-muted font-mono mt-0.5">{host.ip_address}</p>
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
              className="px-3 py-1 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-text text-xs font-medium"
            >
              Resume Checking
            </button>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
            <Server className="w-4 h-4 text-teal-400" />
            Host Information
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-nx-muted">Group</dt>
              <dd className="text-nx-secondary">{host.group_name || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Connection Type</dt>
              <dd className="text-nx-secondary uppercase">{host.connection_type}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Ansible Port</dt>
              <dd className="text-nx-secondary">{host.ansible_port ?? "Default"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Ansible User</dt>
              <dd className="text-nx-secondary">{host.ansible_user || "Default"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Last Checked</dt>
              <dd className="text-nx-secondary">
                {host.last_checked ? new Date(host.last_checked).toLocaleString() : "Never"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
            <Cpu className="w-4 h-4 text-sky-700 dark:text-sky-400" />
            OS Information (Collected Facts)
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-nx-muted">Operating System</dt>
              <dd className="text-nx-secondary">{host.operating_system || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">OS Version</dt>
              <dd className="text-nx-secondary">{host.os_version || "—"}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Kernel</dt>
              <dd className="text-nx-secondary">{String(facts.ansible_kernel ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Architecture</dt>
              <dd className="text-nx-secondary">{String(facts.ansible_architecture ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Memory / vCPUs</dt>
              <dd className="text-nx-secondary">
                {facts.ansible_memtotal_mb
                  ? `${facts.ansible_memtotal_mb} MB / ${facts.ansible_processor_vcpus ?? "?"} vCPU`
                  : "—"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
            <Globe className="w-4 h-4 text-indigo-700 dark:text-indigo-400" />
            Network Information (Collected Facts)
          </div>
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-nx-muted">FQDN</dt>
              <dd className="text-nx-secondary">{String(facts.ansible_fqdn ?? "—")}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Default IPv4</dt>
              <dd className="text-nx-secondary font-mono">
                {defaultIpv4?.address ? String(defaultIpv4.address) : host.ip_address}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Interface</dt>
              <dd className="text-nx-secondary">
                {defaultIpv4?.interface ? String(defaultIpv4.interface) : "—"}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-nx-muted">Interfaces</dt>
              <dd className="text-nx-secondary truncate max-w-[180px]">
                {Array.isArray(facts.ansible_interfaces)
                  ? (facts.ansible_interfaces as string[]).join(", ")
                  : "—"}
              </dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
            <Activity className="w-4 h-4 text-teal-400" />
            Connectivity Check History
          </div>
          {host.connectivity_history.length === 0 ? (
            <p className="text-xs text-nx-muted">No connectivity checks recorded yet.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {host.connectivity_history.map((c) => (
                <div
                  key={c.id}
                  className="p-3 rounded-lg bg-nx-subtle border border-nx text-xs space-y-1"
                >
                  <div className="flex items-center justify-between">
                    <span
                      className={`font-medium ${
                        c.status === "online" ? "text-emerald-300" : "text-red-300"
                      }`}
                    >
                      {c.status.toUpperCase()} {c.error_type ? `(${c.error_type})` : ""}
                    </span>
                    <span className="text-nx-muted">
                      {new Date(c.checked_at).toLocaleString()}
                    </span>
                  </div>
                  {c.message && <p className="text-nx-secondary">{c.message}</p>}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="p-5 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-nx-text">
            <History className="w-4 h-4 text-sky-700 dark:text-sky-400" />
            Automation History
          </div>
          {host.automation_history.length === 0 ? (
            <p className="text-xs text-nx-muted">No playbook runs recorded for this host yet.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {host.automation_history.map((a) => (
                <div
                  key={a.job_id}
                  className="p-3 rounded-lg bg-nx-subtle border border-nx text-xs flex items-center justify-between"
                >
                  <div>
                    <div className="font-medium text-nx-secondary">
                      {a.playbook_name || `Job #${a.job_id}`}
                    </div>
                    <div className="text-nx-muted">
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
