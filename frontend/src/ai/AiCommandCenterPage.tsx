import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Download,
  Edit3,
  Plus,
  RefreshCw,
  Send,
  Server,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import { getToken } from "../services/api";
import type { InventoryHost, User } from "../types";
import type {
  AIAgentItem,
  AIApprovalItem,
  AIMessageItem,
  AIProviderItem,
  AISessionItem,
  AIToolCallItem,
  AIToolMeta,
} from "./aiTypes";
import { GlassCard, StatusIndicator, useToast } from "../components/glass";

type CommandCenterTab = "workspace" | "providers" | "agents" | "approvals";

const SLASH_PRESETS = [
  "/diagnose",
  "/check-host",
  "/playbook",
  "/explain-log",
  "/audit",
  "/report",
];

async function aiApi<T>(url: string, opts: RequestInit = {}): Promise<T> {
  const token = getToken();
  const res = await fetch(url, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts.headers as Record<string, string>),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  if (res.status === 204 || res.status === 205) return undefined as T;
  const text = await res.text();
  return text ? (JSON.parse(text) as T) : (undefined as T);
}

function MessageContent({ content }: { content: string }) {
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const parts = useMemo(() => {
    const regex = /```(\w+)?\n([\s\S]*?)```/g;
    const out: { type: "text" | "code"; value: string; lang?: string }[] = [];
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = regex.exec(content)) !== null) {
      if (m.index > last) out.push({ type: "text", value: content.slice(last, m.index) });
      out.push({ type: "code", lang: m[1] || "text", value: m[2] });
      last = regex.lastIndex;
    }
    if (last < content.length) out.push({ type: "text", value: content.slice(last) });
    return out;
  }, [content]);

  return (
    <div className="space-y-2 text-xs leading-relaxed break-words">
      {parts.map((part, idx) =>
        part.type === "code" ? (
          <div key={idx} className="rounded-xl overflow-hidden border border-nx bg-nx-code">
            <div className="px-3 py-1.5 bg-nx-head border-b border-nx flex items-center justify-between text-[10px] text-nx-muted">
              <span className="font-mono uppercase">{part.lang}</span>
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(part.value);
                  setCopiedIdx(idx);
                  window.setTimeout(() => setCopiedIdx(null), 1500);
                }}
                className="inline-flex items-center gap-1 hover:text-nx-text"
              >
                {copiedIdx === idx ? <Check size={11} /> : <Copy size={11} />}
                {copiedIdx === idx ? "Copied" : "Copy"}
              </button>
            </div>
            <pre className="p-3 overflow-x-auto text-[11px] font-mono text-nx-code-text">
              {part.value}
            </pre>
          </div>
        ) : (
          <p key={idx} className="whitespace-pre-wrap text-nx-text">
            {part.value}
          </p>
        )
      )}
    </div>
  );
}

export function AiCommandCenterPage({
  user,
  initialPrompt = "",
}: {
  user: User;
  initialPrompt?: string;
}) {
  const { pushToast } = useToast();
  const isAdmin = user.role === "administrator";
  const [tab, setTab] = useState<CommandCenterTab>("workspace");

  const [providers, setProviders] = useState<AIProviderItem[]>([]);
  const [agents, setAgents] = useState<AIAgentItem[]>([]);
  const [toolsMeta, setToolsMeta] = useState<AIToolMeta[]>([]);
  const [hosts, setHosts] = useState<InventoryHost[]>([]);
  const [sessions, setSessions] = useState<AISessionItem[]>([]);
  const [approvals, setApprovals] = useState<AIApprovalItem[]>([]);
  const [searchSessions, setSearchSessions] = useState("");
  const [showArchived, setShowArchived] = useState(false);

  const [activeSessionUuid, setActiveSessionUuid] = useState<string | null>(null);
  const [activeSession, setActiveSession] = useState<AISessionItem | null>(null);
  const [messages, setMessages] = useState<AIMessageItem[]>([]);
  const [toolCalls, setToolCalls] = useState<AIToolCallItem[]>([]);
  const [livePlan, setLivePlan] = useState<string | null>(null);
  const [composer, setComposer] = useState(initialPrompt);
  const [streaming, setStreaming] = useState(false);
  const [streamStatus, setStreamStatus] = useState<string>("Idle");
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  // Provider form
  const [provForm, setProvForm] = useState({
    name: "",
    provider_type: "ollama",
    base_url: "http://localhost:11434",
    api_key: "",
    temperature: "0.2",
    is_default: false,
  });

  // Agent form
  const [agentForm, setAgentForm] = useState({
    slug: "",
    name: "",
    description: "",
    system_instructions: "",
    permission_profile: "read_only",
    enabled_tools: ["read_inventory_hosts", "read_job_status"] as string[],
  });

  useEffect(() => {
    if (initialPrompt) setComposer(initialPrompt);
  }, [initialPrompt]);

  const loadBootstrap = useCallback(async () => {
    setError(null);
    try {
      const [metaRes, provRes, agRes, hostRes, apprRes] = await Promise.all([
        aiApi<{ tools: AIToolMeta[] }>("/api/ai/command-center/meta"),
        aiApi<AIProviderItem[]>("/api/ai/command-center/providers"),
        aiApi<AIAgentItem[]>("/api/ai/command-center/agents"),
        aiApi<{ items: InventoryHost[] }>("/api/inventory/hosts?page=1&page_size=100").catch(() => ({ items: [] })),
        aiApi<AIApprovalItem[]>("/api/ai/command-center/approvals"),
      ]);
      setToolsMeta(metaRes.tools || []);
      setProviders(provRes || []);
      setAgents(agRes || []);
      setHosts(hostRes.items || []);
      setApprovals(apprRes || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load AI Command Center");
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (searchSessions.trim()) qs.set("search", searchSessions.trim());
      if (showArchived) qs.set("include_archived", "true");
      const list = await aiApi<AISessionItem[]>(`/api/ai/command-center/sessions?${qs.toString()}`);
      setSessions(list);
      if (!activeSessionUuid && list.length > 0) {
        setActiveSessionUuid(list[0].session_uuid);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load sessions");
    }
  }, [searchSessions, showArchived, activeSessionUuid]);

  const loadSessionDetail = useCallback(async (uuid: string) => {
    try {
      const data = await aiApi<{
        session: AISessionItem;
        messages: AIMessageItem[];
        tool_calls: AIToolCallItem[];
      }>(`/api/ai/command-center/sessions/${uuid}`);
      setActiveSession(data.session);
      setMessages(data.messages);
      setToolCalls(data.tool_calls);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load conversation");
    }
  }, []);

  useEffect(() => {
    loadBootstrap();
  }, [loadBootstrap]);

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  useEffect(() => {
    if (activeSessionUuid) loadSessionDetail(activeSessionUuid);
  }, [activeSessionUuid, loadSessionDetail]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, toolCalls.length, streaming]);

  const createNewSession = async (agentId?: number) => {
    try {
      const created = await aiApi<AISessionItem>("/api/ai/command-center/sessions", {
        method: "POST",
        body: JSON.stringify({ title: "New conversation", agent_id: agentId ?? activeSession?.agent_id ?? null }),
      });
      setSessions((prev) => [created, ...prev]);
      setActiveSessionUuid(created.session_uuid);
      setActiveSession(created);
      setMessages([]);
      setToolCalls([]);
      setLivePlan(null);
      setTab("workspace");
    } catch (e) {
      pushToast(e instanceof Error ? e.message : "Failed to create session", "error");
    }
  };

  const updateActiveSession = async (patch: Record<string, unknown>) => {
    if (!activeSession) return;
    try {
      const updated = await aiApi<AISessionItem>(
        `/api/ai/command-center/sessions/${activeSession.session_uuid}`,
        { method: "PATCH", body: JSON.stringify(patch) }
      );
      setActiveSession(updated);
      loadSessions();
    } catch (e) {
      pushToast(e instanceof Error ? e.message : "Failed to update session", "error");
    }
  };

  const handleSend = async (overrideText?: string) => {
    const text = (overrideText ?? composer).trim();
    if (!text || streaming) return;

    let sessionUuid = activeSessionUuid;
    if (!sessionUuid) {
      const created = await aiApi<AISessionItem>("/api/ai/command-center/sessions", {
        method: "POST",
        body: JSON.stringify({ title: text.slice(0, 60) }),
      });
      sessionUuid = created.session_uuid;
      setActiveSessionUuid(sessionUuid);
      setActiveSession(created);
      setSessions((prev) => [created, ...prev]);
    }

    if (!overrideText) setComposer("");
    setError(null);
    setStreaming(true);
    setStreamStatus("Planning...");
    setLivePlan(null);

    const tempUserId = Date.now();
    const tempAsstId = tempUserId + 1;
    setMessages((prev) => [
      ...prev,
      { id: tempUserId, role: "user", content: text, plan_summary: null, slash_command: null, status: "completed", model_name: null, created_at: new Date().toISOString() },
      { id: tempAsstId, role: "assistant", content: "", plan_summary: null, slash_command: null, status: "streaming", model_name: activeSession?.model_name ?? null, created_at: new Date().toISOString() },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const token = getToken();
      const res = await fetch(`/api/ai/command-center/sessions/${sessionUuid}/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ message: text }),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        const errBody = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(errBody.detail || "Streaming request failed");
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          const lines = frame.split("\n");
          let evName = "message";
          let dataLine = "";
          for (const ln of lines) {
            if (ln.startsWith("event:")) evName = ln.slice(6).trim();
            else if (ln.startsWith("data:")) dataLine += ln.slice(5).trim();
          }
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine);
          if (evName === "plan") {
            setLivePlan(payload.plan);
            setStreamStatus("Executing tools...");
          } else if (evName === "tool_call") {
            setToolCalls((prev) => [
              ...prev,
              {
                id: payload.tool_call_id,
                message_id: null,
                tool_name: payload.tool_name,
                risk_level: "read_only",
                arguments: {},
                result: payload.result,
                status: payload.status,
                error_message: payload.error,
                duration_ms: payload.duration_ms,
                created_at: new Date().toISOString(),
              },
            ]);
          } else if (evName === "token") {
            setStreamStatus("Streaming response...");
            setMessages((prev) =>
              prev.map((m) => (m.id === tempAsstId ? { ...m, content: m.content + payload.text } : m))
            );
          } else if (evName === "error") {
            setError(payload.detail || "Provider error");
            setStreamStatus("Error");
          } else if (evName === "done") {
            setStreamStatus("Completed");
          }
        }
      }
    } catch (e: unknown) {
      if ((e as { name?: string })?.name === "AbortError") {
        setStreamStatus("Stopped");
      } else {
        setError(e instanceof Error ? e.message : "Streaming failed");
        setStreamStatus("Error");
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      if (sessionUuid) loadSessionDetail(sessionUuid);
      loadSessions();
    }
  };

  const handleApproval = async (id: number, decision: "approve" | "reject") => {
    try {
      await aiApi(`/api/ai/command-center/approvals/${id}/${decision}`, {
        method: "POST",
        body: JSON.stringify({ review_note: decision === "approve" ? "Approved in Command Center" : "Rejected by admin" }),
      });
      pushToast(`Action ${decision === "approve" ? "approved" : "rejected"}`, decision === "approve" ? "success" : "info");
      loadBootstrap();
      if (activeSessionUuid) loadSessionDetail(activeSessionUuid);
    } catch (e) {
      pushToast(e instanceof Error ? e.message : "Decision failed", "error");
    }
  };

  const activeAgent = agents.find((a) => a.id === activeSession?.agent_id) || agents[0] || null;
  const activeProvider = providers.find((p) => p.id === activeSession?.provider_id) || providers.find((p) => p.is_default) || providers[0] || null;
  const pendingApprovalCount = approvals.filter((a) => a.status === "pending").length;

  return (
    <div className="space-y-4">
      {/* Header & Tabs */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-violet-500/15 border border-violet-500/30 flex items-center justify-center text-violet-700 dark:text-violet-300 shrink-0">
            <Bot size={20} />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-nx-text">
              AI Command Center
            </h1>
            <p className="text-xs text-nx-muted">
              Agent-based infrastructure operations with allowlisted tools, secret redaction, and approval gates.
            </p>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-1 inline-flex items-center gap-1 overflow-x-auto">
          {(
            [
              { id: "workspace", label: "Workspace" },
              { id: "providers", label: "Providers & Models" },
              { id: "agents", label: `Agents (${agents.length})` },
              { id: "approvals", label: `Approvals${pendingApprovalCount ? ` (${pendingApprovalCount})` : ""}` },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition-all cursor-pointer ${
                tab === t.id ? "glass-pill-active text-white" : "text-nx-muted hover:text-nx-text hover:bg-nx-hover"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div role="alert" className="nx-badge-error p-3 rounded-xl border text-xs flex items-center justify-between gap-3">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="underline">Dismiss</button>
        </div>
      )}

      {/* 3-Panel OpenCode-Inspired Workspace */}
      {tab === "workspace" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 min-h-[calc(100vh-220px)]">
          {/* Left Panel: Sessions & Agent Picker */}
          <GlassCard padding="sm" className="xl:col-span-3 flex flex-col gap-3 max-h-[calc(100vh-220px)]">
            <button
              onClick={() => createNewSession()}
              className="glass-pill-active w-full py-2 rounded-xl text-xs font-medium text-white inline-flex items-center justify-center gap-1.5 cursor-pointer"
            >
              <Plus size={14} /> New Conversation
            </button>

            <input
              value={searchSessions}
              onChange={(e) => setSearchSessions(e.target.value)}
              placeholder="Search sessions..."
              className="glass-input rounded-xl px-3 py-1.5 text-xs"
            />

            <label className="flex items-center gap-2 text-[11px] text-nx-muted cursor-pointer">
              <input
                type="checkbox"
                checked={showArchived}
                onChange={(e) => setShowArchived(e.target.checked)}
              />
              Show archived
            </label>

            <div className="flex-1 overflow-y-auto space-y-1 pr-1">
              {sessions.length === 0 ? (
                <div className="py-6 text-center text-xs text-nx-muted">No sessions yet.</div>
              ) : (
                sessions.map((s) => {
                  const active = s.session_uuid === activeSessionUuid;
                  return (
                    <div
                      key={s.session_uuid}
                      className={`group rounded-xl p-2 border transition-colors flex items-center gap-2 cursor-pointer ${
                        active ? "nx-badge-info" : "bg-nx-subtle border-nx hover:bg-nx-hover"
                      }`}
                      onClick={() => setActiveSessionUuid(s.session_uuid)}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-nx-text truncate">{s.title}</div>
                        <div className="text-[10px] text-nx-subtle-text truncate">
                          {s.is_archived ? "Archived" : s.model_name || "Default model"}
                        </div>
                      </div>
                      <div className="flex items-center gap-0.5 opacity-70 group-hover:opacity-100" onClick={(e) => e.stopPropagation()}>
                        <button
                          title="Rename"
                          onClick={async () => {
                            const next = window.prompt("Rename conversation:", s.title);
                            if (next && next.trim()) {
                              await aiApi(`/api/ai/command-center/sessions/${s.session_uuid}`, {
                                method: "PATCH",
                                body: JSON.stringify({ title: next.trim() }),
                              });
                              loadSessions();
                            }
                          }}
                          className="p-1 rounded hover:bg-nx-chip text-nx-muted hover:text-nx-text"
                        >
                          <Edit3 size={12} />
                        </button>
                        <button
                          title={s.is_archived ? "Unarchive" : "Archive"}
                          onClick={async () => {
                            await aiApi(`/api/ai/command-center/sessions/${s.session_uuid}`, {
                              method: "PATCH",
                              body: JSON.stringify({ is_archived: !s.is_archived }),
                            });
                            loadSessions();
                          }}
                          className="p-1 rounded hover:bg-nx-chip text-nx-muted hover:text-nx-text"
                        >
                          <Archive size={12} />
                        </button>
                        <button
                          title="Delete"
                          onClick={async () => {
                            await aiApi(`/api/ai/command-center/sessions/${s.session_uuid}`, { method: "DELETE" });
                            if (activeSessionUuid === s.session_uuid) {
                              setActiveSessionUuid(null);
                              setActiveSession(null);
                              setMessages([]);
                              setToolCalls([]);
                            }
                            loadSessions();
                          }}
                          className="p-1 rounded hover:bg-rose-500/20 text-nx-muted hover:text-rose-600 dark:hover:text-rose-400"
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </GlassCard>

          {/* Main Panel: Conversation + Tool Timeline + Composer */}
          <GlassCard padding="none" className="xl:col-span-6 flex flex-col max-h-[calc(100vh-220px)] overflow-hidden">
            <div className="px-4 py-3 border-b border-nx flex items-center justify-between gap-2 shrink-0">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-nx-text truncate">
                  {activeSession?.title || "New Infrastructure Session"}
                </div>
                <div className="text-[10px] text-nx-muted">
                  Agent: {activeAgent?.name || "SysAdmin Agent"} · Status: {streamStatus}
                </div>
              </div>
              {activeSession && (
                <a
                  href={`/api/ai/command-center/sessions/${activeSession.session_uuid}/export?fmt=markdown`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-nx-chip border border-nx text-[11px] text-nx-secondary hover:text-nx-text"
                >
                  <Download size={12} /> Export
                </a>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-4 space-y-4">
              {messages.length === 0 && (
                <div className="py-12 text-center space-y-3">
                  <div className="inline-flex h-12 w-12 rounded-2xl bg-violet-500/15 border border-violet-500/30 items-center justify-center text-violet-700 dark:text-violet-300">
                    <Sparkles size={22} />
                  </div>
                  <div className="text-sm font-medium text-nx-text">
                    Start an evidence-backed operations session
                  </div>
                  <p className="text-xs text-nx-muted max-w-md mx-auto">
                    Select a host and specialist agent, or run a slash command below. Secrets are redacted before leaving NexusOps, and high-impact actions require approval.
                  </p>
                </div>
              )}

              {livePlan && (
                <div className="p-3 rounded-xl bg-nx-subtle border border-nx space-y-1">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-sky-700 dark:text-sky-400">
                    Agent Action Plan
                  </div>
                  <pre className="text-[11px] text-nx-secondary whitespace-pre-wrap font-sans">
                    {livePlan}
                  </pre>
                </div>
              )}

              {messages.map((m) => (
                <div
                  key={m.id}
                  className={`rounded-2xl p-3.5 border ${
                    m.role === "user"
                      ? "bg-sky-500/10 border-sky-500/25 ml-8"
                      : "bg-nx-subtle border-nx mr-4"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1.5 text-[10px] text-nx-muted uppercase tracking-wider">
                    <span>{m.role === "user" ? user.username : activeAgent?.name || "Assistant"}</span>
                    <span>{m.model_name || m.status}</span>
                  </div>
                  {m.plan_summary && m.role === "assistant" && (
                    <div className="mb-2 p-2 rounded-lg bg-nx-chip border border-nx text-[10px] text-nx-muted whitespace-pre-wrap">
                      {m.plan_summary}
                    </div>
                  )}
                  <MessageContent content={m.content || (m.status === "streaming" ? "Thinking..." : "")} />
                </div>
              ))}

              {toolCalls.length > 0 && (
                <div className="space-y-2 pt-2 border-t border-nx">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-nx-muted flex items-center gap-1.5">
                    <Wrench size={12} /> Tool Execution Timeline
                  </div>
                  {toolCalls.slice(-8).map((tc) => (
                    <div key={tc.id} className="p-2.5 rounded-xl bg-nx-subtle border border-nx text-[11px] space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-nx-text">{tc.tool_name}</span>
                        <div className="flex items-center gap-2">
                          {tc.duration_ms !== null && <span className="text-[10px] text-nx-subtle-text">{tc.duration_ms}ms</span>}
                          <StatusIndicator
                            status={
                              tc.status === "completed" ? "online"
                              : tc.status === "pending_approval" ? "warning"
                              : tc.status === "running" ? "running"
                              : "error"
                            }
                            label={tc.status}
                          />
                        </div>
                      </div>
                      {tc.error_message && <div className="text-rose-700 dark:text-rose-300">{tc.error_message}</div>}
                    </div>
                  ))}
                </div>
              )}

              <div ref={bottomRef} />
            </div>

            {/* Slash Commands + Composer */}
            <div className="p-3 border-t border-nx space-y-2 shrink-0 bg-nx-surface">
              <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
                {SLASH_PRESETS.map((cmd) => (
                  <button
                    key={cmd}
                    type="button"
                    onClick={() => setComposer((prev) => (prev.startsWith(cmd) ? prev : `${cmd} ${prev}`.trimStart()))}
                    className="px-2 py-0.5 rounded-lg bg-nx-chip border border-nx text-[10px] font-mono text-nx-secondary hover:text-nx-text hover:border-nx-border-strong whitespace-nowrap"
                  >
                    {cmd}
                  </button>
                ))}
              </div>
              <div className="flex items-end gap-2">
                <textarea
                  rows={2}
                  value={composer}
                  onChange={(e) => setComposer(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      handleSend();
                    }
                  }}
                  placeholder="Ask your agent or type /diagnose, /check-host, /playbook..."
                  className="glass-input flex-1 rounded-xl p-2.5 text-xs resize-none"
                />
                {streaming ? (
                  <button
                    type="button"
                    onClick={() => abortRef.current?.abort()}
                    className="nx-badge-error h-10 px-3 rounded-xl border text-xs font-medium inline-flex items-center gap-1.5 shrink-0"
                  >
                    <Square size={13} /> Stop
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={!composer.trim()}
                    onClick={() => handleSend()}
                    className="glass-pill-active h-10 px-4 rounded-xl text-white text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50 shrink-0 cursor-pointer"
                  >
                    <Send size={13} /> Send
                  </button>
                )}
              </div>
            </div>
          </GlassCard>

          {/* Right Panel: Context Inspector */}
          <GlassCard padding="sm" className="xl:col-span-3 space-y-4 max-h-[calc(100vh-220px)] overflow-y-auto">
            <div className="space-y-1.5">
              <label className="text-[10px] font-semibold uppercase tracking-wider text-nx-muted flex items-center gap-1.5">
                <Bot size={12} /> Specialist Agent
              </label>
              <select
                value={activeSession?.agent_id ?? activeAgent?.id ?? ""}
                onChange={(e) => updateActiveSession({ agent_id: Number(e.target.value) })}
                className="glass-input w-full rounded-xl px-3 py-2 text-xs"
              >
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
              {activeAgent?.description && (
                <p className="text-[11px] text-nx-muted leading-snug">{activeAgent.description}</p>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-[10px] font-semibold uppercase tracking-wider text-nx-muted flex items-center gap-1.5">
                <Cpu size={12} /> Provider &amp; Model
              </label>
              <select
                value={activeSession?.provider_id ?? activeProvider?.id ?? ""}
                onChange={(e) => updateActiveSession({ provider_id: Number(e.target.value), model_name: "" })}
                className="glass-input w-full rounded-xl px-3 py-2 text-xs"
              >
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.is_local ? "Local" : "External"})
                  </option>
                ))}
              </select>
              <input
                value={activeSession?.model_name ?? ""}
                onChange={(e) => setActiveSession((prev) => (prev ? { ...prev, model_name: e.target.value } : prev))}
                onBlur={(e) => updateActiveSession({ model_name: e.target.value.trim() || null })}
                placeholder={activeProvider?.models[0]?.model_name || "e.g. llama3"}
                className="glass-input w-full rounded-xl px-3 py-1.5 text-xs font-mono"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-[10px] font-semibold uppercase tracking-wider text-nx-muted flex items-center gap-1.5">
                <Server size={12} /> Host Context
              </label>
              <select
                value={activeSession?.host_id ?? ""}
                onChange={(e) =>
                  e.target.value
                    ? updateActiveSession({ host_id: Number(e.target.value) })
                    : updateActiveSession({ clear_host: true })
                }
                className="glass-input w-full rounded-xl px-3 py-2 text-xs"
              >
                <option value="">No specific host selected</option>
                {hosts.map((h) => (
                  <option key={h.id} value={h.id}>
                    {h.hostname} ({h.ip_address}) — {h.status}
                  </option>
                ))}
              </select>
            </div>

            <div className="pt-2 border-t border-nx space-y-2">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-nx-muted">
                Authorized Tools ({activeAgent?.enabled_tools.length || 0})
              </div>
              <div className="flex flex-wrap gap-1">
                {(activeAgent?.enabled_tools || []).map((t) => (
                  <span key={t} className="px-2 py-0.5 rounded-md bg-nx-chip border border-nx text-[10px] font-mono text-nx-secondary">
                    {t}
                  </span>
                ))}
              </div>
            </div>

            {pendingApprovalCount > 0 && (
              <button
                onClick={() => setTab("approvals")}
                className="nx-badge-warn w-full p-2.5 rounded-xl border text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <ShieldAlert size={14} /> {pendingApprovalCount} pending approval(s)
              </button>
            )}
          </GlassCard>
        </div>
      )}

      {/* Providers & Models Tab */}
      {tab === "providers" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {providers.map((p) => (
              <GlassCard key={p.id} className="space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-semibold text-nx-text">{p.name}</h3>
                      {p.is_default && <span className="nx-badge-info px-2 py-0.5 rounded-full border text-[10px]">Default</span>}
                      <span className={`px-2 py-0.5 rounded-full border text-[10px] ${p.is_local ? "nx-badge-success" : "nx-badge-warn"}`}>
                        {p.is_local ? "Local" : "External"}
                      </span>
                    </div>
                    <div className="text-[11px] text-nx-muted font-mono mt-0.5">{p.provider_type} · {p.base_url}</div>
                  </div>
                  <StatusIndicator
                    status={p.health_status === "healthy" ? "online" : p.health_status === "unreachable" ? "error" : "neutral"}
                    label={p.health_status}
                  />
                </div>
                {p.last_error && <div className="text-[11px] text-rose-700 dark:text-rose-300">{p.last_error}</div>}
                <div className="text-[11px] text-nx-muted">
                  Models discovered: <strong className="text-nx-text">{p.models.length}</strong> · API Key: {p.has_api_key ? "Stored encrypted" : "None"}
                </div>
                {isAdmin && (
                  <div className="flex items-center gap-2 pt-1">
                    <button
                      onClick={async () => {
                        try {
                          const r = await aiApi<{ test: { ok: boolean; model_count: number; error: string | null } }>(
                            `/api/ai/command-center/providers/${p.id}/test`,
                            { method: "POST" }
                          );
                          pushToast(
                            r.test.ok ? `Connected (${r.test.model_count} models)` : r.test.error || "Connection failed",
                            r.test.ok ? "success" : "error"
                          );
                          loadBootstrap();
                        } catch (e) {
                          pushToast(e instanceof Error ? e.message : "Test failed", "error");
                        }
                      }}
                      className="px-3 py-1.5 rounded-lg bg-nx-chip border border-nx text-xs text-nx-text hover:bg-nx-hover inline-flex items-center gap-1.5"
                    >
                      <RefreshCw size={12} /> Test &amp; Discover
                    </button>
                    {!p.is_default && (
                      <button
                        onClick={async () => {
                          await aiApi(`/api/ai/command-center/providers/${p.id}`, {
                            method: "PATCH",
                            body: JSON.stringify({ is_default: true }),
                          });
                          loadBootstrap();
                        }}
                        className="px-3 py-1.5 rounded-lg bg-nx-chip border border-nx text-xs text-nx-secondary hover:text-nx-text"
                      >
                        Set Default
                      </button>
                    )}
                    <button
                      onClick={async () => {
                        await aiApi(`/api/ai/command-center/providers/${p.id}`, { method: "DELETE" });
                        loadBootstrap();
                      }}
                      className="ml-auto px-2.5 py-1.5 rounded-lg nx-badge-error border text-xs"
                    >
                      Delete
                    </button>
                  </div>
                )}
              </GlassCard>
            ))}
          </div>

          {isAdmin && (
            <GlassCard className="space-y-3">
              <h3 className="text-sm font-semibold text-nx-text">Add Model Provider</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
                <input value={provForm.name} onChange={(e) => setProvForm((s) => ({ ...s, name: e.target.value }))} placeholder="Provider name" className="glass-input rounded-xl px-3 py-2" />
                <select value={provForm.provider_type} onChange={(e) => setProvForm((s) => ({ ...s, provider_type: e.target.value }))} className="glass-input rounded-xl px-3 py-2">
                  <option value="ollama">Ollama (Local)</option>
                  <option value="openai_compatible">OpenAI-Compatible</option>
                  <option value="openai">OpenAI API</option>
                  <option value="anthropic">Anthropic API</option>
                </select>
                <input value={provForm.base_url} onChange={(e) => setProvForm((s) => ({ ...s, base_url: e.target.value }))} placeholder="http://localhost:11434" className="glass-input rounded-xl px-3 py-2" />
                <input type="password" value={provForm.api_key} onChange={(e) => setProvForm((s) => ({ ...s, api_key: e.target.value }))} placeholder="API key (stored encrypted, optional for Ollama)" className="glass-input rounded-xl px-3 py-2" />
                <input type="number" step="0.1" min="0" max="2" value={provForm.temperature} onChange={(e) => setProvForm((s) => ({ ...s, temperature: e.target.value }))} placeholder="Temperature" className="glass-input rounded-xl px-3 py-2" />
                <button
                  onClick={async () => {
                    try {
                      await aiApi("/api/ai/command-center/providers", {
                        method: "POST",
                        body: JSON.stringify({
                          ...provForm,
                          temperature: Number(provForm.temperature || 0.2),
                          api_key: provForm.api_key || null,
                        }),
                      });
                      setProvForm({ name: "", provider_type: "ollama", base_url: "http://localhost:11434", api_key: "", temperature: "0.2", is_default: false });
                      pushToast("Provider added", "success");
                      loadBootstrap();
                    } catch (e) {
                      pushToast(e instanceof Error ? e.message : "Failed to add provider", "error");
                    }
                  }}
                  className="glass-pill-active rounded-xl px-4 py-2 text-white font-medium cursor-pointer"
                >
                  Save Provider
                </button>
              </div>
            </GlassCard>
          )}
        </div>
      )}

      {/* Agents Tab */}
      {tab === "agents" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {agents.map((a) => (
              <GlassCard key={a.id} className="space-y-2.5 flex flex-col justify-between">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-nx-text">{a.name}</h3>
                    <span className="px-2 py-0.5 rounded-full bg-nx-chip border border-nx text-[10px] text-nx-muted">
                      {a.is_builtin ? "Built-in" : "Custom"}
                    </span>
                  </div>
                  <p className="text-xs text-nx-muted">{a.description}</p>
                  <div className="text-[10px] text-nx-subtle-text">
                    Profile: <strong className="text-nx-secondary">{a.permission_profile}</strong> · Tools: {a.enabled_tools.length}
                  </div>
                </div>
                <button
                  onClick={() => createNewSession(a.id)}
                  className="w-full py-1.5 rounded-lg bg-nx-chip border border-nx text-xs font-medium text-nx-text hover:bg-nx-hover cursor-pointer"
                >
                  Start Session with {a.name}
                </button>
              </GlassCard>
            ))}
          </div>

          {isAdmin && (
            <GlassCard className="space-y-3">
              <h3 className="text-sm font-semibold text-nx-text">Create Custom Agent</h3>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <input value={agentForm.slug} onChange={(e) => setAgentForm((s) => ({ ...s, slug: e.target.value.toLowerCase() }))} placeholder="slug (e.g. db-ops)" className="glass-input rounded-xl px-3 py-2" />
                <input value={agentForm.name} onChange={(e) => setAgentForm((s) => ({ ...s, name: e.target.value }))} placeholder="Agent Name" className="glass-input rounded-xl px-3 py-2" />
                <select value={agentForm.permission_profile} onChange={(e) => setAgentForm((s) => ({ ...s, permission_profile: e.target.value }))} className="glass-input rounded-xl px-3 py-2">
                  <option value="read_only">read_only</option>
                  <option value="low_risk">low_risk</option>
                  <option value="operator">operator</option>
                  <option value="admin">admin</option>
                </select>
              </div>
              <input value={agentForm.description} onChange={(e) => setAgentForm((s) => ({ ...s, description: e.target.value }))} placeholder="Description" className="glass-input w-full rounded-xl px-3 py-2 text-xs" />
              <textarea rows={2} value={agentForm.system_instructions} onChange={(e) => setAgentForm((s) => ({ ...s, system_instructions: e.target.value }))} placeholder="System instructions..." className="glass-input w-full rounded-xl px-3 py-2 text-xs" />
              <div className="flex flex-wrap gap-2 text-[11px]">
                {toolsMeta.map((t) => {
                  const checked = agentForm.enabled_tools.includes(t.name);
                  return (
                    <label key={t.name} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-nx-chip border border-nx cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setAgentForm((s) => ({
                            ...s,
                            enabled_tools: checked
                              ? s.enabled_tools.filter((x) => x !== t.name)
                              : [...s.enabled_tools, t.name],
                          }))
                        }
                      />
                      <span className="font-mono text-nx-secondary">{t.name}</span>
                    </label>
                  );
                })}
              </div>
              <button
                onClick={async () => {
                  try {
                    await aiApi("/api/ai/command-center/agents", {
                      method: "POST",
                      body: JSON.stringify(agentForm),
                    });
                    setAgentForm({ slug: "", name: "", description: "", system_instructions: "", permission_profile: "read_only", enabled_tools: ["read_inventory_hosts"] });
                    pushToast("Custom agent created", "success");
                    loadBootstrap();
                  } catch (e) {
                    pushToast(e instanceof Error ? e.message : "Failed to create agent", "error");
                  }
                }}
                className="glass-pill-active px-4 py-2 rounded-xl text-xs font-medium text-white cursor-pointer"
              >
                Create Agent
              </button>
            </GlassCard>
          )}
        </div>
      )}

      {/* Approvals Tab */}
      {tab === "approvals" && (
        <div className="space-y-3">
          {approvals.length === 0 ? (
            <GlassCard className="py-10 text-center text-xs text-nx-muted">
              No approval requests recorded yet.
            </GlassCard>
          ) : (
            approvals.map((a) => (
              <GlassCard key={a.id} className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="space-y-1 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-nx-text">{a.summary}</span>
                    <StatusIndicator
                      status={a.status === "approved" ? "online" : a.status === "rejected" ? "error" : "warning"}
                      label={a.status}
                    />
                  </div>
                  <div className="text-[11px] font-mono text-nx-muted">
                    Tool: {a.tool_name} · Risk: {a.risk_level} · Args: {JSON.stringify(a.arguments)}
                  </div>
                </div>
                {isAdmin && a.status === "pending" && (
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => handleApproval(a.id, "approve")}
                      className="nx-badge-success px-3 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                    >
                      <CheckCircle2 size={13} /> Approve &amp; Run
                    </button>
                    <button
                      onClick={() => handleApproval(a.id, "reject")}
                      className="nx-badge-error px-3 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                    >
                      <XCircle size={13} /> Reject
                    </button>
                  </div>
                )}
              </GlassCard>
            ))
          )}
        </div>
      )}
    </div>
  );
}
