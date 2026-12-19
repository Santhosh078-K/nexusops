import { useCallback, useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { Cable, KeyRound, Power, RefreshCw, ShieldCheck, Terminal } from "lucide-react";
import { getToken } from "../services/api";

interface LinuxHost {
  id: number;
  hostname: string;
  ip_address: string;
  status: string;
  fingerprint_verified: boolean;
  fingerprint_sha256: string | null;
}

export function RemoteTerminalPage() {
  const [hosts, setHosts] = useState<LinuxHost[]>([]);
  const [selectedHostId, setSelectedHostId] = useState<number | null>(null);
  const [sshUser, setSshUser] = useState("ansible");
  const [sshPort, setSshPort] = useState(22);
  const [status, setStatus] = useState<"disconnected" | "connecting" | "connected">("disconnected");
  const [sessionUuid, setSessionUuid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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
    return res.json();
  };

  const loadHosts = useCallback(async () => {
    try {
      const data = await apiFetch("/api/terminal/hosts");
      setHosts(data);
      if (data.length > 0 && !selectedHostId) {
        setSelectedHostId(data[0].id);
      }
    } catch (e: any) {
      setError(e.message);
    }
  }, [selectedHostId]);

  useEffect(() => {
    loadHosts();
  }, [loadHosts]);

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
    term.writeln("NexusOps Secure SSH Terminal — Select a verified Linux host and click Connect.");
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
      wsRef.current?.close();
      term.dispose();
      xtermRef.current = null;
    };
  }, []);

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
    if (sshPort < 1 || sshPort > 65535) {
      setError("SSH port must be between 1 and 65535");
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

      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${proto}//${window.location.host}/ws/terminal/${res.session_uuid}?ticket=${encodeURIComponent(res.ws_ticket)}`;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      onDataDispRef.current?.dispose();
      onDataDispRef.current = xtermRef.current?.onData((data) => {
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
    } catch (e: any) {
      setError(e.message);
      setStatus("disconnected");
    }
  };

  const selectedHost = hosts.find((h) => h.id === selectedHostId) || null;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-400">
            <Terminal size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">Remote SSH Terminal</h1>
            <p className="text-xs text-slate-400">
              Authenticated AsyncSSH browser terminal with host-key fingerprint verification.
            </p>
          </div>
        </div>
        <button
          onClick={loadHosts}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 text-slate-200 text-xs border border-slate-700"
        >
          <RefreshCw size={13} /> Refresh Hosts
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
          {error}
        </div>
      )}

      <div className="p-4 rounded-xl bg-[#0b1324] border border-slate-800/80 flex flex-wrap items-center gap-3 text-xs">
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
          className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-white w-32"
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
                const ok = window.confirm(
                  `Verify SSH Host Key Fingerprint for ${selectedHost.hostname}:\n\n${inspected.fingerprint_sha256}\n\nConfirm this matches your out-of-band trusted source?`
                );
                if (!ok) return;
                await apiFetch(`/api/terminal/hosts/${selectedHost.id}/fingerprint/approve`, {
                  method: "POST",
                  body: JSON.stringify({
                    port: sshPort,
                    expected_fingerprint: inspected.fingerprint_sha256,
                    confirmed: true,
                  }),
                });
                await loadHosts();
              } catch (e: any) {
                setError(e.message);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-600/20 border border-amber-500/30 text-amber-300"
          >
            <KeyRound size={13} /> Inspect &amp; Approve Host Key
          </button>
        )}

        {status === "disconnected" ? (
          <button
            disabled={!selectedHost || !selectedHost.fingerprint_verified}
            onClick={handleConnect}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
          >
            <Cable size={13} /> Connect
          </button>
        ) : (
          <button
            onClick={handleDisconnect}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white font-medium"
          >
            <Power size={13} /> Disconnect
          </button>
        )}

        <span className="ml-auto flex items-center gap-1.5 text-[11px] text-slate-400">
          <ShieldCheck size={13} className={status === "connected" ? "text-emerald-400" : "text-slate-500"} />
          {status.toUpperCase()}
        </span>
      </div>

      <div className="p-2 rounded-xl bg-[#060b16] border border-slate-800">
        <div ref={termRef} className="h-[440px] w-full" />
      </div>
    </div>
  );
}
