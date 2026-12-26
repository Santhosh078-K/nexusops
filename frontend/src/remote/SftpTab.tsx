import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  CheckCircle2,
  ChevronRight,
  Download,
  File,
  Folder,
  FolderPlus,
  HardDrive,
  LoaderCircle,
  Pencil,
  RefreshCw,
  RotateCcw,
  Shield,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { getToken } from "../services/api";
import {
  formatBytes,
  formatRelativeTime,
  remoteApiFetch,
  type LinuxHost,
  type SftpEntry,
  type SftpTransferLog,
  type SshProfile,
} from "./types";

interface QueueItem {
  id: string;
  direction: "upload" | "download";
  filename: string;
  remotePath: string;
  progress: number;
  bytesDone: number;
  bytesTotal: number;
  status: "transferring" | "completed" | "failed" | "cancelled";
  error?: string;
  file?: File;
  xhr?: XMLHttpRequest;
  abortController?: AbortController;
}

interface SftpTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  initialTarget: { hostId: number; profileId?: number | null; reqId: number } | null;
  onConsumeTarget: () => void;
}

function joinPosix(dir: string, name: string): string {
  const cleanDir = dir.endsWith("/") ? dir.slice(0, -1) : dir;
  return `${cleanDir || ""}/${name}`.replace(/\/+/g, "/");
}

function buildBreadcrumbs(path: string): { label: string; path: string }[] {
  const parts = path.split("/").filter(Boolean);
  const crumbs = [{ label: "/", path: "/" }];
  let acc = "";
  for (const part of parts) {
    acc += `/${part}`;
    crumbs.push({ label: part, path: acc });
  }
  return crumbs;
}

export function SftpTab({ hosts, profiles, initialTarget, onConsumeTarget }: SftpTabProps) {
  const verifiedHosts = hosts.filter((h) => h.fingerprint_verified);
  const [targetValue, setTargetValue] = useState<string>("");
  const [sshUser, setSshUser] = useState("ansible");
  const [sshPort, setSshPort] = useState(22);

  const [currentPath, setCurrentPath] = useState("/");
  const [editingPath, setEditingPath] = useState(false);
  const [pathInput, setPathInput] = useState("/");
  const [entries, setEntries] = useState<SftpEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Local pane staged files
  const [localFiles, setLocalFiles] = useState<File[]>([]);
  const [dragZone, setDragZone] = useState<"local" | "remote" | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const autoBrowsePendingRef = useRef(false);

  // Unified upload/download transfer queue & server history
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [history, setHistory] = useState<SftpTransferLog[]>([]);
  const [showHistory, setShowHistory] = useState(true);

  // Action modals
  const [mkdirOpen, setMkdirOpen] = useState(false);
  const [mkdirName, setMkdirName] = useState("");
  const [renameTarget, setRenameTarget] = useState<SftpEntry | null>(null);
  const [renameNewName, setRenameNewName] = useState("");
  const [chmodTarget, setChmodTarget] = useState<SftpEntry | null>(null);
  const [chmodMode, setChmodMode] = useState("644");
  const [deleteTarget, setDeleteTarget] = useState<SftpEntry | null>(null);

  const resolveTarget = useCallback((): {
    hostId: number;
    profileId: number | null;
    user: string;
    port: number;
  } | null => {
    if (!targetValue) return null;
    if (targetValue.startsWith("p:")) {
      const pid = Number(targetValue.slice(2));
      const p = profiles.find((x) => x.id === pid);
      if (!p) return null;
      return { hostId: p.host_id, profileId: p.id, user: p.ssh_username, port: p.ssh_port };
    }
    if (targetValue.startsWith("h:")) {
      const hid = Number(targetValue.slice(2));
      const h = verifiedHosts.find((x) => x.id === hid);
      if (!h) return null;
      return { hostId: h.id, profileId: null, user: sshUser, port: sshPort };
    }
    return null;
  }, [targetValue, profiles, verifiedHosts, sshUser, sshPort]);

  const loadHistory = useCallback(async () => {
    try {
      const rows = await remoteApiFetch<SftpTransferLog[]>("/api/terminal/sftp/transfers?limit=40");
      setHistory(rows);
    } catch {
      // ignore transient error
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const browse = useCallback(
    async (pathToLoad: string) => {
      const t = resolveTarget();
      if (!t) return;
      setLoading(true);
      setNotice(null);
      try {
        const qs = new URLSearchParams({
          path: pathToLoad,
          ssh_username: t.user,
          ssh_port: String(t.port),
        });
        if (t.profileId) qs.set("profile_id", String(t.profileId));
        const res = await remoteApiFetch<{ path: string; items: SftpEntry[] }>(
          `/api/terminal/sftp/${t.hostId}/list?${qs.toString()}`
        );
        setCurrentPath(res.path);
        setPathInput(res.path);
        setEntries(res.items);
        setEditingPath(false);
      } catch (err: any) {
        setNotice({ type: "err", text: err.message });
      } finally {
        setLoading(false);
      }
    },
    [resolveTarget]
  );

  useEffect(() => {
    if (!initialTarget) return;
    autoBrowsePendingRef.current = true;
    if (initialTarget.profileId) {
      setTargetValue(`p:${initialTarget.profileId}`);
    } else {
      setTargetValue(`h:${initialTarget.hostId}`);
    }
    onConsumeTarget();
  }, [initialTarget, onConsumeTarget]);

  useEffect(() => {
    if (autoBrowsePendingRef.current && targetValue) {
      autoBrowsePendingRef.current = false;
      browse("/");
    }
  }, [targetValue, browse]);

  const uploadSingleFile = (file: File, destDir: string, existingQueueId?: string) => {
    const t = resolveTarget();
    if (!t) {
      setNotice({ type: "err", text: "Select a target SSH profile or host first." });
      return;
    }
    const remotePath = joinPosix(destDir, file.name);
    const id = existingQueueId || `up-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

    const qs = new URLSearchParams({
      remote_path: remotePath,
      ssh_username: t.user,
      ssh_port: String(t.port),
    });
    if (t.profileId) qs.set("profile_id", String(t.profileId));

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/terminal/sftp/${t.hostId}/upload?${qs.toString()}`);
    const token = getToken();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);

    const newItem: QueueItem = {
      id,
      direction: "upload",
      filename: file.name,
      remotePath,
      progress: 0,
      bytesDone: 0,
      bytesTotal: file.size,
      status: "transferring",
      file,
      xhr,
    };

    setQueue((prev) => {
      const idx = prev.findIndex((x) => x.id === id);
      if (idx >= 0) {
        const copy = [...prev];
        copy[idx] = newItem;
        return copy;
      }
      return [newItem, ...prev];
    });

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        const pct = Math.min(99, Math.round((ev.loaded / ev.total) * 100));
        setQueue((prev) =>
          prev.map((x) =>
            x.id === id ? { ...x, progress: pct, bytesDone: ev.loaded, bytesTotal: ev.total } : x
          )
        );
      }
    };

    xhr.onload = async () => {
      let parsed: any = null;
      try {
        parsed = JSON.parse(xhr.responseText);
      } catch {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && parsed?.status === "uploaded") {
        setQueue((prev) =>
          prev.map((x) =>
            x.id === id
              ? { ...x, progress: 100, bytesDone: parsed.bytes ?? file.size, status: "completed", xhr: undefined }
              : x
          )
        );
        await browse(destDir);
      } else {
        const msg = parsed?.detail || xhr.statusText || "Upload rejected by server";
        setQueue((prev) =>
          prev.map((x) => (x.id === id ? { ...x, status: "failed", error: msg, xhr: undefined } : x))
        );
      }
      await loadHistory();
    };

    xhr.onerror = () => {
      setQueue((prev) =>
        prev.map((x) =>
          x.id === id ? { ...x, status: "failed", error: "Network error during upload", xhr: undefined } : x
        )
      );
      loadHistory();
    };

    xhr.onabort = () => {
      setQueue((prev) =>
        prev.map((x) =>
          x.id === id ? { ...x, status: "cancelled", error: "Cancelled by user", xhr: undefined } : x
        )
      );
    };

    const formData = new FormData();
    formData.append("file", file);
    xhr.send(formData);
  };

  const handleDownload = async (entry: SftpEntry, existingQueueId?: string) => {
    const t = resolveTarget();
    if (!t) return;
    setNotice(null);

    const id = existingQueueId || `dl-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const ac = new AbortController();

    const newItem: QueueItem = {
      id,
      direction: "download",
      filename: entry.filename,
      remotePath: entry.full_path,
      progress: 0,
      bytesDone: 0,
      bytesTotal: entry.size || 0,
      status: "transferring",
      abortController: ac,
    };

    setQueue((prev) => {
      const idx = prev.findIndex((x) => x.id === id);
      if (idx >= 0) {
        const copy = [...prev];
        copy[idx] = newItem;
        return copy;
      }
      return [newItem, ...prev];
    });

    try {
      const qs = new URLSearchParams({
        path: entry.full_path,
        ssh_username: t.user,
        ssh_port: String(t.port),
      });
      if (t.profileId) qs.set("profile_id", String(t.profileId));
      const token = getToken();
      const res = await fetch(`/api/terminal/sftp/${t.hostId}/download?${qs.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: ac.signal,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "Download failed");
      }

      const total = Number(res.headers.get("Content-Length") || entry.size || 0);
      if (!res.body) {
        throw new Error("Streaming response unavailable.");
      }

      const reader = res.body.getReader();
      const chunks: Uint8Array[] = [];
      let received = 0;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) {
          chunks.push(value);
          received += value.length;
          const pct = total > 0 ? Math.min(99, Math.round((received / total) * 100)) : 50;
          setQueue((prev) =>
            prev.map((x) =>
              x.id === id ? { ...x, progress: pct, bytesDone: received, bytesTotal: total } : x
            )
          );
        }
      }

      const blobParts = chunks.map(
        (c) => c.buffer.slice(c.byteOffset, c.byteOffset + c.byteLength) as ArrayBuffer
      );
      const blob = new Blob(blobParts, { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = entry.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);

      setQueue((prev) =>
        prev.map((x) =>
          x.id === id
            ? { ...x, progress: 100, bytesDone: received, bytesTotal: total || received, status: "completed", abortController: undefined }
            : x
        )
      );
      await loadHistory();
    } catch (err: any) {
      if (err?.name === "AbortError") {
        setQueue((prev) =>
          prev.map((x) =>
            x.id === id ? { ...x, status: "cancelled", error: "Cancelled by user", abortController: undefined } : x
          )
        );
      } else {
        setQueue((prev) =>
          prev.map((x) =>
            x.id === id ? { ...x, status: "failed", error: err.message, abortController: undefined } : x
          )
        );
      }
      await loadHistory();
    }
  };

  const handleUploadStaged = () => {
    if (localFiles.length === 0) return;
    localFiles.forEach((f) => uploadSingleFile(f, currentPath));
    setLocalFiles([]);
  };

  const handleMkdir = async (e: React.FormEvent) => {
    e.preventDefault();
    const t = resolveTarget();
    const clean = mkdirName.trim();
    if (!t || !clean || clean.includes("/") || clean.includes("\\") || clean === "..") {
      setNotice({ type: "err", text: "Enter a valid single folder name." });
      return;
    }
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/mkdir`, {
        method: "POST",
        body: JSON.stringify({
          path: joinPosix(currentPath, clean),
          ssh_username: t.user,
          ssh_port: t.port,
          profile_id: t.profileId,
        }),
      });
      setMkdirOpen(false);
      setMkdirName("");
      await browse(currentPath);
      await loadHistory();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleRename = async (e: React.FormEvent) => {
    e.preventDefault();
    const t = resolveTarget();
    const clean = renameNewName.trim();
    if (!t || !renameTarget || !clean || clean.includes("/") || clean.includes("\\") || clean === "..") {
      setNotice({ type: "err", text: "Enter a valid filename without slashes or '..'." });
      return;
    }
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/rename`, {
        method: "POST",
        body: JSON.stringify({
          old_path: renameTarget.full_path,
          new_path: joinPosix(currentPath, clean),
          ssh_username: t.user,
          ssh_port: t.port,
          profile_id: t.profileId,
        }),
      });
      setRenameTarget(null);
      await browse(currentPath);
      await loadHistory();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleChmod = async (e: React.FormEvent) => {
    e.preventDefault();
    const t = resolveTarget();
    if (!t || !chmodTarget) return;
    if (!/^[0-7]{3,4}$/.test(chmodMode.trim())) {
      setNotice({ type: "err", text: "Enter a valid octal mode (e.g. 644 or 755)." });
      return;
    }
    const modeInt = parseInt(chmodMode.trim(), 8);
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/chmod`, {
        method: "POST",
        body: JSON.stringify({
          path: chmodTarget.full_path,
          mode: modeInt,
          ssh_username: t.user,
          ssh_port: t.port,
          profile_id: t.profileId,
        }),
      });
      setChmodTarget(null);
      await browse(currentPath);
      await loadHistory();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleDelete = async () => {
    const t = resolveTarget();
    if (!t || !deleteTarget) return;
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/delete`, {
        method: "POST",
        body: JSON.stringify({
          path: deleteTarget.full_path,
          confirmed: true,
          ssh_username: t.user,
          ssh_port: t.port,
          profile_id: t.profileId,
        }),
      });
      setDeleteTarget(null);
      await browse(currentPath);
      await loadHistory();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const goUp = () => {
    if (currentPath === "/") return;
    const parts = currentPath.split("/").filter(Boolean);
    parts.pop();
    browse("/" + parts.join("/"));
  };

  const isHostTarget = targetValue.startsWith("h:");
  const breadcrumbs = buildBreadcrumbs(currentPath);

  return (
    <div className="space-y-4">
      {/* Target selector bar */}
      <div className="flex flex-wrap items-center gap-2.5 p-3 rounded-xl bg-nx-surface border border-nx text-xs">
        <select
          value={targetValue}
          onChange={(e) => setTargetValue(e.target.value)}
          className="flex-1 min-w-[240px] px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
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

        {isHostTarget && (
          <>
            <input
              value={sshUser}
              onChange={(e) => setSshUser(e.target.value)}
              placeholder="user"
              className="w-28 px-2.5 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
            />
            <input
              type="number"
              min={1}
              max={65535}
              value={sshPort}
              onChange={(e) => setSshPort(Number(e.target.value))}
              className="w-20 px-2.5 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
            />
          </>
        )}

        <button
          onClick={() => browse(currentPath)}
          disabled={!targetValue || loading}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-semibold"
        >
          {loading ? <LoaderCircle size={14} className="animate-spin" /> : <RefreshCw size={14} />}
          {entries.length > 0 ? "Refresh" : "Connect"}
        </button>
      </div>

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 px-4 py-2.5 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : "bg-rose-500/10 border-rose-500/30 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.type === "ok" ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            {notice.text}
          </span>
          <button onClick={() => setNotice(null)}><X size={14} /></button>
        </div>
      )}

      {/* Desktop-style Dual Pane */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Left Pane: Local Files */}
        <div className="lg:col-span-4 rounded-xl bg-nx-surface border border-nx flex flex-col overflow-hidden text-xs">
          <div className="flex items-center justify-between px-4 py-3 border-b border-nx bg-nx-subtle">
            <span className="inline-flex items-center gap-2 text-sm font-semibold text-nx-text">
              <HardDrive size={15} className="text-blue-700 dark:text-blue-400" /> Local Files
            </span>
            <button
              onClick={() => fileInputRef.current?.click()}
              className="px-2.5 py-1 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary border border-nx"
            >
              Choose Files
            </button>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={(e) => {
                if (e.target.files) {
                  setLocalFiles((prev) => [...prev, ...Array.from(e.target.files!)]);
                  e.target.value = "";
                }
              }}
            />
          </div>

          <div className="p-4 flex-1 flex flex-col gap-3">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragZone("local");
              }}
              onDragLeave={() => setDragZone(null)}
              onDrop={(e) => {
                e.preventDefault();
                setDragZone(null);
                if (e.dataTransfer.files?.length) {
                  setLocalFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)]);
                }
              }}
              className={`rounded-xl border-2 border-dashed p-5 text-center transition-colors ${
                dragZone === "local"
                  ? "border-blue-400 bg-blue-500/10 text-blue-200"
                  : "border-nx bg-nx-subtle text-nx-muted"
              }`}
            >
              <Upload size={22} className="mx-auto mb-1.5 text-nx-subtle-text" />
              <p className="font-medium text-nx-secondary">Drop files here to stage</p>
              <p className="text-[11px] text-nx-subtle-text mt-1">
                Destination: <span className="font-mono text-nx-secondary">{currentPath}</span>
              </p>
            </div>

            <div className="flex-1 min-h-[200px] max-h-[300px] overflow-y-auto space-y-1.5">
              {localFiles.length === 0 ? (
                <div className="py-8 text-center text-nx-subtle-text">
                  Select or drop files to upload. (Browsers restrict silent local folder listing.)
                </div>
              ) : (
                localFiles.map((f, idx) => (
                  <div
                    key={`${f.name}-${idx}`}
                    className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-nx-subtle border border-nx"
                  >
                    <div className="min-w-0">
                      <div className="text-nx-text truncate font-medium">{f.name}</div>
                      <div className="text-[11px] text-nx-subtle-text">{formatBytes(f.size)}</div>
                    </div>
                    <button
                      onClick={() => setLocalFiles((prev) => prev.filter((_, i) => i !== idx))}
                      className="text-nx-subtle-text hover:text-rose-400 shrink-0"
                    >
                      <X size={14} />
                    </button>
                  </div>
                ))
              )}
            </div>

            <button
              onClick={handleUploadStaged}
              disabled={localFiles.length === 0 || !targetValue}
              className="w-full inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-semibold"
            >
              <Upload size={14} /> Upload {localFiles.length > 0 ? `${localFiles.length} file(s)` : "to Remote"}
            </button>
          </div>
        </div>

        {/* Right Pane: Remote Files with Breadcrumbs */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragZone("remote");
          }}
          onDragLeave={() => setDragZone(null)}
          onDrop={(e) => {
            e.preventDefault();
            setDragZone(null);
            if (targetValue && e.dataTransfer.files?.length) {
              Array.from(e.dataTransfer.files).forEach((f) => uploadSingleFile(f, currentPath));
            }
          }}
          className={`lg:col-span-8 rounded-xl bg-nx-surface border flex flex-col overflow-hidden text-xs transition-colors ${
            dragZone === "remote" ? "border-blue-400" : "border-nx"
          }`}
        >
          <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 border-b border-nx bg-nx-subtle">
            <button
              onClick={goUp}
              disabled={!targetValue || currentPath === "/"}
              title="Up one directory"
              className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-secondary border border-nx"
            >
              <ArrowUp size={14} />
            </button>

            {editingPath ? (
              <form
                className="flex-1 flex gap-1.5 min-w-[200px]"
                onSubmit={(e) => {
                  e.preventDefault();
                  browse(pathInput);
                }}
              >
                <input
                  autoFocus
                  value={pathInput}
                  onChange={(e) => setPathInput(e.target.value)}
                  className="flex-1 px-2.5 py-1.5 rounded-md bg-nx-surface border border-blue-500 text-nx-text font-mono"
                />
                <button type="submit" className="px-2.5 py-1 rounded-md bg-blue-600 text-white font-medium">
                  Go
                </button>
                <button type="button" onClick={() => setEditingPath(false)} className="px-2 py-1 rounded-md bg-nx-chip text-nx-secondary">
                  Cancel
                </button>
              </form>
            ) : (
              <div className="flex-1 flex items-center gap-0.5 overflow-x-auto min-w-[180px] px-2 py-1 rounded-md bg-nx-surface border border-nx">
                {breadcrumbs.map((crumb, idx) => (
                  <React.Fragment key={crumb.path}>
                    {idx > 1 && <ChevronRight size={13} className="text-slate-600 shrink-0" />}
                    <button
                      disabled={!targetValue}
                      onClick={() => browse(crumb.path)}
                      className="px-1.5 py-0.5 rounded hover:bg-nx-chip text-nx-secondary font-mono whitespace-nowrap"
                    >
                      {crumb.label}
                    </button>
                  </React.Fragment>
                ))}
                <button
                  onClick={() => {
                    setPathInput(currentPath);
                    setEditingPath(true);
                  }}
                  title="Edit path directly"
                  className="ml-auto px-1.5 py-0.5 text-[11px] text-nx-subtle-text hover:text-nx-secondary shrink-0"
                >
                  Edit
                </button>
              </div>
            )}

            <button
              onClick={() => {
                setMkdirName("");
                setMkdirOpen(true);
              }}
              disabled={!targetValue}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-nx-secondary border border-nx"
            >
              <FolderPlus size={14} /> New Folder
            </button>
          </div>

          <div className="flex-1 overflow-x-auto max-h-[420px]">
            <table className="w-full text-left text-xs">
              <thead className="bg-nx-subtle text-nx-muted border-b border-nx text-[11px] uppercase sticky top-0">
                <tr>
                  <th className="py-2.5 px-4 font-medium">Name</th>
                  <th className="py-2.5 px-4 font-medium">Size</th>
                  <th className="py-2.5 px-4 font-medium">Permissions</th>
                  <th className="py-2.5 px-4 font-medium">Modified</th>
                  <th className="py-2.5 px-4 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {entries.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-14 text-center text-sm text-nx-subtle-text">
                      {loading
                        ? "Reading remote directory..."
                        : targetValue
                        ? "Empty directory — drop files here to upload or create a folder."
                        : "Select a saved SSH profile or verified host above and click Connect."}
                    </td>
                  </tr>
                ) : (
                  entries.map((entry) => (
                    <tr key={entry.full_path} className="hover:bg-nx-chip">
                      <td className="py-2.5 px-4">
                        <button
                          onClick={() => (entry.is_dir ? browse(entry.full_path) : undefined)}
                          className={`inline-flex items-center gap-2 ${
                            entry.is_dir ? "text-blue-300 hover:underline font-medium" : "text-nx-text"
                          }`}
                        >
                          {entry.is_dir ? (
                            <Folder size={15} className="text-amber-700 dark:text-amber-400 shrink-0" />
                          ) : (
                            <File size={14} className="text-nx-muted shrink-0" />
                          )}
                          <span>{entry.filename}</span>
                        </button>
                      </td>
                      <td className="py-2.5 px-4 text-nx-muted">
                        {entry.is_dir ? "—" : formatBytes(entry.size)}
                      </td>
                      <td className="py-2.5 px-4 font-mono text-nx-secondary">{entry.permissions}</td>
                      <td className="py-2.5 px-4 text-nx-muted">
                        {formatRelativeTime(entry.mtime)}
                      </td>
                      <td className="py-2.5 px-4">
                        <div className="flex items-center justify-end gap-1">
                          {!entry.is_dir && (
                            <button
                              onClick={() => handleDownload(entry)}
                              title="Download"
                              className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-blue-700 dark:text-blue-300"
                            >
                              <Download size={13} />
                            </button>
                          )}
                          <button
                            onClick={() => {
                              setRenameTarget(entry);
                              setRenameNewName(entry.filename);
                            }}
                            title="Rename"
                            className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            onClick={() => {
                              setChmodTarget(entry);
                              setChmodMode(entry.permissions || "644");
                            }}
                            title="Permissions (chmod)"
                            className="p-1.5 rounded-md bg-nx-chip hover:bg-nx-hover text-amber-700 dark:text-amber-300"
                          >
                            <Shield size={13} />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(entry)}
                            title="Delete"
                            className="p-1.5 rounded-md bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400"
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Transfer Queue (Uploads & Streaming Downloads) */}
      {queue.length > 0 && (
        <div className="rounded-xl bg-nx-surface border border-nx p-4 space-y-2.5 text-xs">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-nx-text uppercase tracking-wider">
              Transfer Queue ({queue.length})
            </h3>
            <button
              onClick={() => setQueue((prev) => prev.filter((q) => q.status === "transferring"))}
              className="text-nx-muted hover:text-nx-text"
            >
              Clear finished
            </button>
          </div>
          <div className="space-y-2">
            {queue.map((q) => (
              <div
                key={q.id}
                className="p-3 rounded-lg bg-nx-subtle border border-nx flex flex-wrap items-center gap-3"
              >
                <div className="flex-1 min-w-[220px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-nx-secondary font-mono truncate">
                      <span className="uppercase text-[10px] font-sans px-1.5 py-0.5 rounded bg-nx-chip text-blue-700 dark:text-blue-300 mr-2">
                        {q.direction}
                      </span>
                      {q.remotePath}
                    </span>
                    <span className="text-nx-muted shrink-0">
                      {q.status === "transferring"
                        ? `${q.progress}% (${formatBytes(q.bytesDone)}${
                            q.bytesTotal > 0 ? ` / ${formatBytes(q.bytesTotal)}` : ""
                          })`
                        : q.status}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-nx-chip mt-1.5 overflow-hidden">
                    <div
                      className={`h-full transition-all ${
                        q.status === "completed"
                          ? "bg-emerald-500"
                          : q.status === "failed" || q.status === "cancelled"
                          ? "bg-rose-500"
                          : "bg-blue-500"
                      }`}
                      style={{ width: `${q.progress}%` }}
                    />
                  </div>
                  {q.error && <div className="text-[11px] text-rose-700 dark:text-rose-400 mt-1">{q.error}</div>}
                </div>
                {q.status === "transferring" ? (
                  <button
                    onClick={() => {
                      q.xhr?.abort();
                      q.abortController?.abort();
                    }}
                    className="px-2.5 py-1 rounded-md bg-nx-chip hover:bg-rose-600/30 text-rose-700 dark:text-rose-300"
                  >
                    Cancel
                  </button>
                ) : (q.status === "failed" || q.status === "cancelled") ? (
                  <button
                    onClick={() => {
                      if (q.direction === "upload" && q.file) {
                        const dir = q.remotePath.slice(0, q.remotePath.lastIndexOf("/")) || "/";
                        uploadSingleFile(q.file, dir, q.id);
                      } else if (q.direction === "download") {
                        handleDownload(
                          {
                            filename: q.filename,
                            full_path: q.remotePath,
                            is_dir: false,
                            size: q.bytesTotal,
                            permissions: "644",
                            mtime: null,
                            uid: null,
                            gid: null,
                          },
                          q.id
                        );
                      }
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-blue-600/25 text-blue-700 dark:text-blue-300"
                  >
                    <RotateCcw size={12} /> Retry
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Server Transfer History */}
      <div className="rounded-xl bg-nx-surface border border-nx overflow-hidden text-xs">
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-nx">
          <button
            onClick={() => setShowHistory((v) => !v)}
            className="text-xs font-semibold text-nx-text uppercase tracking-wider"
          >
            Transfer History ({history.length})
          </button>
          <button
            onClick={loadHistory}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-nx-chip text-nx-secondary"
          >
            <RefreshCw size={12} /> Refresh
          </button>
        </div>
        {showHistory && (
          <div className="overflow-x-auto max-h-56">
            <table className="w-full text-left text-xs">
              <thead className="bg-nx-subtle text-nx-muted border-b border-nx">
                <tr>
                  <th className="py-2 px-4">Host</th>
                  <th className="py-2 px-4">Operation</th>
                  <th className="py-2 px-4">Remote Path</th>
                  <th className="py-2 px-4">Size</th>
                  <th className="py-2 px-4">Status</th>
                  <th className="py-2 px-4">When</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-divider">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-6 text-center text-nx-subtle-text">
                      No SFTP operations recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.map((h) => (
                    <tr key={h.id}>
                      <td className="py-2 px-4 text-nx-secondary">{h.hostname || `host#${h.host_id}`}</td>
                      <td className="py-2 px-4 uppercase text-[11px] text-blue-700 dark:text-blue-300">{h.operation}</td>
                      <td className="py-2 px-4 font-mono text-nx-muted max-w-sm truncate" title={h.error_message || h.remote_path}>
                        {h.remote_path}
                      </td>
                      <td className="py-2 px-4 text-nx-muted">
                        {h.size_bytes > 0 ? formatBytes(h.size_bytes) : "—"}
                      </td>
                      <td className="py-2 px-4">
                        <span className={h.status === "success" ? "text-emerald-400" : "text-rose-400"}>
                          {h.status}
                        </span>
                      </td>
                      <td className="py-2 px-4 text-nx-subtle-text">{formatRelativeTime(h.created_at)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modals */}
      {mkdirOpen && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <form onSubmit={handleMkdir} className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-base font-bold text-nx-text">Create Remote Folder</h3>
            <input
              required
              autoFocus
              value={mkdirName}
              onChange={(e) => setMkdirName(e.target.value)}
              placeholder="Folder name"
              className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setMkdirOpen(false)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button type="submit" className="px-3.5 py-2 rounded-lg bg-blue-600 text-white font-semibold">Create</button>
            </div>
          </form>
        </div>
      )}

      {renameTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <form onSubmit={handleRename} className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-base font-bold text-nx-text">Rename Item</h3>
            <input
              required
              autoFocus
              value={renameNewName}
              onChange={(e) => setRenameNewName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setRenameTarget(null)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button type="submit" className="px-3.5 py-2 rounded-lg bg-blue-600 text-white font-semibold">Rename</button>
            </div>
          </form>
        </div>
      )}

      {chmodTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <form onSubmit={handleChmod} className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-base font-bold text-nx-text">Change Permissions</h3>
            <div className="font-mono text-nx-muted break-all">{chmodTarget.full_path}</div>
            <input
              required
              autoFocus
              value={chmodMode}
              onChange={(e) => setChmodMode(e.target.value)}
              placeholder="644"
              className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text font-mono"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setChmodTarget(null)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button type="submit" className="px-3.5 py-2 rounded-lg bg-blue-600 text-white font-semibold">Apply</button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-nx-surface border border-nx rounded-2xl p-5 space-y-4 text-xs">
            <h3 className="text-base font-bold text-nx-text">Delete Remote Item</h3>
            <p className="text-nx-muted break-all">
              Permanently delete <span className="font-mono text-nx-text">{deleteTarget.full_path}</span>
              {deleteTarget.is_dir ? " (empty directory only)" : ""}?
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3.5 py-2 rounded-lg bg-nx-chip text-nx-secondary">Cancel</button>
              <button onClick={handleDelete} className="px-3.5 py-2 rounded-lg bg-rose-600 text-white font-semibold">Delete</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
