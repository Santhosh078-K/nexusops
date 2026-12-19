import React, { useCallback, useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import {
  ClipboardCopy,
  ClipboardPaste,
  Eraser,
  Maximize2,
  Minimize2,
  Plus,
  Power,
  RefreshCw,
  RotateCcw,
  Terminal,
  X,
} from "lucide-react";
import {
  formatDuration,
  remoteApiFetch,
  type LinuxHost,
  type SshProfile,
  type TerminalLaunchRequest,
  type TerminalSessionRecord,
} from "./types";

type TermThemeKey = "dark" | "slate" | "light";

const TERM_THEMES: Record<TermThemeKey, { background: string; foreground: string; cursor: string }> = {
  dark: { background: "#060b16", foreground: "#e2e8f0", cursor: "#60a5fa" },
  slate: { background: "#0f172a", foreground: "#f1f5f9", cursor: "#38bdf8" },
  light: { background: "#f8fafc", foreground: "#0f172a", cursor: "#2563eb" },
};

interface TerminalTabItem {
  id: string;
  label: string;
  hostId: number;
  profileId?: number | null;
  hostname: string;
  sshUsername: string;
  sshPort: number;
  fontSize: number;
  theme: TermThemeKey;
  status: "connecting" | "connected" | "disconnected" | "error";
  sessionUuid: string | null;
  startedAtMs: number;
  lastError: string | null;
  reconnectSeq: number;
}

interface SingleTerminalPaneProps {
  tab: TerminalTabItem;
  isActive: boolean;
  onStatusChange: (
    tabId: string,
    patch: Partial<Pick<TerminalTabItem, "status" | "sessionUuid" | "lastError" | "startedAtMs">>
  ) => void;
  onTermReady: (tabId: string, api: { clear: () => void; copy: () => Promise<void>; paste: () => Promise<void>; fit: () => void }) => void;
}

function SingleTerminalPane({
  tab,
  isActive,
  onStatusChange,
  onTermReady,
}: SingleTerminalPaneProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const xtermRef = useRef<XTerm | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const onDataDispRef = useRef<{ dispose: () => void } | null>(null);

  const cleanupConnection = useCallback(() => {
    if (onDataDispRef.current) {
      onDataDispRef.current.dispose();
      onDataDispRef.current = null;
    }
    if (wsRef.current) {
      try {
        wsRef.current.onopen = null;
        wsRef.current.onmessage = null;
        wsRef.current.onerror = null;
        wsRef.current.onclose = null;
        if (wsRef.current.readyState === WebSocket.OPEN || wsRef.current.readyState === WebSocket.CONNECTING) {
          wsRef.current.close();
        }
      } catch {
        // ignore close errors
      }
      wsRef.current = null;
    }
  }, []);

  // Create xterm instance once per tab
  useEffect(() => {
    if (!containerRef.current || xtermRef.current) return;
    const term = new XTerm({
      cursorBlink: true,
      fontSize: tab.fontSize,
      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
      theme: TERM_THEMES[tab.theme],
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(containerRef.current);
    fitAddon.fit();

    term.attachCustomKeyEventHandler((ev) => {
      if (ev.type === "keydown" && ev.ctrlKey && ev.shiftKey && ev.key.toLowerCase() === "c") {
        const sel = term.getSelection();
        if (sel) navigator.clipboard?.writeText(sel).catch(() => {});
        return false;
      }
      if (ev.type === "keydown" && ev.ctrlKey && ev.shiftKey && ev.key.toLowerCase() === "v") {
        navigator.clipboard?.readText().then((txt) => {
          if (txt && wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(txt);
          }
        }).catch(() => {});
        return false;
      }
      return true;
    });

    xtermRef.current = term;
    fitRef.current = fitAddon;

    onTermReady(tab.id, {
      clear: () => term.clear(),
      copy: async () => {
        const sel = term.getSelection();
        if (sel) await navigator.clipboard?.writeText(sel);
      },
      paste: async () => {
        const txt = await navigator.clipboard?.readText();
        if (txt && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(txt);
        }
      },
      fit: () => {
        try {
          fitAddon.fit();
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(
              JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows })
            );
          }
        } catch {
          // ignore hidden container fit
        }
      },
    });

    const onResize = () => {
      try {
        fitAddon.fit();
        if (wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(
            JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows })
          );
        }
      } catch {
        // ignore
      }
    };
    window.addEventListener("resize", onResize);

    return () => {
      window.removeEventListener("resize", onResize);
      cleanupConnection();
      term.dispose();
      xtermRef.current = null;
      fitRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Live font & theme updates
  useEffect(() => {
    const term = xtermRef.current;
    if (!term) return;
    term.options.fontSize = tab.fontSize;
    term.options.theme = TERM_THEMES[tab.theme];
    if (isActive) {
      setTimeout(() => {
        try {
          fitRef.current?.fit();
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(
              JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows })
            );
          }
        } catch {
          // ignore
        }
      }, 40);
    }
  }, [tab.fontSize, tab.theme, isActive]);

  // Connect / reconnect effect
  useEffect(() => {
    let cancelled = false;
    const term = xtermRef.current;
    if (!term) return;

    const connect = async () => {
      cleanupConnection();
      onStatusChange(tab.id, { status: "connecting", lastError: null, startedAtMs: Date.now() });
      term.writeln(`\r\n\x1b[36m[NexusOps] Connecting to ${tab.sshUsername}@${tab.hostname}:${tab.sshPort}...\x1b[0m`);

      try {
        const res = tab.profileId
          ? await remoteApiFetch<{ session_uuid: string; ws_ticket: string }>(
              `/api/terminal/profiles/${tab.profileId}/connect`,
              { method: "POST" }
            )
          : await remoteApiFetch<{ session_uuid: string; ws_ticket: string }>(
              "/api/terminal/sessions",
              {
                method: "POST",
                body: JSON.stringify({
                  host_id: tab.hostId,
                  ssh_username: tab.sshUsername,
                  ssh_port: tab.sshPort,
                }),
              }
            );

        if (cancelled) return;
        onStatusChange(tab.id, { sessionUuid: res.session_uuid });

        const proto = window.location.protocol === "https:" ? "wss" : "ws";
        const wsUrl = `${proto}://${window.location.host}/ws/terminal/${res.session_uuid}?ticket=${encodeURIComponent(
          res.ws_ticket
        )}`;
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onmessage = (ev) => {
          const text = typeof ev.data === "string" ? ev.data : "";
          term.write(text);
          if (text.includes("[NexusOps] Connected to ")) {
            onStatusChange(tab.id, { status: "connected", lastError: null, startedAtMs: Date.now() });
            fitRef.current?.fit();
            ws.send(JSON.stringify({ resize: { cols: term.cols, rows: term.rows } }));
            onDataDispRef.current?.dispose();
            onDataDispRef.current = term.onData((data) => {
              if (ws.readyState === WebSocket.OPEN) {
                ws.send(data);
              }
            });
            term.focus();
          } else if (
            text.includes("[NexusOps Security]") ||
            text.includes("[NexusOps] SSH authentication or connection failed")
          ) {
            onStatusChange(tab.id, { status: "error", lastError: text.trim() });
          }
        };

        ws.onerror = () => {
          if (!cancelled) {
            onStatusChange(tab.id, { status: "error", lastError: "WebSocket transport error" });
          }
        };

        ws.onclose = () => {
          onDataDispRef.current?.dispose();
          onDataDispRef.current = null;
          if (!cancelled) {
            onStatusChange(tab.id, { status: "disconnected" });
            term.writeln("\r\n\x1b[33m[NexusOps] Session closed.\x1b[0m");
          }
        };
      } catch (err: any) {
        if (!cancelled) {
          term.writeln(`\r\n\x1b[31m[Error] ${err.message}\x1b[0m`);
          onStatusChange(tab.id, { status: "error", lastError: err.message });
        }
      }
    };

    connect();
    return () => {
      cancelled = true;
      cleanupConnection();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab.reconnectSeq]);

  return (
    <div
      ref={containerRef}
      className={`w-full h-full min-h-[420px] ${isActive ? "block" : "hidden"}`}
    />
  );
}

interface TerminalSessionsTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  launchRequest: TerminalLaunchRequest | null;
  onConsumeLaunch: () => void;
  onActiveCountChange: (count: number) => void;
}

export function TerminalSessionsTab({
  hosts,
  profiles,
  launchRequest,
  onConsumeLaunch,
  onActiveCountChange,
}: TerminalSessionsTabProps) {
  const [tabs, setTabs] = useState<TerminalTabItem[]>([]);
  const [activeTabId, setActiveTabId] = useState<string | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [tick, setTick] = useState(0);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState<TerminalSessionRecord[]>([]);

  // Quick-connect picker
  const [quickSource, setQuickSource] = useState<string>("");
  const [quickUser, setQuickUser] = useState("ansible");
  const [quickPort, setQuickPort] = useState(22);

  const termApisRef = useRef<
    Record<string, { clear: () => void; copy: () => Promise<void>; paste: () => Promise<void>; fit: () => void }>
  >({});

  const verifiedHosts = hosts.filter((h) => h.fingerprint_verified);

  const openTab = useCallback((opts: Omit<TerminalLaunchRequest, "requestId">) => {
    const id = `term-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const newTab: TerminalTabItem = {
      id,
      label: opts.label,
      hostId: opts.hostId,
      profileId: opts.profileId ?? null,
      hostname: opts.hostname,
      sshUsername: opts.sshUsername,
      sshPort: opts.sshPort,
      fontSize: opts.fontSize ?? 13,
      theme: "dark",
      status: "connecting",
      sessionUuid: null,
      startedAtMs: Date.now(),
      lastError: null,
      reconnectSeq: 0,
    };
    setTabs((prev) => [...prev, newTab]);
    setActiveTabId(id);
  }, []);

  useEffect(() => {
    if (!launchRequest) return;
    openTab(launchRequest);
    onConsumeLaunch();
  }, [launchRequest, openTab, onConsumeLaunch]);

  useEffect(() => {
    const count = tabs.filter((t) => t.status === "connected" || t.status === "connecting").length;
    onActiveCountChange(count);
  }, [tabs, onActiveCountChange]);

  useEffect(() => {
    const interval = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(interval);
  }, []);

  const loadHistory = useCallback(async () => {
    try {
      const data = await remoteApiFetch<TerminalSessionRecord[]>("/api/terminal/sessions?limit=50");
      setHistory(data);
    } catch {
      // ignore transient error
    }
  }, []);

  useEffect(() => {
    if (showHistory) loadHistory();
  }, [showHistory, loadHistory]);

  const handleStatusChange = useCallback(
    (
      tabId: string,
      patch: Partial<Pick<TerminalTabItem, "status" | "sessionUuid" | "lastError" | "startedAtMs">>
    ) => {
      setTabs((prev) => prev.map((t) => (t.id === tabId ? { ...t, ...patch } : t)));
    },
    []
  );

  const handleTermReady = useCallback(
    (
      tabId: string,
      api: { clear: () => void; copy: () => Promise<void>; paste: () => Promise<void>; fit: () => void }
    ) => {
      termApisRef.current[tabId] = api;
    },
    []
  );

  const disconnectTab = async (tab: TerminalTabItem) => {
    if (tab.sessionUuid) {
      await remoteApiFetch(`/api/terminal/sessions/${tab.sessionUuid}/close`, {
        method: "POST",
      }).catch(() => {});
    }
    setTabs((prev) =>
      prev.map((t) => (t.id === tab.id ? { ...t, status: "disconnected" } : t))
    );
  };

  const closeTab = async (tab: TerminalTabItem) => {
    if (tab.sessionUuid && (tab.status === "connected" || tab.status === "connecting")) {
      await remoteApiFetch(`/api/terminal/sessions/${tab.sessionUuid}/close`, {
        method: "POST",
      }).catch(() => {});
    }
    delete termApisRef.current[tab.id];
    setTabs((prev) => {
      const next = prev.filter((t) => t.id !== tab.id);
      if (activeTabId === tab.id) {
        setActiveTabId(next.length > 0 ? next[next.length - 1].id : null);
      }
      return next;
    });
  };

  const handleQuickConnect = (e: React.FormEvent) => {
    e.preventDefault();
    if (!quickSource) return;
    if (quickSource.startsWith("p:")) {
      const pid = Number(quickSource.slice(2));
      const p = profiles.find((x) => x.id === pid);
      if (!p) return;
      openTab({
        hostId: p.host_id,
        profileId: p.id,
        label: p.name,
        hostname: p.hostname || `host#${p.host_id}`,
        sshUsername: p.ssh_username,
        sshPort: p.ssh_port,
        fontSize: p.font_size,
      });
    } else if (quickSource.startsWith("h:")) {
      const hid = Number(quickSource.slice(2));
      const h = verifiedHosts.find((x) => x.id === hid);
      if (!h) return;
      openTab({
        hostId: h.id,
        profileId: null,
        label: `${quickUser}@${h.hostname}`,
        hostname: h.hostname,
        sshUsername: quickUser,
        sshPort: quickPort,
      });
    }
  };

  const activeTab = tabs.find((t) => t.id === activeTabId) || null;
  const isHostQuick = quickSource.startsWith("h:");

  useEffect(() => {
    if (activeTabId) {
      setTimeout(() => termApisRef.current[activeTabId]?.fit(), 50);
    }
  }, [activeTabId, fullscreen]);

  return (
    <div
      className={
        fullscreen
          ? "fixed inset-0 z-50 bg-[#060b16] p-4 flex flex-col gap-3"
          : "space-y-3"
      }
    >
      {/* Quick Connect Bar */}
      <form
        onSubmit={handleQuickConnect}
        className="flex flex-wrap items-center gap-2 p-3 rounded-xl bg-[#0b1324] border border-slate-800/80 text-xs"
      >
        <select
          value={quickSource}
          onChange={(e) => setQuickSource(e.target.value)}
          className="flex-1 min-w-[220px] px-3 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
        >
          <option value="">Select saved SSH profile or verified host...</option>
          {profiles.filter((p) => p.fingerprint_verified).length > 0 && (
            <optgroup label="Saved SSH Profiles">
              {profiles
                .filter((p) => p.fingerprint_verified)
                .map((p) => (
                  <option key={`p:${p.id}`} value={`p:${p.id}`}>
                    {p.name} ({p.ssh_username}@{p.hostname}:{p.ssh_port})
                  </option>
                ))}
            </optgroup>
          )}
          {verifiedHosts.length > 0 && (
            <optgroup label="Verified Hosts (Control-Node Key)">
              {verifiedHosts.map((h) => (
                <option key={`h:${h.id}`} value={`h:${h.id}`}>
                  {h.hostname} ({h.ip_address})
                </option>
              ))}
            </optgroup>
          )}
        </select>

        {isHostQuick && (
          <>
            <input
              value={quickUser}
              onChange={(e) => setQuickUser(e.target.value)}
              placeholder="username"
              className="w-28 px-2.5 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
            <input
              type="number"
              min={1}
              max={65535}
              value={quickPort}
              onChange={(e) => setQuickPort(Number(e.target.value))}
              className="w-20 px-2.5 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
          </>
        )}

        <button
          type="submit"
          disabled={!quickSource}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
        >
          <Plus size={13} /> Open Tab
        </button>

        <button
          type="button"
          onClick={() => setShowHistory((v) => !v)}
          className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
        >
          {showHistory ? "Hide History" : "Session History"}
        </button>
      </form>

      {/* Tabbed Terminal Container */}
      <div className="flex flex-col flex-1 min-h-0 rounded-xl bg-[#060b16] border border-slate-800/90 overflow-hidden">
        {/* Tabs Strip */}
        <div className="flex items-center justify-between gap-2 bg-[#0b1324] border-b border-slate-800 px-2 py-1.5 overflow-x-auto">
          <div className="flex items-center gap-1 min-w-0">
            {tabs.length === 0 ? (
              <span className="px-2 py-1 text-[11px] text-slate-500">
                No active terminal tabs
              </span>
            ) : (
              tabs.map((t) => {
                const isAct = t.id === activeTabId;
                const dotColor =
                  t.status === "connected"
                    ? "bg-emerald-400"
                    : t.status === "connecting"
                    ? "bg-amber-400 animate-pulse"
                    : t.status === "error"
                    ? "bg-rose-400"
                    : "bg-slate-500";
                return (
                  <div
                    key={t.id}
                    onClick={() => setActiveTabId(t.id)}
                    className={`group flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs cursor-pointer transition-colors shrink-0 ${
                      isAct
                        ? "bg-[#060b16] text-white border border-slate-700"
                        : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/40"
                    }`}
                  >
                    <span className={`h-2 w-2 rounded-full ${dotColor}`} />
                    <span className="max-w-[160px] truncate">{t.label}</span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        closeTab(t);
                      }}
                      className="text-slate-500 hover:text-rose-400"
                      title="Close tab"
                    >
                      <X size={12} />
                    </button>
                  </div>
                );
              })
            )}
          </div>

          {/* Active Tab Controls */}
          {activeTab && (
            <div className="flex items-center gap-1.5 text-[11px] shrink-0">
              <span className="hidden sm:inline text-slate-400 font-mono pr-1">
                {activeTab.status === "connected"
                  ? formatDuration((Date.now() - activeTab.startedAtMs) / 1000 + tick * 0)
                  : activeTab.status}
              </span>
              <select
                value={activeTab.theme}
                onChange={(e) =>
                  setTabs((prev) =>
                    prev.map((t) =>
                      t.id === activeTab.id ? { ...t, theme: e.target.value as TermThemeKey } : t
                    )
                  )
                }
                aria-label="Terminal theme"
                className="px-2 py-1 rounded bg-slate-800 border border-slate-700 text-slate-200"
              >
                <option value="dark">Dark</option>
                <option value="slate">Slate</option>
                <option value="light">Light</option>
              </select>
              <button
                onClick={() =>
                  setTabs((prev) =>
                    prev.map((t) =>
                      t.id === activeTab.id ? { ...t, fontSize: Math.max(10, t.fontSize - 1) } : t
                    )
                  )
                }
                title="Decrease font size"
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                A-
              </button>
              <button
                onClick={() =>
                  setTabs((prev) =>
                    prev.map((t) =>
                      t.id === activeTab.id ? { ...t, fontSize: Math.min(24, t.fontSize + 1) } : t
                    )
                  )
                }
                title="Increase font size"
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                A+
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.copy()}
                title="Copy selection (Ctrl+Shift+C)"
                className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              >
                <ClipboardCopy size={13} />
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.paste()}
                title="Paste (Ctrl+Shift+V)"
                className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              >
                <ClipboardPaste size={13} />
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.clear()}
                title="Clear terminal"
                className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              >
                <Eraser size={13} />
              </button>
              <button
                onClick={() =>
                  setTabs((prev) =>
                    prev.map((t) =>
                      t.id === activeTab.id ? { ...t, reconnectSeq: t.reconnectSeq + 1 } : t
                    )
                  )
                }
                title="Reconnect"
                className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-blue-300"
              >
                <RotateCcw size={13} />
              </button>
              {activeTab.status === "connected" || activeTab.status === "connecting" ? (
                <button
                  onClick={() => disconnectTab(activeTab)}
                  title="Disconnect"
                  className="p-1.5 rounded bg-rose-600/80 hover:bg-rose-600 text-white"
                >
                  <Power size={13} />
                </button>
              ) : null}
              <button
                onClick={() => setFullscreen((v) => !v)}
                title={fullscreen ? "Exit fullscreen" : "Fullscreen"}
                className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              >
                {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              </button>
            </div>
          )}
        </div>

        {/* Panes */}
        <div className="flex-1 min-h-[440px] p-2 relative">
          {tabs.length === 0 ? (
            <div className="h-[440px] flex flex-col items-center justify-center text-slate-500 text-xs gap-2">
              <Terminal size={28} className="text-slate-700" />
              <p>Select a saved SSH profile or verified host above to open a terminal tab.</p>
              <p className="text-[11px] text-slate-600">
                Shortcuts: Ctrl+Shift+C copy • Ctrl+Shift+V paste
              </p>
            </div>
          ) : (
            tabs.map((t) => (
              <SingleTerminalPane
                key={t.id}
                tab={t}
                isActive={t.id === activeTabId}
                onStatusChange={handleStatusChange}
                onTermReady={handleTermReady}
              />
            ))
          )}
        </div>
      </div>

      {/* Session History */}
      {!fullscreen && showHistory && (
        <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-white uppercase tracking-wider">
              Recent Terminal Sessions
            </h3>
            <button
              onClick={loadHistory}
              className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 text-slate-300 text-[11px]"
            >
              <RefreshCw size={11} /> Refresh
            </button>
          </div>
          <div className="overflow-x-auto max-h-64">
            <table className="w-full text-left text-[11px]">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-1.5 pr-3">Host</th>
                  <th className="py-1.5 pr-3">Account</th>
                  <th className="py-1.5 pr-3">Status</th>
                  <th className="py-1.5 pr-3">Duration</th>
                  <th className="py-1.5 pr-3">Close Reason</th>
                  <th className="py-1.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-4 text-center text-slate-500">
                      No terminal sessions recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.map((s) => (
                    <tr key={s.session_uuid}>
                      <td className="py-1.5 pr-3 text-slate-200">{s.hostname || `host#${s.host_id}`}</td>
                      <td className="py-1.5 pr-3 font-mono text-slate-400">
                        {s.ssh_username}:{s.ssh_port}
                      </td>
                      <td className="py-1.5 pr-3">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] ${
                            s.status === "active"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : s.status === "failed"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-slate-800 text-slate-300"
                          }`}
                        >
                          {s.status}
                        </span>
                      </td>
                      <td className="py-1.5 pr-3 text-slate-400 font-mono">
                        {formatDuration(s.duration_seconds)}
                      </td>
                      <td className="py-1.5 pr-3 text-slate-400">{s.close_reason || "—"}</td>
                      <td className="py-1.5 text-right">
                        {(s.status === "active" || s.status === "pending") && (
                          <button
                            onClick={async () => {
                              await remoteApiFetch(`/api/terminal/sessions/${s.session_uuid}/close`, {
                                method: "POST",
                              });
                              await loadHistory();
                            }}
                            className="px-2 py-0.5 rounded bg-rose-600/80 text-white text-[10px]"
                          >
                            Terminate
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
