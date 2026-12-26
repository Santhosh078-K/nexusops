import React, { useState } from "react";
import { ArrowLeft, Lock, ShieldCheck, User as UserIcon } from "lucide-react";
import { login } from "../services/api";

interface LoginPageProps {
  onLoginSuccess: () => void;
  onBackHome?: () => void;
}

export function LoginPage({ onLoginSuccess, onBackHome }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(username, password);
      onLoginSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="nexus-app-canvas min-h-screen flex items-center justify-center p-4 relative overflow-hidden">
      <div className="pointer-events-none fixed inset-0 nexus-grid-bg opacity-30" aria-hidden="true" />
      <div className="relative z-10 w-full max-w-md space-y-4 nexus-page-enter">
        {onBackHome && (
          <button
            type="button"
            onClick={onBackHome}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-sky-300 transition-colors"
          >
            <ArrowLeft size={14} /> Back to Home
          </button>
        )}

        <div className="glass-panel-strong w-full rounded-3xl p-8">
          <div className="flex items-center gap-3.5 mb-7">
            <div className="h-11 w-11 rounded-2xl bg-gradient-to-br from-cyan-400 via-blue-500 to-violet-600 flex items-center justify-center text-white shadow-[0_0_26px_-4px_rgba(56,189,248,0.55)]">
              <ShieldCheck size={22} />
            </div>
            <div>
              <h1 className="text-xl font-bold text-white tracking-tight">
                Nexus<span className="text-sky-400">Ops</span>
              </h1>
              <p className="text-xs text-slate-400">
                Infrastructure Operations Command Centre
              </p>
            </div>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-xl bg-rose-500/15 border border-rose-400/30 text-rose-200 text-xs">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Username
              </label>
              <div className="relative">
                <UserIcon
                  size={15}
                  className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                />
                <input
                  type="text"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin"
                  className="glass-input w-full pl-10 pr-3.5 py-2.5 rounded-xl text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">
                Password
              </label>
              <div className="relative">
                <Lock
                  size={15}
                  className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                />
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="glass-input w-full pl-10 pr-3.5 py-2.5 rounded-xl text-sm"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="glass-pill-active w-full py-2.5 rounded-xl text-white font-semibold text-sm transition-all hover:brightness-110 disabled:opacity-50 cursor-pointer"
            >
              {loading ? "Signing in..." : "Sign In"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
