import { BookOpen, Server, Terminal } from "lucide-react";
import { GitHubIcon } from "../components/GitHubIcon";
import { GITHUB_REPO_URL } from "../siteData";

export function DocumentationPage() {
  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-10">
      <div className="space-y-3">
        <h1 className="text-3xl sm:text-4xl font-extrabold text-nx-text">Documentation</h1>
        <p className="text-sm sm:text-base text-nx-muted">
          Quick-start commands and deployment references for running NexusOps on your Ubuntu
          Ansible control node.
        </p>
      </div>

      <section className="p-6 rounded-2xl bg-nx-surface border border-nx space-y-4">
        <h2 className="text-lg font-bold text-nx-text flex items-center gap-2">
          <Terminal size={18} className="text-sky-700 dark:text-sky-400" /> 1. Local Backend Setup
        </h2>
        <pre className="p-4 rounded-xl bg-nx-code border border-nx text-xs font-mono text-nx-code-text overflow-x-auto leading-relaxed">
{`cd nexusops/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Configure backend/.env (set a strong SECRET_KEY >= 32 chars)
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8001`}
        </pre>
      </section>

      <section className="p-6 rounded-2xl bg-nx-surface border border-nx space-y-4">
        <h2 className="text-lg font-bold text-nx-text flex items-center gap-2">
          <Server size={18} className="text-cyan-700 dark:text-cyan-400" /> 2. Frontend Setup
        </h2>
        <pre className="p-4 rounded-xl bg-nx-code border border-nx text-xs font-mono text-nx-code-text overflow-x-auto leading-relaxed">
{`cd nexusops/frontend
npm install
npm run dev      # Development server on http://127.0.0.1:5173
npm run build    # TypeScript check + production build in dist/`}
        </pre>
      </section>

      <section className="p-6 rounded-2xl bg-nx-surface border border-nx space-y-3">
        <h2 className="text-lg font-bold text-nx-text flex items-center gap-2">
          <BookOpen size={18} className="text-purple-700 dark:text-purple-300" /> 3. Optional Guacamole Gateway (RDP &amp; VNC)
        </h2>
        <p className="text-xs sm:text-sm text-nx-muted leading-relaxed">
          Browser-based Windows RDP and VNC desktop sessions use Apache Guacamole and{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">guacd</code>. Configure{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">GUACAMOLE_URL</code>,{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">GUACAMOLE_PUBLIC_URL</code>, and{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">GUACAMOLE_JSON_SECRET_KEY</code> in{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">backend/.env</code>, and follow{" "}
          <code className="font-mono text-sky-700 dark:text-sky-300">docs/OFFLINE_RDP_GUACAMOLE.md</code> in the
          repository for offline LAN setup.
        </p>
        <a
          href={`${GITHUB_REPO_URL}/blob/main/docs/OFFLINE_RDP_GUACAMOLE.md`}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-2 text-xs font-semibold text-sky-700 dark:text-sky-400 hover:text-sky-300"
        >
          <GitHubIcon size={14} /> Open Offline Guacamole Guide on GitHub
        </a>
      </section>
    </div>
  );
}
