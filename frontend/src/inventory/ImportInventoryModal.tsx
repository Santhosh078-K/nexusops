import { useState } from "react";
import { AlertTriangle, CheckCircle2, FileText, Upload, X } from "lucide-react";
import { commitInventoryImport, previewInventoryImport } from "../services/api";
import type { InventoryImportPreviewResponse } from "../types";

interface ImportInventoryModalProps {
  onClose: () => void;
  onImported: () => void;
}

export function ImportInventoryModal({ onClose, onImported }: ImportInventoryModalProps) {
  const [mode, setMode] = useState<"path" | "paste">("path");
  const [filePath, setFilePath] = useState("");
  const [iniContent, setIniContent] = useState("");
  const [overwriteExisting, setOverwriteExisting] = useState(false);
  const [preview, setPreview] = useState<InventoryImportPreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handlePreview = async () => {
    setError(null);
    setLoading(true);
    try {
      const payload = mode === "path" ? { file_path: filePath } : { ini_content: iniContent };
      const res = await previewInventoryImport(payload);
      setPreview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to parse inventory");
    } finally {
      setLoading(false);
    }
  };

  const handleCommit = async () => {
    setError(null);
    setCommitting(true);
    try {
      const payload =
        mode === "path"
          ? { file_path: filePath, overwrite_existing: overwriteExisting }
          : { ini_content: iniContent, overwrite_existing: overwriteExisting };
      await commitInventoryImport(payload);
      onImported();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import inventory");
    } finally {
      setCommitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="w-full max-w-3xl rounded-xl bg-nx-surface border border-nx shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        <div className="flex items-center justify-between px-6 py-4 border-b border-nx">
          <div className="flex items-center gap-2.5">
            <Upload className="w-5 h-5 text-teal-400" />
            <h2 className="text-lg font-semibold text-nx-text">Import Ansible INI Inventory</h2>
          </div>
          <button
            onClick={onClose}
            className="text-nx-muted hover:text-nx-text p-1 rounded-lg hover:bg-nx-chip"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 space-y-5 overflow-y-auto">
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => {
                setMode("path");
                setPreview(null);
              }}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                mode === "path"
                  ? "bg-teal-500/20 text-teal-300 border border-teal-500/40"
                  : "bg-nx-subtle text-nx-muted border border-nx hover:text-nx-text"
              }`}
            >
              Control Node File Path
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("paste");
                setPreview(null);
              }}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                mode === "paste"
                  ? "bg-teal-500/20 text-teal-300 border border-teal-500/40"
                  : "bg-nx-subtle text-nx-muted border border-nx hover:text-nx-text"
              }`}
            >
              Paste INI Content
            </button>
          </div>

          {mode === "path" ? (
            <div>
              <label className="block text-xs font-medium text-nx-muted mb-1.5">
                Ansible Inventory File Path (read-only, never modified)
              </label>
              <input
                type="text"
                value={filePath}
                onChange={(e) => setFilePath(e.target.value)}
                placeholder="/home/santhoshkumark/ansible-control/linux/hosts"
                className="w-full px-3.5 py-2.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary text-sm focus:outline-none focus:border-teal-500"
              />
            </div>
          ) : (
            <div>
              <label className="block text-xs font-medium text-nx-muted mb-1.5">
                Ansible INI Inventory Content
              </label>
              <textarea
                rows={7}
                value={iniContent}
                onChange={(e) => setIniContent(e.target.value)}
                placeholder={"[linux]\nkali-test ansible_host=192.168.1.50 ansible_user=kali\n\n[windows]\nwin-test ansible_host=192.168.1.60 ansible_connection=winrm ansible_port=5985"}
                className="w-full px-3.5 py-2.5 rounded-lg bg-nx-subtle border border-nx text-nx-secondary text-xs font-mono focus:outline-none focus:border-teal-500"
              />
            </div>
          )}

          {error && (
            <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {preview && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-lg bg-nx-subtle border border-nx">
                <div className="flex items-center gap-2 text-sm text-nx-secondary">
                  <FileText className="w-4 h-4 text-teal-400" />
                  <span>
                    Parsed <strong>{preview.groups.length}</strong> groups and{" "}
                    <strong>{preview.hosts.length}</strong> hosts
                  </span>
                </div>
                <label className="flex items-center gap-2 text-xs text-nx-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    checked={overwriteExisting}
                    onChange={(e) => setOverwriteExisting(e.target.checked)}
                    className="rounded border-nx bg-nx-subtle text-teal-500"
                  />
                  Update existing hosts
                </label>
              </div>

              {preview.warnings.length > 0 && (
                <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-700 dark:text-amber-300 text-xs space-y-1">
                  {preview.warnings.map((w, idx) => (
                    <div key={idx}>• {w}</div>
                  ))}
                </div>
              )}

              <div className="border border-nx rounded-lg overflow-hidden max-h-60 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-nx-subtle text-nx-muted border-b border-nx">
                    <tr>
                      <th className="px-3 py-2">Hostname</th>
                      <th className="px-3 py-2">IP Address</th>
                      <th className="px-3 py-2">Group</th>
                      <th className="px-3 py-2">OS / Conn</th>
                      <th className="px-3 py-2">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-nx-divider text-nx-secondary">
                    {preview.hosts.map((h) => (
                      <tr key={h.hostname} className="hover:bg-nx-chip">
                        <td className="px-3 py-2 font-medium text-nx-text">{h.hostname}</td>
                        <td className="px-3 py-2 font-mono">{h.ip_address}</td>
                        <td className="px-3 py-2">{h.group_name}</td>
                        <td className="px-3 py-2">
                          {h.operating_system} ({h.connection_type})
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                              h.action === "create"
                                ? "bg-emerald-500/15 text-emerald-300"
                                : h.action === "update"
                                ? "bg-amber-500/15 text-amber-300"
                                : "bg-slate-700/50 text-nx-muted"
                            }`}
                          >
                            {h.action}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-nx bg-nx-subtle">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg text-sm text-nx-muted hover:text-nx-text hover:bg-nx-chip"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handlePreview}
            disabled={loading || (mode === "path" ? !filePath.trim() : !iniContent.trim())}
            className="px-4 py-2 rounded-lg text-sm font-medium bg-nx-chip text-nx-secondary hover:bg-nx-hover disabled:opacity-50"
          >
            {loading ? "Parsing..." : "Preview Import"}
          </button>
          {preview && (
            <button
              type="button"
              onClick={handleCommit}
              disabled={committing || preview.hosts.length === 0}
              className="px-4 py-2 rounded-lg text-sm font-medium bg-teal-600 hover:bg-teal-500 text-white flex items-center gap-1.5 disabled:opacity-50"
            >
              <CheckCircle2 className="w-4 h-4" />
              {committing ? "Importing..." : "Confirm Import"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
