import { useCallback, useEffect, useState } from "react";
import { Database, Key, Moon, Plus, RefreshCw, Settings, Sun } from "lucide-react";
import { getToken } from "../services/api";
import { useTheme } from "../theme/ThemeProvider";

export function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const [secrets, setSecrets] = useState<any[]>([]);
  const [backups, setBackups] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Request failed");
    }
    if (res.status === 204 || res.status === 205) return null;
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, b] = await Promise.all([apiFetch("/api/secrets"), apiFetch("/api/backups")]);
      setSecrets(s);
      setBackups(b);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <Settings size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">System Settings, Secrets &amp; Backups</h1>
            <p className="text-xs text-nx-muted">
              Fernet-encrypted secrets vault and SHA-256 verified SQLite backups.
            </p>
          </div>
        </div>
        <button
          onClick={loadAll}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip text-nx-secondary text-xs border border-nx"
        >
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">
          {error}
        </div>
      )}

      <div className="p-4 rounded-xl bg-nx-surface border border-nx flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h3 className="text-xs font-semibold text-nx-text">Appearance &amp; Theme</h3>
          <p className="text-[11px] text-nx-muted mt-0.5">
            Switch between Dark Aurora Glass and Light mode. Saved automatically in this browser.
          </p>
        </div>
        <div className="inline-flex items-center gap-1.5 p-1 rounded-xl bg-nx-subtle border border-nx shrink-0">
          <button
            type="button"
            onClick={() => setTheme("dark")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer ${
              theme === "dark"
                ? "glass-pill-active text-white"
                : "text-nx-muted hover:text-nx-text"
            }`}
          >
            <Moon size={13} /> Dark
          </button>
          <button
            type="button"
            onClick={() => setTheme("light")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all cursor-pointer ${
              theme === "light"
                ? "glass-pill-active text-white"
                : "text-nx-muted hover:text-nx-text"
            }`}
          >
            <Sun size={13} /> Light
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex justify-between items-center">
            <h3 className="text-xs font-semibold text-nx-text flex items-center gap-1.5">
              <Key size={14} className="text-amber-700 dark:text-amber-400" /> Encrypted Secrets Vault ({secrets.length})
            </h3>
            <button
              onClick={async () => {
                const name = window.prompt("Secret Name:");
                const value = window.prompt("Secret Value (stored encrypted):");
                if (name && value) {
                  try {
                    setError(null);
                    await apiFetch("/api/secrets", {
                      method: "POST",
                      body: JSON.stringify({ name, secret_type: "api_token", value }),
                    });
                    await loadAll();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Failed to add secret");
                  }
                }
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-blue-600 text-white text-[11px]"
            >
              <Plus size={12} /> Add Secret
            </button>
          </div>
          {secrets.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading secrets..." : "No encrypted secrets stored yet."}
            </div>
          ) : secrets.map((s) => (
            <div key={s.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx text-xs flex justify-between">
              <span className="font-semibold text-nx-text">{s.name}</span>
              <span className="text-nx-muted">{s.secret_type} • [ENCRYPTED]</span>
            </div>
          ))}
        </div>

        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
          <div className="flex justify-between items-center">
            <h3 className="text-xs font-semibold text-nx-text flex items-center gap-1.5">
              <Database size={14} className="text-emerald-700 dark:text-emerald-400" /> Database Backups ({backups.length})
            </h3>
            <button
              onClick={async () => {
                try {
                  setError(null);
                  await apiFetch("/api/backups", { method: "POST" });
                  await loadAll();
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Failed to create backup");
                }
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 text-white text-[11px]"
            >
              <Plus size={12} /> Create Backup
            </button>
          </div>
          {backups.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading backups..." : "No database backups created yet."}
            </div>
          ) : backups.map((b) => (
            <div key={b.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx text-xs flex justify-between">
              <span className="font-semibold text-nx-text">{b.filename}</span>
              <span className="text-emerald-700 dark:text-emerald-400">{b.status}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
