import { useState } from "react";
import { ArrowRight } from "lucide-react";
import { FEATURES } from "../siteData";

interface FeaturesPageProps {
  onNavigate: (path: string) => void;
}

const CATEGORIES = [
  { id: "all", label: "All Capabilities" },
  { id: "automation", label: "Automation" },
  { id: "remote", label: "Remote Access" },
  { id: "operations", label: "Operations" },
  { id: "security", label: "Security & Audit" },
] as const;

export function FeaturesPage({ onNavigate }: FeaturesPageProps) {
  const [cat, setCat] = useState<(typeof CATEGORIES)[number]["id"]>("all");
  const visible = cat === "all" ? FEATURES : FEATURES.filter((f) => f.category === cat);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-14 space-y-10">
      <div className="text-center space-y-3 max-w-2xl mx-auto">
        <h1 className="text-3xl sm:text-4xl font-extrabold text-white">Platform Features</h1>
        <p className="text-sm sm:text-base text-slate-400">
          Every module below exists in the NexusOps repository. Optional integrations that require
          an external service or gateway are explicitly badged.
        </p>
      </div>

      <div className="flex flex-wrap justify-center gap-2">
        {CATEGORIES.map((c) => (
          <button
            key={c.id}
            type="button"
            onClick={() => setCat(c.id)}
            className={`px-4 py-2 rounded-full text-xs font-medium border transition-colors ${
              cat === c.id
                ? "bg-blue-600/20 border-blue-400/50 text-sky-300"
                : "bg-[#0a1328] border-slate-800 text-slate-400 hover:text-white"
            }`}
          >
            {c.label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
        {visible.map((feat) => {
          const Icon = feat.icon;
          return (
            <div
              key={feat.id}
              className="p-6 rounded-2xl bg-[#0a1328] border border-slate-800 hover:border-blue-400/40 transition-colors flex flex-col gap-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className={`p-2.5 rounded-xl border ${feat.accent}`}>
                  <Icon size={20} />
                </div>
                <span className="text-[10px] font-medium px-2.5 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-slate-300">
                  {feat.status}
                </span>
              </div>
              <h2 className="text-base font-semibold text-white">{feat.title}</h2>
              <p className="text-xs text-slate-400 leading-relaxed flex-1">{feat.description}</p>
            </div>
          );
        })}
      </div>

      <div className="text-center pt-4">
        <button
          type="button"
          onClick={() => onNavigate("/architecture")}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold"
        >
          View Architecture <ArrowRight size={15} />
        </button>
      </div>
    </div>
  );
}
