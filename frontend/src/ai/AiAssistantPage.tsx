import { useEffect, useState } from "react";
import { Bot, Play, RefreshCw, Sparkles, Wrench } from "lucide-react";
import { getToken } from "../services/api";

interface AiAssistantPageProps {
  initialPrompt?: string;
}

export function AiAssistantPage({ initialPrompt = "" }: AiAssistantPageProps) {
  const [endpoint, setEndpoint] = useState("http://localhost:11434");
  const [models, setModels] = useState<string[]>([]);
  const [selectedModel, setSelectedModel] = useState("");
  const [prompt, setPrompt] = useState(initialPrompt);
  const [generatedYaml, setGeneratedYaml] = useState("");
  const [errorText, setErrorText] = useState("");
  const [analysis, setAnalysis] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [savingConfig, setSavingConfig] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);

  useEffect(() => {
    if (initialPrompt) {
      setPrompt(initialPrompt);
    }
  }, [initialPrompt]);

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
      const e = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(e.detail || "Request failed");
    }
    if (res.status === 204 || res.status === 205) return null;
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  };

  useEffect(() => {
    apiFetch("/api/ai/ollama/config")
      .then((c) => {
        if (c?.endpoint_url) setEndpoint(c.endpoint_url);
        if (c?.selected_model) setSelectedModel(c.selected_model);
      })
      .catch((e: any) => {
        setErr(e?.message || "Failed to load Ollama configuration");
      });
  }, []);

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <div className="p-2.5 rounded-xl bg-purple-500/15 border border-purple-500/30 text-purple-400">
          <Bot size={20} />
        </div>
        <div>
          <h1 className="text-lg font-bold text-nx-text">Local AI Automation (Ollama)</h1>
          <p className="text-xs text-nx-muted">
            100% local AI playbook generation &amp; troubleshooting — no external cloud AI.
          </p>
        </div>
      </div>

      {err && <div role="alert" className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs">{err}</div>}

      <div className="p-4 rounded-xl bg-nx-surface border border-nx flex flex-wrap items-center gap-3 text-xs">
        <input
          value={endpoint}
          onChange={(e) => setEndpoint(e.target.value)}
          className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-text w-64"
          placeholder="http://localhost:11434"
        />
        <button
          disabled={savingConfig}
          onClick={async () => {
            setErr(null);
            setSavingConfig(true);
            try {
              await apiFetch("/api/ai/ollama/config", {
                method: "POST",
                body: JSON.stringify({ endpoint_url: endpoint, selected_model: selectedModel || null }),
              });
              const m = await apiFetch("/api/ai/ollama/models");
              setModels(m?.models || []);
            } catch (e: any) {
              setErr(e.message);
            } finally {
              setSavingConfig(false);
            }
          }}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 disabled:opacity-50 text-white"
        >
          <RefreshCw size={13} className={savingConfig ? "animate-spin" : ""} />{" "}
          {savingConfig ? "Connecting..." : "Save & Discover Models"}
        </button>
        {models.length > 0 && (
          <select
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            aria-label="Select Ollama model"
            className="px-3 py-1.5 rounded-lg bg-nx-subtle border border-nx text-nx-text"
          >
            {models.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3 text-xs">
          <h3 className="font-semibold text-nx-text flex items-center gap-1.5">
            <Sparkles size={14} className="text-purple-400" /> AI Playbook Generator (Review Required)
          </h3>
          <textarea
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Describe the automation (e.g. Check disk usage on all Linux servers)..."
            className="w-full p-2.5 rounded-lg bg-nx-subtle border border-nx text-nx-text"
          />
          <button
            disabled={generating || !prompt.trim()}
            onClick={async () => {
              setErr(null);
              setGenerating(true);
              try {
                const res = await apiFetch("/api/ai/playbooks/generate", {
                  method: "POST",
                  body: JSON.stringify({ prompt }),
                });
                setGeneratedYaml(res?.yaml || "");
              } catch (e: any) {
                setErr(e.message);
              } finally {
                setGenerating(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-purple-600 disabled:opacity-50 text-white font-medium"
          >
            <Play size={13} /> {generating ? "Generating..." : "Generate Validated YAML"}
          </button>
          {generatedYaml && (
            <pre className="p-3 rounded-lg bg-nx-subtle text-emerald-700 dark:text-emerald-300 overflow-x-auto max-h-60">
              {generatedYaml}
            </pre>
          )}
        </div>

        <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3 text-xs">
          <h3 className="font-semibold text-nx-text flex items-center gap-1.5">
            <Wrench size={14} className="text-amber-700 dark:text-amber-400" /> AI Troubleshooting Assistant
          </h3>
          <textarea
            rows={3}
            value={errorText}
            onChange={(e) => setErrorText(e.target.value)}
            placeholder="Paste failed Ansible job error output (secrets are automatically redacted)..."
            className="w-full p-2.5 rounded-lg bg-nx-subtle border border-nx text-nx-text"
          />
          <button
            disabled={analyzing || !errorText.trim()}
            onClick={async () => {
              setErr(null);
              setAnalyzing(true);
              try {
                const res = await apiFetch("/api/ai/troubleshoot", {
                  method: "POST",
                  body: JSON.stringify({ error_text: errorText }),
                });
                setAnalysis(res?.analysis || "");
              } catch (e: any) {
                setErr(e.message);
              } finally {
                setAnalyzing(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-amber-600 disabled:opacity-50 text-white font-medium"
          >
            {analyzing ? "Analyzing..." : "Analyze Error"}
          </button>
          {analysis && (
            <div className="p-3 rounded-lg bg-nx-subtle text-nx-secondary whitespace-pre-wrap max-h-60 overflow-y-auto">
              {analysis}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
