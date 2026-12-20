import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Sparkles, Wand2 } from "lucide-react";
import { createPlaybook, getToken } from "../services/api";

interface TemplateItem {
  id: string;
  name: string;
  category: string;
  os_compatibility: string;
  description: string;
  content: string;
}

export function PlaybookStudioPage() {
  const [tab, setTab] = useState<"nl" | "templates">("nl");
  const [prompt, setPrompt] = useState("");
  const [osType, setOsType] = useState("linux");
  const [draftName, setDraftName] = useState("");
  const [draftPath, setDraftPath] = useState("audits/generated_playbook.yml");
  const [draftCategory, setDraftCategory] = useState("audits");
  const [draftContent, setDraftContent] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/playbooks/templates", {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
      .then(async (r) => {
        if (!r.ok) {
          const err = await r.json().catch(() => ({ detail: r.statusText }));
          throw new Error(err.detail || "Failed to load templates");
        }
        return r.json();
      })
      .then((data) => {
        if (Array.isArray(data)) setTemplates(data);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to load templates");
      });
  }, []);

  const handleGenerate = async () => {
    setError(null);
    setMessage(null);
    try {
      const res = await fetch("/api/playbooks/generate", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify({ prompt, os_type: osType }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "Failed to generate draft");
      }
      const data = await res.json();
      setDraftName(data.name);
      setDraftCategory(data.category || (osType === "windows" ? "windows" : "audits"));
      setDraftPath(`${data.category}/${data.name}.yml`);
      setDraftContent(data.content);
      setWarnings(data.dangerous_warnings || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate draft");
    }
  };

  const handleSaveDraft = async () => {
    setError(null);
    setMessage(null);
    try {
      await createPlaybook({
        name: draftName || "generated_playbook",
        relative_path: draftPath,
        description: "Created via Playbook Studio",
        category: draftCategory || (osType === "windows" ? "windows" : "audits"),
        os_compatibility: osType,
        content: draftContent,
        approved: false,
      });
      setMessage("Saved draft to Playbook Library (pending validation & approval).");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save playbook");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-white flex items-center gap-2">
          <Sparkles className="w-5 h-5 text-teal-400" />
          Playbook Studio
        </h2>
        <p className="text-xs text-slate-400 mt-0.5">
          Generate Ansible playbook drafts from natural language or reusable templates.
        </p>
      </div>

      <div className="flex gap-2">
        <button
          onClick={() => setTab("nl")}
          className={`px-3.5 py-2 rounded-lg text-sm font-medium ${
            tab === "nl"
              ? "bg-teal-500/20 text-teal-300 border border-teal-500/40"
              : "bg-[#0a1120] text-slate-400 border border-slate-800"
          }`}
        >
          Template-Assisted Builder
        </button>
        <button
          onClick={() => setTab("templates")}
          className={`px-3.5 py-2 rounded-lg text-sm font-medium ${
            tab === "templates"
              ? "bg-teal-500/20 text-teal-300 border border-teal-500/40"
              : "bg-[#0a1120] text-slate-400 border border-slate-800"
          }`}
        >
          Template Gallery
        </button>
      </div>

      {tab === "nl" ? (
        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-4">
          <div className="flex flex-wrap gap-3">
            <input
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g., Check disk usage on all Linux servers"
              className="flex-1 min-w-[240px] px-3.5 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            />
            <select
              value={osType}
              onChange={(e) => setOsType(e.target.value)}
              className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            >
              <option value="linux">Linux</option>
              <option value="windows">Windows</option>
            </select>
            <button
              onClick={handleGenerate}
              disabled={!prompt.trim()}
              className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium flex items-center gap-1.5 disabled:opacity-50"
            >
              <Wand2 className="w-4 h-4" />
              Generate YAML
            </button>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {templates.map((t) => (
            <div
              key={t.id}
              onClick={() => {
                setDraftName(t.id);
                setDraftCategory(t.category || (t.os_compatibility === "windows" ? "windows" : "audits"));
                setDraftPath(`${t.category}/${t.id}.yml`);
                setDraftContent(t.content);
                setOsType(t.os_compatibility);
              }}
              className="p-4 rounded-xl bg-[#0a1120] border border-slate-800/80 hover:border-teal-500/40 cursor-pointer space-y-1.5"
            >
              <div className="text-sm font-semibold text-white">{t.name}</div>
              <div className="text-xs text-slate-400">{t.description}</div>
              <div className="text-[11px] text-teal-400 uppercase pt-1">{t.os_compatibility}</div>
            </div>
          ))}
        </div>
      )}

      {warnings.length > 0 && (
        <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs space-y-1">
          <div className="font-semibold flex items-center gap-1.5">
            <AlertTriangle className="w-4 h-4" />
            Potentially Dangerous Tasks Detected
          </div>
          {warnings.map((w, i) => (
            <div key={i}>• {w}</div>
          ))}
        </div>
      )}

      {error && (
        <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm">
          {error}
        </div>
      )}
      {message && (
        <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" />
          {message}
        </div>
      )}

      {draftContent && (
        <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              placeholder="Playbook name"
              className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            />
            <input
              value={draftPath}
              onChange={(e) => setDraftPath(e.target.value)}
              placeholder="Relative path"
              className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white font-mono"
            />
          </div>
          <textarea
            rows={12}
            value={draftContent}
            onChange={(e) => setDraftContent(e.target.value)}
            className="w-full p-3 rounded-lg bg-[#060b16] border border-slate-800 text-xs font-mono text-teal-100"
          />
          <button
            onClick={handleSaveDraft}
            className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium"
          >
            Save Draft to Library
          </button>
        </div>
      )}
    </div>
  );
}
