import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  CheckCircle2,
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
  file: File;
  remotePath: string;
  progress: number;
  status: "uploading" | "completed" | "failed" | "cancelled";
  error?: string;
  xhr?: XMLHttpRequest;
}

interface SftpTabProps {
  hosts: LinuxHost[];
  profiles: SshProfile[];
  initialTarget: { hostId: number; profileId?: number | null } | null;
  onConsumeTarget: () => void;
}

function joinPosix(dir: string, name: string): string {
  const cleanDir = dir.endsWith("/") ? dir.slice(0, -1) : dir;
  return `${cleanDir || ""}/${name}`.replace(/\/+/g, "/");
}

export function SftpTab({ hosts, profiles, initialTarget, onConsumeTarget }: SftpTabProps) {
  const verifiedHosts = hosts.filter((h) => h.fingerprint_verified);
  const [targetValue, setTargetValue] = useState<string>("");
  const [sshUser, setSshUser] = useState("ansible");
  const [sshPort, setSshPort] = useState(22);

  const [currentPath, setCurrentPath] = useState("/");
  const [pathInput, setPathInput] = useState("/");
  const [entries, setEntries] = useState<SftpEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Local pane staged files
  const [localFiles, setLocalFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Transfer queue & history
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
      const rows = await remoteApiFetch<SftpTransferLog[]>("/api/terminal/sftp/transfers?limit=30");
      setHistory(rows);
    } catch {
      // ignore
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
    if (initialTarget.profileId) {
      setTargetValue(`p:${initialTarget.profileId}`);
    } else {
      setTargetValue(`h:${initialTarget.hostId}`);
    }
    onConsumeTarget();
  }, [initialTarget, onConsumeTarget]);

  const uploadSingleFile = (file: File, destDir: string, existingQueueId?: string) => {
    const t = resolveTarget();
    if (!t) {
      setNotice({ type: "err", text: "Select an SFTP target first." });
      return;
    }
    const remotePath = joinPosix(destDir, file.name);
    const id = existingQueueId || `tx-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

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
      file,
      remotePath,
      progress: 0,
      status: "uploading",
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
        const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
        setQueue((prev) => prev.map((x) => (x.id === id ? { ...x, progress: pct } : x)));
      }
    };

    xhr.onload = async () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        setQueue((prev) =>
          prev.map((x) => (x.id === id ? { ...x, progress: 100, status: "completed", xhr: undefined } : x))
        );
        await browse(destDir);
      } else {
        let msg = xhr.statusText || "Upload failed";
        try {
          msg = JSON.parse(xhr.responseText).detail || msg;
        } catch {
          // ignore
        }
        setQueue((prev) =>
          prev.map((x) => (x.id === id ? { ...x, status: "failed", error: msg, xhr: undefined } : x))
        );
      }
      await loadHistory();
    };

    xhr.onerror = () => {
      setQueue((prev) =>
        prev.map((x) =>
          x.id === id ? { ...x, status: "failed", error: "Network error", xhr: undefined } : x
        )
      );
      loadHistory();
    };

    xhr.onabort = () => {
      setQueue((prev) =>
        prev.map((x) =>
          x.id === id ? { ...x, status: "cancelled", error: "Cancelled", xhr: undefined } : x
        )
      );
    };

    const formData = new FormData();
    formData.append("file", file);
    xhr.send(formData);
  };

  const handleUploadStaged = () => {
    if (localFiles.length === 0) return;
    localFiles.forEach((f) => uploadSingleFile(f, currentPath));
    setLocalFiles([]);
  };

  const handleDownload = async (entry: SftpEntry) => {
    const t = resolveTarget();
    if (!t) return;
    setNotice(null);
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
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "Download failed");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = entry.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setNotice({ type: "ok", text: `Downloaded ${entry.filename}.` });
      await loadHistory();
    } catch (err: any) {
      setNotice({ type: "err", text: err.message });
    }
  };

  const handleMkdir = async (e: React.FormEvent) => {
    e.preventDefault();
    const t = resolveTarget();
    if (!t || !mkdirName.trim()) return;
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/mkdir`, {
        method: "POST",
        body: JSON.stringify({
          path: joinPosix(currentPath, mkdirName.trim()),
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
    if (!t || !renameTarget || !renameNewName.trim()) return;
    const parentDir = currentPath === "/" ? "/" : currentPath;
    const newPath = joinPosix(parentDir, renameNewName.trim());
    try {
      await remoteApiFetch(`/api/terminal/sftp/${t.hostId}/rename`, {
        method: "POST",
        body: JSON.stringify({
          old_path: renameTarget.full_path,
          new_path: newPath,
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
    const modeInt = parseInt(chmodMode.trim(), 8);
    if (Number.isNaN(modeInt) || modeInt < 0 || modeInt > 0o7777) {
      setNotice({ type: "err", text: "Enter a valid octal mode (e.g. 644 or 755)." });
      return;
    }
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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-white">SFTP File Manager</h2>
          <p className="text-xs text-slate-400">
            Dual-pane browser with AsyncSSH transfers, real progress tracking, cancellation, and path validation.
          </p>
        </div>
      </div>

      {/* Target selector */}
      <div className="flex flex-wrap items-center gap-2 p-3 rounded-xl bg-[#0b1324] border border-slate-800/80 text-xs">
        <select
          value={targetValue}
          onChange={(e) => setTargetValue(e.target.value)}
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

        {isHostTarget && (
          <>
            <input
              value={sshUser}
              onChange={(e) => setSshUser(e.target.value)}
              placeholder="user"
              className="w-28 px-2.5 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
            <input
              type="number"
              value={sshPort}
              onChange={(e) => setSshPort(Number(e.target.value))}
              className="w-20 px-2.5 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
          </>
        )}

        <button
          onClick={() => browse(currentPath)}
          disabled={!targetValue || loading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
        >
          {loading ? <LoaderCircle size={13} className="animate-spin" /> : <RefreshCw size={13} />}
          Browse
        </button>
      </div>

      {notice && (
        <div
          className={`flex items-center justify-between gap-2 p-3 rounded-xl border text-xs ${
            notice.type === "ok"
              ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
              : "bg-rose-500/10 border-rose-500/30 text-rose-300"
          }`}
        >
          <span className="flex items-center gap-2">
            {notice.type === "ok" ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
            {notice.text}
          </span>
          <button onClick={() => setNotice(null)}><X size={13} /></button>
        </div>
      )}

      {/* Dual Pane */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* Left Pane: Local Files Staging / Upload */}
        <div className="xl:col-span-4 rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 flex flex-col gap-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-white">
              <HardDrive size={14} className="text-blue-400" /> Local Files
            </span>
            <button
              onClick={() => fileInputRef.current?.click()}
              className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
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

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              if (e.dataTransfer.files?.length) {
                setLocalFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)]);
              }
            }}
            className={`rounded-lg border-2 border-dashed p-5 text-center transition-colors ${
              dragging
                ? "border-blue-400 bg-blue-500/10 text-blue-200"
                : "border-slate-700 bg-[#070d19] text-slate-400"
            }`}
          >
            <Upload size={20} className="mx-auto mb-1.5 text-slate-500" />
            <p className="font-medium text-slate-300">Drop files here to stage for upload</p>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Destination: <span className="font-mono text-slate-400">{currentPath}</span>
            </p>
          </div>

          <div className="flex-1 min-h-[160px] max-h-[280px] overflow-y-auto space-y-1.5">
            {localFiles.length === 0 ? (
              <div className="py-6 text-center text-slate-600 text-[11px]">
                No local files staged. Browsers restrict silent filesystem listing; pick or drop files to upload.
              </div>
            ) : (
              localFiles.map((f, idx) => (
                <div
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-[#070d19] border border-slate-800"
                >
                  <div className="min-w-0">
                    <div className="text-slate-200 truncate">{f.name}</div>
                    <div className="text-[10px] text-slate-500">{formatBytes(f.size)}</div>
                  </div>
                  <button
                    onClick={() => setLocalFiles((prev) => prev.filter((_, i) => i !== idx))}
                    className="text-slate-500 hover:text-rose-400 shrink-0"
                  >
                    <X size={13} />
                  </button>
                </div>
              ))
            )}
          </div>

          <button
            onClick={handleUploadStaged}
            disabled={localFiles.length === 0 || !targetValue}
            className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white font-medium"
          >
            <Upload size={13} /> Upload {localFiles.length > 0 ? `(${localFiles.length})` : ""} to{" "}
            <span className="font-mono truncate max-w-[140px]">{currentPath}</span>
          </button>
        </div>

        {/* Right Pane: Remote Browser */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (targetValue && e.dataTransfer.files?.length) {
              Array.from(e.dataTransfer.files).forEach((f) => uploadSingleFile(f, currentPath));
            }
          }}
          className="xl:col-span-8 rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 flex flex-col gap-3 text-xs"
        >
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={goUp}
              disabled={!targetValue || currentPath === "/"}
              title="Parent directory"
              className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-200 border border-slate-700"
            >
              <ArrowUp size={14} />
            </button>
            <form
              className="flex-1 flex gap-1.5"
              onSubmit={(e) => {
                e.preventDefault();
                browse(pathInput);
              }}
            >
              <input
                value={pathInput}
                onChange={(e) => setPathInput(e.target.value)}
                placeholder="/var/log"
                className="flex-1 px-3 py-1.5 rounded-lg bg-[#070d19] border border-slate-800 text-white font-mono"
              />
              <button
                type="submit"
                disabled={!targetValue}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-200 border border-slate-700"
              >
                Go
              </button>
            </form>
            <button
              onClick={() => {
                setMkdirName("");
                setMkdirOpen(true);
              }}
              disabled={!targetValue}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-200 border border-slate-700"
            >
              <FolderPlus size={13} /> New Folder
            </button>
          </div>

          <div className="overflow-x-auto max-h-[360px] rounded-lg border border-slate-800 bg-[#070d19]">
            <table className="w-full text-left text-[11px]">
              <thead className="bg-[#0b1324] text-slate-400 uppercase text-[10px] border-b border-slate-800 sticky top-0">
                <tr>
                  <th className="py-2 px-3">Name</th>
                  <th className="py-2 px-3">Size</th>
                  <th className="py-2 px-3">Perms</th>
                  <th className="py-2 px-3">Modified</th>
                  <th className="py-2 px-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {entries.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-slate-500">
                      {loading
                        ? "Loading remote directory..."
                        : targetValue
                        ? "Directory empty or click Browse to load."
                        : "Select a saved SSH profile or verified host to browse remote files."}
                    </td>
                  </tr>
                ) : (
                  entries.map((entry) => (
                    <tr key={entry.full_path} className="hover:bg-slate-800/30">
                      <td className="py-2 px-3">
                        <button
                          onClick={() => (entry.is_dir ? browse(entry.full_path) : undefined)}
                          className={`inline-flex items-center gap-2 ${
                            entry.is_dir ? "text-blue-300 hover:underline font-medium" : "text-slate-200"
                          }`}
                        >
                          {entry.is_dir ? (
                            <Folder size={13} className="text-amber-400 shrink-0" />
                          ) : (
                            <File size={13} className="text-slate-400 shrink-0" />
                          )}
                          {entry.filename}
                        </button>
                      </td>
                      <td className="py-2 px-3 text-slate-400">
                        {entry.is_dir ? "—" : formatBytes(entry.size)}
                      </td>
                      <td className="py-2 px-3 font-mono text-slate-400">{entry.permissions}</td>
                      <td className="py-2 px-3 text-slate-500">
                        {formatRelativeTime(entry.mtime)}
                      </td>
                      <td className="py-2 px-3">
                        <div className="flex items-center justify-end gap-1">
                          {!entry.is_dir && (
                            <button
                              onClick={() => handleDownload(entry)}
                              title="Download"
                              className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-blue-300"
                            >
                              <Download size={12} />
                            </button>
                          )}
                          <button
                            onClick={() => {
                              setRenameTarget(entry);
                              setRenameNewName(entry.filename);
                            }}
                            title="Rename"
                            className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                          >
                            <Pencil size={12} />
                          </button>
                          <button
                            onClick={() => {
                              setChmodTarget(entry);
                              setChmodMode(entry.permissions || "644");
                            }}
                            title="Change permissions (chmod)"
                            className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-amber-300"
                          >
                            <Shield size={12} />
                          </button>
                          <button
                            onClick={() => setDeleteTarget(entry)}
                            title="Delete"
                            className="p-1 rounded bg-slate-800 hover:bg-rose-500/20 text-rose-400"
                          >
                            <Trash2 size={12} />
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

      {/* Live Upload Queue */}
      {queue.length > 0 && (
        <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-white uppercase tracking-wider">
              Transfer Queue
            </h3>
            <button
              onClick={() => setQueue((prev) => prev.filter((q) => q.status === "uploading"))}
              className="text-[11px] text-slate-400 hover:text-white"
            >
              Clear finished
            </button>
          </div>
          <div className="space-y-2">
            {queue.map((q) => (
              <div
                key={q.id}
                className="p-2.5 rounded-lg bg-[#070d19] border border-slate-800 flex flex-wrap items-center gap-3"
              >
                <div className="flex-1 min-w-[200px]">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-200 font-mono truncate">{q.remotePath}</span>
                    <span className="text-slate-400">
                      {q.status === "uploading" ? `${q.progress}%` : q.status}
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-800 mt-1 overflow-hidden">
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
                  {q.error && <div className="text-[10px] text-rose-400 mt-1">{q.error}</div>}
                </div>
                {q.status === "uploading" ? (
                  <button
                    onClick={() => q.xhr?.abort()}
                    className="px-2 py-1 rounded bg-slate-800 hover:bg-rose-600/30 text-rose-300 text-[11px]"
                  >
                    Cancel
                  </button>
                ) : (q.status === "failed" || q.status === "cancelled") ? (
                  <button
                    onClick={() => {
                      const dir = q.remotePath.slice(0, q.remotePath.lastIndexOf("/")) || "/";
                      uploadSingleFile(q.file, dir, q.id);
                    }}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded bg-blue-600/30 text-blue-300 text-[11px]"
                  >
                    <RotateCcw size={11} /> Retry
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Server Transfer History */}
      <div className="rounded-xl bg-[#0b1324] border border-slate-800/80 p-4 space-y-2 text-xs">
        <div className="flex items-center justify-between">
          <button
            onClick={() => setShowHistory((v) => !v)}
            className="text-xs font-semibold text-white uppercase tracking-wider"
          >
            SFTP Transfer History ({history.length})
          </button>
          <button
            onClick={loadHistory}
            className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 text-slate-300 text-[11px]"
          >
            <RefreshCw size={11} /> Refresh
          </button>
        </div>
        {showHistory && (
          <div className="overflow-x-auto max-h-56">
            <table className="w-full text-left text-[11px]">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-1.5 pr-3">Host</th>
                  <th className="py-1.5 pr-3">Op</th>
                  <th className="py-1.5 pr-3">Path</th>
                  <th className="py-1.5 pr-3">Size</th>
                  <th className="py-1.5 pr-3">Status</th>
                  <th className="py-1.5">When</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-4 text-center text-slate-500">
                      No SFTP operations recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.map((h) => (
                    <tr key={h.id}>
                      <td className="py-1.5 pr-3 text-slate-200">{h.hostname || `host#${h.host_id}`}</td>
                      <td className="py-1.5 pr-3 uppercase text-[10px] text-blue-300">{h.operation}</td>
                      <td className="py-1.5 pr-3 font-mono text-slate-400 max-w-xs truncate">{h.remote_path}</td>
                      <td className="py-1.5 pr-3 text-slate-400">{h.size_bytes > 0 ? formatBytes(h.size_bytes) : "—"}</td>
                      <td className="py-1.5 pr-3">
                        <span className={h.status === "success" ? "text-emerald-400" : "text-rose-400"}>
                          {h.status}
                        </span>
                      </td>
                      <td className="py-1.5 text-slate-500">{formatRelativeTime(h.created_at)}</td>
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
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form onSubmit={handleMkdir} className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Create Remote Folder</h3>
            <input
              required
              autoFocus
              value={mkdirName}
              onChange={(e) => setMkdirName(e.target.value)}
              placeholder="Folder name"
              className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setMkdirOpen(false)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-3 py-1.5 rounded-lg bg-blue-600 text-white font-medium">Create</button>
            </div>
          </form>
        </div>
      )}

      {renameTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form onSubmit={handleRename} className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Rename Item</h3>
            <input
              required
              autoFocus
              value={renameNewName}
              onChange={(e) => setRenameNewName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setRenameTarget(null)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-3 py-1.5 rounded-lg bg-blue-600 text-white font-medium">Rename</button>
            </div>
          </form>
        </div>
      )}

      {chmodTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form onSubmit={handleChmod} className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Change Permissions</h3>
            <div className="font-mono text-[11px] text-slate-400 break-all">{chmodTarget.full_path}</div>
            <input
              required
              autoFocus
              value={chmodMode}
              onChange={(e) => setChmodMode(e.target.value)}
              placeholder="644"
              className="w-full px-3 py-2 rounded-lg bg-[#070d19] border border-slate-800 text-white font-mono"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setChmodTarget(null)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button type="submit" className="px-3 py-1.5 rounded-lg bg-blue-600 text-white font-medium">Apply</button>
            </div>
          </form>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-sm bg-[#0b1324] border border-slate-800 rounded-2xl p-5 space-y-3 text-xs">
            <h3 className="text-sm font-bold text-white">Delete Remote Item</h3>
            <p className="text-slate-400 break-all">
              Confirm permanent deletion of{" "}
              <span className="font-mono text-white">{deleteTarget.full_path}</span>
              {deleteTarget.is_dir ? " (empty directory only)" : ""}?
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteTarget(null)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">Cancel</button>
              <button onClick={handleDelete} className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-medium">Delete</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
