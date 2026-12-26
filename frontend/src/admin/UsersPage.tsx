import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Plus, RefreshCw, Shield, Users, XCircle } from "lucide-react";
import { getToken } from "../services/api";

export function UsersPage() {
  const [users, setUsers] = useState<any[]>([]);
  const [roles, setRoles] = useState<any[]>([]);
  const [approvals, setApprovals] = useState<any[]>([]);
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
      const [u, r, a] = await Promise.all([
        apiFetch("/api/users"),
        apiFetch("/api/roles"),
        apiFetch("/api/approvals"),
      ]);
      setUsers(u);
      setRoles(r);
      setApprovals(a);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load users and roles");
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
            <Users size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Users, RBAC &amp; Approvals</h1>
            <p className="text-xs text-nx-muted">
              Manage user accounts, custom roles, and separation-of-duties approvals.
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

      <div className="p-4 rounded-xl bg-nx-surface border border-nx overflow-x-auto">
        <h3 className="text-xs font-semibold text-nx-text mb-3">User Accounts ({users.length})</h3>
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-nx text-nx-muted">
              <th className="pb-2">Username</th>
              <th className="pb-2">Email</th>
              <th className="pb-2">Role</th>
              <th className="pb-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-nx-divider">
            {users.length === 0 ? (
              <tr>
                <td colSpan={4} className="py-6 text-center text-nx-muted">
                  {loading ? "Loading users..." : "No users found."}
                </td>
              </tr>
            ) : users.map((u) => (
              <tr key={u.id}>
                <td className="py-2 font-medium text-nx-text">{u.username}</td>
                <td className="py-2 text-nx-muted">{u.email}</td>
                <td className="py-2 text-cyan-700 dark:text-cyan-400 capitalize">{u.role}</td>
                <td className="py-2">
                  <span className={`px-2 py-0.5 rounded text-[10px] ${u.is_active ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400" : "bg-rose-500/20 text-rose-700 dark:text-rose-400"}`}>
                    {u.is_active ? "Active" : "Disabled"}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-2">
          <div className="flex justify-between items-center">
            <h3 className="text-xs font-semibold text-nx-text flex items-center gap-1.5">
              <Shield size={14} className="text-blue-700 dark:text-blue-400" /> Custom Roles ({roles.length})
            </h3>
            <button
              onClick={async () => {
                const name = window.prompt("Custom Role Name:");
                if (name) {
                  try {
                    setError(null);
                    await apiFetch("/api/roles", {
                      method: "POST",
                      body: JSON.stringify({ name, permissions: ["inventory:read", "reports:read"] }),
                    });
                    await loadAll();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Failed to create role");
                  }
                }
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-blue-600 text-white text-[11px]"
            >
              <Plus size={12} /> Add Role
            </button>
          </div>
          {roles.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading roles..." : "No custom roles defined yet."}
            </div>
          ) : roles.map((r) => (
            <div key={r.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx text-xs">
              <div className="font-semibold text-nx-text">{r.name}</div>
              <div className="text-[11px] text-nx-muted">{r.permissions.join(", ")}</div>
            </div>
          ))}
        </div>

        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-2">
          <h3 className="text-xs font-semibold text-nx-text">Pending &amp; Recent Approvals ({approvals.length})</h3>
          {approvals.length === 0 ? (
            <div className="py-6 text-center text-xs text-nx-muted">
              {loading ? "Loading approvals..." : "No approval requests yet."}
            </div>
          ) : approvals.map((a) => (
            <div key={a.id} className="p-2.5 rounded-lg bg-nx-subtle border border-nx flex items-center justify-between text-xs">
              <div>
                <div className="font-semibold text-nx-text">{a.target_name}</div>
                <div className="text-[11px] text-nx-muted">{a.request_type} • {a.status}</div>
              </div>
              {a.status === "pending" && (
                <div className="flex gap-1.5">
                  <button
                    onClick={async () => {
                      try {
                        setError(null);
                        await apiFetch(`/api/approvals/${a.id}/decide`, {
                          method: "POST",
                          body: JSON.stringify({ decision: "approved" }),
                        });
                        await loadAll();
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Failed to approve request");
                      }
                    }}
                    className="p-1 rounded bg-emerald-600/20 text-emerald-700 dark:text-emerald-400"
                    title="Approve"
                  >
                    <CheckCircle2 size={14} />
                  </button>
                  <button
                    onClick={async () => {
                      try {
                        setError(null);
                        await apiFetch(`/api/approvals/${a.id}/decide`, {
                          method: "POST",
                          body: JSON.stringify({ decision: "rejected" }),
                        });
                        await loadAll();
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Failed to reject request");
                      }
                    }}
                    className="p-1 rounded bg-rose-600/20 text-rose-700 dark:text-rose-400"
                    title="Reject"
                  >
                    <XCircle size={14} />
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
