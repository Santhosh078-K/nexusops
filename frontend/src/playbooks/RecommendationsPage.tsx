import { useEffect, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { getToken } from "../services/api";

interface Recommendation {
  title: string;
  template_id: string;
  reason: string;
  os: string;
}

export function RecommendationsPage() {
  const [osType, setOsType] = useState("linux");
  const [items, setItems] = useState<Recommendation[]>([]);

  useEffect(() => {
    fetch(`/api/playbooks/recommendations?os_type=${osType}`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    })
      .then((r) => r.json())
      .then((data) => setItems(data.recommendations || []))
      .catch(() => {});
  }, [osType]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-white flex items-center gap-2">
            <ShieldAlert className="w-5 h-5 text-teal-400" />
            Playbook Recommendations
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Recommended audit and maintenance playbooks based on target operating system.
          </p>
        </div>
        <select
          value={osType}
          onChange={(e) => setOsType(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[#0a1120] border border-slate-800 text-sm text-white"
        >
          <option value="linux">Linux / Ubuntu</option>
          <option value="windows">Windows Server</option>
        </select>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {items.map((rec, i) => (
          <div
            key={i}
            className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-2"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">{rec.title}</h3>
              <span className="px-2 py-0.5 rounded-full bg-teal-500/15 text-teal-300 text-[11px] uppercase">
                {rec.os}
              </span>
            </div>
            <p className="text-xs text-slate-400">{rec.reason}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
