import React, { useCallback, useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import {
  AlertTriangle,
  ClipboardCopy,
  ClipboardPaste,
  Eraser,
  History,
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
  onTermReady: (
    tabId: string,
    api: { clear: () => void; copy: () => Promise<void>; paste: () => Promise<void>; fit: () => void }
  ) => void;
}

function sendResize(ws: WebSocket | null, term: XTerm | null) {
  if (!ws || !term || ws.readyState !== WebSocket.OPEN) return;
  if (term.cols < 20 || term.rows < 5) return;
  ws.send(JSON.stringify({ resize: { cols: term.cols, rows: term.rows } }));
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
  const startedSeqRef = useRef<number | null>(null);
  const sessionUuidRef = useRef<string | null>(null);
  const mountedRef = useRef(true);

  const cleanupSocket = useCallback(() => {
    if (onDataDispRef.current) {
      onDataDispRef.current.dispose();
      onDataDispRef.current = null;
    }
    if (wsRef.current) {
      const sock = wsRef.current;
      wsRef.current = null;
      try {
        sock.onopen = null;
        sock.onmessage = null;
        sock.onerror = null;
        sock.onclose = null;
        if (sock.readyState === WebSocket.OPEN || sock.readyState === WebSocket.CONNECTING) {
          sock.close();
        }
      } catch {
        // ignore close errors
      }
    }
  }, []);

  const fitAndSync = useCallback(() => {
    const term = xtermRef.current;
    const fitAddon = fitRef.current;
    const el = containerRef.current;
    if (!term || !fitAddon || !el || el.clientWidth === 0 || el.clientHeight === 0) return;
    try {
      fitAddon.fit();
      sendResize(wsRef.current, term);
    } catch {
      // ignore transient resize errors
    }
  }, []);

  // Create xterm instance + ResizeObserver once per tab
  useEffect(() => {
    mountedRef.current = true;
    const el = containerRef.current;
    if (!el || xtermRef.current) return;

    const term = new XTerm({
      cursorBlink: true,
      fontSize: tab.fontSize,
      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
      theme: TERM_THEMES[tab.theme],
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(el);
    if (el.clientWidth > 0 && el.clientHeight > 0) {
      fitAddon.fit();
    }

    term.attachCustomKeyEventHandler((ev) => {
      if (ev.type === "keydown" && ev.ctrlKey && ev.shiftKey && ev.key.toLowerCase() === "c") {
        const sel = term.getSelection();
        if (sel) navigator.clipboard?.writeText(sel).catch(() => {});
        return false;
      }
      if (ev.type === "keydown" && ev.ctrlKey && ev.shiftKey && ev.key.toLowerCase() === "v") {
        navigator.clipboard
          ?.readText()
          .then((txt) => {
            if (txt && wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(txt);
            }
          })
          .catch(() => {});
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
      fit: fitAndSync,
    });

    const ro = new ResizeObserver(() => fitAndSync());
    ro.observe(el);

    const onBeforeUnload = () => {
      cleanupSocket();
    };
    window.addEventListener("beforeunload", onBeforeUnload);

    return () => {
      mountedRef.current = false;
      ro.disconnect();
      window.removeEventListener("beforeunload", onBeforeUnload);
      cleanupSocket();
      // Allow React StrictMode remount to start cleanly only after true unmount closes pending session
      const pendingUuid = sessionUuidRef.current;
      sessionUuidRef.current = null;
      if (pendingUuid) {
        remoteApiFetch(`/api/terminal/sessions/${pendingUuid}/close`, { method: "POST" }).catch(() => {});
      }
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
      const id = window.setTimeout(fitAndSync, 40);
      return () => window.clearTimeout(id);
    }
  }, [tab.fontSize, tab.theme, isActive, fitAndSync]);

  // Connect / reconnect (guarded against React StrictMode duplicate POST /connect)
  useEffect(() => {
    const term = xtermRef.current;
    if (!term) return;
    if (startedSeqRef.current === tab.reconnectSeq) return;
    startedSeqRef.current = tab.reconnectSeq;

    let aborted = false;

    const connect = async () => {
      cleanupSocket();
      onStatusChange(tab.id, { status: "connecting", lastError: null, startedAtMs: Date.now() });
      term.writeln(
        `\r\n\x1b[36m[NexusOps] Connecting to ${tab.sshUsername}@${tab.hostname}:${tab.sshPort}...\x1b[0m`
      );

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

        if (aborted || !mountedRef.current) {
          remoteApiFetch(`/api/terminal/sessions/${res.session_uuid}/close`, {
            method: "POST",
          }).catch(() => {});
          return;
        }

        sessionUuidRef.current = res.session_uuid;
        onStatusChange(tab.id, { sessionUuid: res.session_uuid });

        fitAndSync();
        const cols = Math.max(20, Math.min(400, term.cols || 120));
        const rows = Math.max(5, Math.min(200, term.rows || 32));
        const proto = window.location.protocol === "https:" ? "wss" : "ws";
        const wsUrl = `${proto}://${window.location.host}/ws/terminal/${res.session_uuid}?ticket=${encodeURIComponent(
          res.ws_ticket
        )}&cols=${cols}&rows=${rows}`;

        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onmessage = (ev) => {
          const text = typeof ev.data === "string" ? ev.data : "";
          term.write(text);
          if (text.includes("[NexusOps] Connected to ")) {
            onStatusChange(tab.id, {
              status: "connected",
              lastError: null,
              startedAtMs: Date.now(),
            });
            fitAndSync();
            onDataDispRef.current?.dispose();
            onDataDispRef.current = term.onData((data) => {
              if (ws.readyState === WebSocket.OPEN) {
                ws.send(data);
              }
            });
            term.focus();
          } else if (
            text.includes("[NexusOps Security]") ||
            text.includes("[NexusOps] SSH authentication failed") ||
            text.includes("[NexusOps] SSH connection failed")
          ) {
            onStatusChange(tab.id, { status: "error", lastError: text.trim() });
          }
        };

        ws.onerror = () => {
          if (mountedRef.current) {
            onStatusChange(tab.id, {
              status: "error",
              lastError: "WebSocket transport error (check origin/backend connectivity).",
            });
          }
        };

        ws.onclose = () => {
          onDataDispRef.current?.dispose();
          onDataDispRef.current = null;
          if (wsRef.current === ws) {
            wsRef.current = null;
          }
          sessionUuidRef.current = null;
          if (mountedRef.current) {
            onStatusChange(tab.id, { status: "disconnected" });
            term.writeln("\r\n\x1b[33m[NexusOps] Session closed.\x1b[0m");
          }
        };
      } catch (err: any) {
        if (mountedRef.current) {
          term.writeln(`\r\n\x1b[31m[Error] ${err.message}\x1b[0m`);
          onStatusChange(tab.id, { status: "error", lastError: err.message });
        }
      }
    };

    connect();
    return () => {
      aborted = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab.reconnectSeq]);

  return (
    <div
      ref={containerRef}
      className={`w-full h-full ${isActive ? "block" : "hidden"}`}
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
  const [, setTick] = useState(0);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState<TerminalSessionRecord[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [quickSource, setQuickSource] = useState<string>("");
  const [quickUser, setQuickUser] = useState("ansible");
  const [quickPort, setQuickPort] = useState(22);

  const termApisRef = useRef<
    Record<string, { clear: () => void; copy: () => Promise<void>; paste: () => Promise<void>; fit: () => void }>
  >({});
  const consumedLaunchRef = useRef<string | null>(null);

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
    if (!launchRequest || consumedLaunchRef.current === launchRequest.requestId) return;
    consumedLaunchRef.current = launchRequest.requestId;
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
      setHistoryError(null);
      const data = await remoteApiFetch<TerminalSessionRecord[]>("/api/terminal/sessions?limit=50");
      setHistory(data);
    } catch (err: any) {
      setHistoryError(err?.message || "Failed to load session history");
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
      const id = window.setTimeout(() => termApisRef.current[activeTabId]?.fit(), 60);
      return () => window.clearTimeout(id);
    }
  }, [activeTabId, fullscreen, showHistory]);

  return (
    <div
      className={
        fullscreen
          ? "fixed inset-0 z-50 bg-nx-subtle p-3 flex flex-col gap-2"
          : "space-y-3"
      }
    >
      {/* Compact Quick-Connect & Tabs Bar */}
      <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden flex flex-col">
        {/* Horizontal Tabs Strip + Quick Connect */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-nx bg-nx-subtle">
          <div className="flex items-center gap-1 overflow-x-auto min-w-0 flex-1">
            {tabs.length === 0 ? (
              <span className="text-xs text-nx-subtle-text px-1">No open terminal tabs</span>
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
                    className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs cursor-pointer shrink-0 transition-colors ${
                      isAct
                        ? "bg-nx-surface text-nx-text border border-nx"
                        : "text-nx-muted hover:text-nx-secondary hover:bg-nx-chip border border-transparent"
                    }`}
                  >
                    <span className={`h-2 w-2 rounded-full ${dotColor}`} />
                    <span className="max-w-[160px] truncate font-medium">{t.label}</span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        closeTab(t);
                      }}
                      title="Close tab"
                      className="text-nx-subtle-text hover:text-rose-400"
                    >
                      <X size={13} />
                    </button>
                  </div>
                );
              })
            )}
          </div>

          <form onSubmit={handleQuickConnect} className="flex flex-wrap items-center gap-1.5 shrink-0">
            <select
              value={quickSource}
              onChange={(e) => setQuickSource(e.target.value)}
              aria-label="Quick connect target"
              className="px-2.5 py-1.5 rounded-lg bg-nx-surface border border-nx text-nx-text text-xs max-w-[230px]"
            >
              <option value="">Quick connect...</option>
              {profiles.filter((p) => p.fingerprint_verified).length > 0 && (
                <optgroup label="Saved Profiles">
                  {profiles
                    .filter((p) => p.fingerprint_verified)
                    .map((p) => (
                      <option key={`p:${p.id}`} value={`p:${p.id}`}>
                        {p.name} ({p.ssh_username}@{p.hostname})
                      </option>
                    ))}
                </optgroup>
              )}
              {verifiedHosts.length > 0 && (
                <optgroup label="Verified Hosts">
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
                  placeholder="user"
                  className="w-24 px-2 py-1.5 rounded-lg bg-nx-surface border border-nx text-nx-text text-xs"
                />
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={quickPort}
                  onChange={(e) => setQuickPort(Number(e.target.value))}
                  className="w-16 px-2 py-1.5 rounded-lg bg-nx-surface border border-nx text-nx-text text-xs"
                />
              </>
            )}
            <button
              type="submit"
              disabled={!quickSource}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
            >
              <Plus size={13} /> New Tab
            </button>
            {!fullscreen && (
              <button
                type="button"
                onClick={() => setShowHistory((v) => !v)}
                title="Toggle session history"
                className={`p-1.5 rounded-lg border text-xs ${
                  showHistory
                    ? "bg-blue-600/20 border-blue-500/40 text-blue-300"
                    : "bg-nx-surface border-nx text-nx-secondary hover:bg-nx-chip"
                }`}
              >
                <History size={14} />
              </button>
            )}
          </form>
        </div>

        {/* Active Session Compact Toolbar */}
        {activeTab && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 border-b border-nx bg-nx-surface text-xs">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="font-mono text-nx-secondary truncate">
                {activeTab.sshUsername}@{activeTab.hostname}:{activeTab.sshPort}
              </span>
              <span
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                  activeTab.status === "connected"
                    ? "bg-emerald-500/15 text-emerald-300"
                    : activeTab.status === "connecting"
                    ? "bg-amber-500/15 text-amber-300"
                    : activeTab.status === "error"
                    ? "bg-rose-500/15 text-rose-300"
                    : "bg-nx-chip text-nx-muted"
                }`}
              >
                {activeTab.status === "connected"
                  ? `Connected • ${formatDuration((Date.now() - activeTab.startedAtMs) / 1000)}`
                  : activeTab.status}
              </span>
            </div>

            <div className="flex items-center gap-1">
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
                className="px-2 py-1 rounded-md bg-nx-chip border border-nx text-nx-secondary text-xs"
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
                className="px-2 py-1 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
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
                className="px-2 py-1 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
              >
                A+
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.copy()}
                title="Copy selection (Ctrl+Shift+C)"
                className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
              >
                <ClipboardCopy size={13} />
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.paste()}
                title="Paste (Ctrl+Shift+V)"
                className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
              >
                <ClipboardPaste size={13} />
              </button>
              <button
                onClick={() => termApisRef.current[activeTab.id]?.clear()}
                title="Clear screen"
                className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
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
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-nx-chip hover:bg-nx-hover text-blue-700 dark:text-blue-300"
              >
                <RotateCcw size={13} />
              </button>
              {(activeTab.status === "connected" || activeTab.status === "connecting") && (
                <button
                  onClick={() => disconnectTab(activeTab)}
                  title="Disconnect"
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-rose-600/80 hover:bg-rose-600 text-white"
                >
                  <Power size={13} />
                </button>
              )}
              <button
                onClick={() => setFullscreen((v) => !v)}
                title={fullscreen ? "Exit fullscreen" : "Fullscreen"}
                className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
              >
                {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              </button>
            </div>
          </div>
        )}

        {activeTab?.lastError && (
          <div className="px-3 py-2 bg-rose-500/10 border-b border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs flex items-center gap-2">
            <AlertTriangle size={14} className="shrink-0" />
            <span className="truncate">{activeTab.lastError}</span>
          </div>
        )}

        {/* Maximum-Area Terminal Viewport */}
        <div
          className={`bg-nx-subtle p-2 ${
            fullscreen ? "flex-1 min-h-0" : "h-[calc(100vh-290px)] min-h-[460px]"
          }`}
        >
          {tabs.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-nx-subtle-text gap-2 text-sm">
              <Terminal size={28} className="text-slate-700" />
              <p className="text-nx-secondary font-medium">No active SSH terminal session</p>
              <p className="text-xs text-nx-subtle-text">
                Use Quick Connect above or click Connect on any profile in SSH Connections.
              </p>
              <p className="text-xs text-slate-600">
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

      {/* Collapsible Session History */}
      {!fullscreen && showHistory && (
        <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden">
          <div className="flex items-center justify-between px-4 py-2.5 border-b border-nx">
            <h3 className="text-xs font-semibold text-nx-text uppercase tracking-wider">
              Terminal Session History
            </h3>
            <button
              onClick={loadHistory}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary text-xs"
            >
              <RefreshCw size={12} /> Refresh
            </button>
          </div>
          {historyError && (
            <div className="px-4 py-2 bg-rose-500/10 border-b border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
              {historyError}
            </div>
          )}
          <div className="overflow-x-auto max-h-60">
            <table className="w-full text-left text-xs">
              <thead className="bg-nx-subtle text-nx-muted border-b border-nx">
                <tr>
                  <th className="py-2 px-4">Host</th>
                  <th className="py-2 px-4">Account</th>
                  <th className="py-2 px-4">Status</th>
                  <th className="py-2 px-4">Duration</th>
                  <th className="py-2 px-4">Close Reason</th>
                  <th className="py-2 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-6 text-center text-nx-subtle-text">
                      No terminal sessions recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.map((s) => (
                    <tr key={s.session_uuid}>
                      <td className="py-2 px-4 text-nx-secondary">{s.hostname || `host#${s.host_id}`}</td>
                      <td className="py-2 px-4 font-mono text-nx-muted">
                        {s.ssh_username}:{s.ssh_port}
                      </td>
                      <td className="py-2 px-4">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[11px] ${
                            s.status === "active"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : s.status === "failed"
                              ? "bg-rose-500/15 text-rose-300"
                              : "bg-nx-chip text-nx-secondary"
                          }`}
                        >
                          {s.status}
                        </span>
                      </td>
                      <td className="py-2 px-4 font-mono text-nx-muted">
                        {formatDuration(s.duration_seconds)}
                      </td>
                      <td className="py-2 px-4 text-nx-muted">{s.close_reason || "—"}</td>
                      <td className="py-2 px-4 text-right">
                        {(s.status === "active" || s.status === "pending") && (
                          <button
                            onClick={async () => {
                              try {
                                setHistoryError(null);
                                await remoteApiFetch(`/api/terminal/sessions/${s.session_uuid}/close`, {
                                  method: "POST",
                                });
                                await loadHistory();
                              } catch (err: any) {
                                setHistoryError(err?.message || "Failed to terminate session");
                              }
                            }}
                            className="px-2.5 py-1 rounded-md bg-rose-600/80 hover:bg-rose-600 text-white text-xs"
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
