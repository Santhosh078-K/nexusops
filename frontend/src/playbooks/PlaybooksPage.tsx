import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Code2,
  FileCode2,
  HelpCircle,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import {
  approvePlaybook,
  createPlaybook,
  deletePlaybook,
  executePlaybook,
  fetchInventoryGroups,
  fetchInventoryHosts,
  fetchPlaybookDetail,
  fetchPlaybooks,
  fetchPlaybookSummary,
  rejectPlaybook,
  syntaxCheckPlaybook,
  updatePlaybook,
  validatePlaybookYaml,
} from "../services/api";
import type {
  InventoryGroup,
  InventoryHost,
  PlaybookDetail,
  PlaybookExecutionResult,
  PlaybookItem,
  PlaybookSummary,
  PlaybookValidationResult,
  User,
} from "../types";

interface PlaybooksPageProps {
  user: User;
}

export function PlaybooksPage({ user }: PlaybooksPageProps) {
  const [summary, setSummary] = useState<PlaybookSummary | null>(null);
  const [playbooks, setPlaybooks] = useState<PlaybookItem[]>([]);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selected, setSelected] = useState<PlaybookDetail | null>(null);
  const [mode, setMode] = useState<"list" | "detail" | "edit" | "create" | "execute">("list");

  // Editor state
  const [editName, setEditName] = useState("");
  const [editRelPath, setEditRelPath] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editCategory, setEditCategory] = useState("linux");
  const [editOs, setEditOs] = useState("linux");
  const [editContent, setEditContent] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  // Validation state
  const [validating, setValidating] = useState(false);
  const [valResult, setValResult] = useState<PlaybookValidationResult | null>(null);

  // Execution Wizard state
  const [execStep, setExecStep] = useState<1 | 2 | 3 | 4 | 5>(1);
  const [hosts, setHosts] = useState<InventoryHost[]>([]);
  const [groups, setGroups] = useState<InventoryGroup[]>([]);
  const [selectedHostIds, setSelectedHostIds] = useState<number[]>([]);
  const [selectedGroupIds, setSelectedGroupIds] = useState<number[]>([]);
  const [checkMode, setCheckMode] = useState(true);
  const [forks, setForks] = useState(5);
  const [extraVarsText, setExtraVarsText] = useState("{}");
  const [confirmExec, setConfirmExec] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [execResult, setExecResult] = useState<PlaybookExecutionResult | null>(null);

  const isAdmin = user.role === "administrator";
  const canExecute = user.role === "administrator" || user.role === "operator";

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, listRes] = await Promise.all([
        fetchPlaybookSummary(),
        fetchPlaybooks({
          search: search || undefined,
          category: category || undefined,
          validation_status: statusFilter || undefined,
        }),
      ]);
      setSummary(sumRes);
      setPlaybooks(listRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load playbooks");
    } finally {
      setLoading(false);
    }
  }, [search, category, statusFilter]);

  useEffect(() => {
    loadList();
  }, [loadList]);

  const openDetail = async (id: number) => {
    setError(null);
    setValResult(null);
    try {
      const detail = await fetchPlaybookDetail(id);
      setSelected(detail);
      setMode("detail");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load playbook");
    }
  };

  const openEdit = (pb: PlaybookDetail) => {
    setEditName(pb.name);
    setEditRelPath(pb.relative_path);
    setEditDesc(pb.description || "");
    setEditCategory(pb.category);
    setEditOs(pb.os_compatibility);
    setEditContent(pb.content);
    setDirty(false);
    setMode("edit");
  };

  const openCreate = () => {
    setSelected(null);
    setEditName("");
    setEditRelPath("linux/custom_audit.yml");
    setEditDesc("");
    setEditCategory("linux");
    setEditOs("linux");
    setEditContent(
      "---\n- name: Custom Audit Playbook\n  hosts: all\n  gather_facts: true\n  tasks:\n    - name: Print hostname\n      ansible.builtin.debug:\n        msg: \"Host is {{ inventory_hostname }}\"\n"
    );
    setDirty(false);
    setMode("create");
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      if (mode === "create") {
        const created = await createPlaybook({
          name: editName,
          relative_path: editRelPath,
          description: editDesc,
          category: editCategory,
          os_compatibility: editOs,
          content: editContent,
          approved: false,
        });
        setSelected(created);
        setDirty(false);
        setMode("detail");
      } else if (mode === "edit" && selected) {
        const updated = await updatePlaybook(selected.id, {
          description: editDesc,
          category: editCategory,
          os_compatibility: editOs,
          content: editContent,
        });
        setSelected(updated);
        setDirty(false);
        setMode("detail");
      }
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save playbook");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (pb: PlaybookItem) => {
    if (!window.confirm(`Delete playbook "${pb.name}" (${pb.relative_path})? This cannot be undone.`)) {
      return;
    }
    try {
      await deletePlaybook(pb.id);
      setSelected(null);
      setMode("list");
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete playbook");
    }
  };

  const handleValidate = async (stage: "yaml" | "syntax") => {
    if (!selected) return;
    setValidating(true);
    setError(null);
    try {
      const res =
        stage === "yaml"
          ? await validatePlaybookYaml(selected.id)
          : await syntaxCheckPlaybook(selected.id);
      setValResult(res);
      const refreshed = await fetchPlaybookDetail(selected.id);
      setSelected(refreshed);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Validation failed");
    } finally {
      setValidating(false);
    }
  };

  const handleApproval = async (approve: boolean) => {
    if (!selected) return;
    setSaving(true);
    setError(null);
    try {
      if (approve) {
        await approvePlaybook(selected.id);
      } else {
        await rejectPlaybook(selected.id);
      }
      const refreshed = await fetchPlaybookDetail(selected.id);
      setSelected(refreshed);
      await loadList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update approval status");
    } finally {
      setSaving(false);
    }
  };

  const openExecuteWizard = async (pb: PlaybookDetail) => {
    setSelected(pb);
    setExecStep(1);
    setSelectedHostIds([]);
    setSelectedGroupIds([]);
    setCheckMode(true);
    setForks(5);
    setExtraVarsText("{}");
    setConfirmExec(false);
    setExecResult(null);
    setMode("execute");
    try {
      const [hRes, gRes] = await Promise.all([
        fetchInventoryHosts({ page: 1, page_size: 100 }),
        fetchInventoryGroups(),
      ]);
      setHosts(hRes.items);
      setGroups(gRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load inventory targets");
    }
  };

  const handleRunExecution = async () => {
    if (!selected) return;
    setExecuting(true);
    setError(null);
    try {
      const parsedVars = extraVarsText.trim() ? JSON.parse(extraVarsText) : {};
      const res = await executePlaybook(selected.id, {
        host_ids: selectedHostIds,
        group_ids: selectedGroupIds,
        check_mode: checkMode,
        forks,
        extra_vars: parsedVars,
        confirm_execution: confirmExec,
      });
      setExecResult(res);
      setExecStep(5);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Execution failed");
    } finally {
      setExecuting(false);
    }
  };

  const statusBadge = (st: string) => {
    if (st === "valid") return "bg-emerald-500/15 text-emerald-300";
    if (st === "invalid" || st === "validation_failed") return "bg-red-500/15 text-red-300";
    return "bg-slate-700/60 text-slate-300";
  };

  if (mode === "edit" || mode === "create") {
    const lineCount = editContent.split("\n").length;
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-xl font-semibold text-white">
              {mode === "create" ? "Create Playbook" : `Edit: ${selected?.name}`}
            </h2>
            <p className="text-xs text-slate-400 font-mono mt-0.5">{editRelPath}</p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                if (dirty && !window.confirm("Discard unsaved changes?")) return;
                setMode(selected ? "detail" : "list");
              }}
              className="px-3.5 py-2 rounded-lg bg-slate-800 text-slate-300 hover:text-white text-sm"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              disabled={saving}
              className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save Playbook"}
            </button>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm">
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 p-4 rounded-xl bg-[#0a1120] border border-slate-800/80">
          {mode === "create" && (
            <>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Playbook Name</label>
                <input
                  value={editName}
                  onChange={(e) => {
                    setEditName(e.target.value);
                    setDirty(true);
                  }}
                  placeholder="linux_system_audit"
                  className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Relative Path (.yml/.yaml)</label>
                <input
                  value={editRelPath}
                  onChange={(e) => {
                    setEditRelPath(e.target.value);
                    setDirty(true);
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white font-mono"
                />
              </div>
            </>
          )}
          <div>
            <label className="block text-xs text-slate-400 mb-1">Category</label>
            <input
              value={editCategory}
              onChange={(e) => {
                setEditCategory(e.target.value);
                setDirty(true);
              }}
              className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">OS Compatibility</label>
            <select
              value={editOs}
              onChange={(e) => {
                setEditOs(e.target.value);
                setDirty(true);
              }}
              className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            >
              <option value="linux">Linux</option>
              <option value="windows">Windows</option>
              <option value="all">All</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs text-slate-400 mb-1">Description</label>
            <input
              value={editDesc}
              onChange={(e) => {
                setEditDesc(e.target.value);
                setDirty(true);
              }}
              className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
            />
          </div>
        </div>

        <div className="rounded-xl bg-[#060b16] border border-slate-800 overflow-hidden flex font-mono text-xs">
          <div className="py-3 px-3 bg-[#0a1120] text-slate-500 select-none text-right border-r border-slate-800">
            {Array.from({ length: lineCount }, (_, i) => (
              <div key={i} className="leading-5">
                {i + 1}
              </div>
            ))}
          </div>
          <textarea
            rows={Math.max(18, lineCount + 2)}
            value={editContent}
            onChange={(e) => {
              setEditContent(e.target.value);
              setDirty(true);
            }}
            spellCheck={false}
            className="flex-1 p-3 bg-transparent text-teal-100 leading-5 focus:outline-none resize-y"
          />
        </div>
      </div>
    );
  }

  if (mode === "execute" && selected) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl font-semibold text-white">Execute Playbook: {selected.name}</h2>
            <p className="text-xs text-slate-400">Step {execStep} of 5</p>
          </div>
          <button
            onClick={() => setMode("detail")}
            className="px-3.5 py-2 rounded-lg bg-slate-800 text-slate-300 text-sm"
          >
            Back to Playbook
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm">
            {error}
          </div>
        )}

        <div className="p-6 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-5">
          {execStep === 1 && (
            <div className="space-y-3">
              <h3 className="text-sm font-semibold text-white">Step 1: Confirm Playbook</h3>
              <p className="text-sm text-slate-300">
                Playbook: <strong>{selected.name}</strong> ({selected.relative_path})
              </p>
              <button
                onClick={() => setExecStep(2)}
                className="px-4 py-2 rounded-lg bg-teal-600 text-white text-sm font-medium"
              >
                Next: Select Targets
              </button>
            </div>
          )}

          {execStep === 2 && (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold text-white">
                Step 2: Select Inventory Hosts & Groups ({selectedHostIds.length} hosts, {selectedGroupIds.length} groups)
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 max-h-64 overflow-y-auto">
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-slate-400">Hosts</p>
                  {hosts.map((h) => (
                    <label key={h.id} className="flex items-center gap-2 text-xs text-slate-200">
                      <input
                        type="checkbox"
                        checked={selectedHostIds.includes(h.id)}
                        onChange={(e) =>
                          setSelectedHostIds((prev) =>
                            e.target.checked ? [...prev, h.id] : prev.filter((id) => id !== h.id)
                          )
                        }
                      />
                      {h.hostname} ({h.ip_address})
                    </label>
                  ))}
                </div>
                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-slate-400">Groups</p>
                  {groups.map((g) => (
                    <label key={g.id} className="flex items-center gap-2 text-xs text-slate-200">
                      <input
                        type="checkbox"
                        checked={selectedGroupIds.includes(g.id)}
                        onChange={(e) =>
                          setSelectedGroupIds((prev) =>
                            e.target.checked ? [...prev, g.id] : prev.filter((id) => id !== g.id)
                          )
                        }
                      />
                      {g.name} ({g.host_count} hosts)
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setExecStep(1)}
                  className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300 text-sm"
                >
                  Back
                </button>
                <button
                  onClick={() => setExecStep(3)}
                  disabled={selectedHostIds.length === 0 && selectedGroupIds.length === 0}
                  className="px-4 py-2 rounded-lg bg-teal-600 text-white text-sm font-medium disabled:opacity-50"
                >
                  Next: Configure Options
                </button>
              </div>
            </div>
          )}

          {execStep === 3 && (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold text-white">Step 3: Variables & Check Mode</h3>
              <label className="flex items-center gap-2 text-sm text-slate-200">
                <input
                  type="checkbox"
                  checked={checkMode}
                  onChange={(e) => setCheckMode(e.target.checked)}
                />
                Enable Ansible Check Mode (--check / dry run)
              </label>
              <p className="text-xs text-amber-300">
                Note: Ansible check mode is a dry-run hint; not every task/module guarantees non-mutation.
              </p>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Forks (1–50)</label>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={forks}
                  onChange={(e) => setForks(Number(e.target.value))}
                  className="w-32 px-3 py-1.5 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Extra Variables (JSON)</label>
                <textarea
                  rows={4}
                  value={extraVarsText}
                  onChange={(e) => setExtraVarsText(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-xs font-mono text-white"
                />
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setExecStep(2)}
                  className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300 text-sm"
                >
                  Back
                </button>
                <button
                  onClick={() => setExecStep(4)}
                  className="px-4 py-2 rounded-lg bg-teal-600 text-white text-sm font-medium"
                >
                  Next: Review
                </button>
              </div>
            </div>
          )}

          {execStep === 4 && (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold text-white">Step 4: Review & Confirm</h3>
              <div className="text-xs text-slate-300 space-y-1">
                <div>Playbook: {selected.name}</div>
                <div>
                  Hosts:{" "}
                  {selectedHostIds.length > 0
                    ? hosts
                        .filter((h) => selectedHostIds.includes(h.id))
                        .map((h) => h.hostname)
                        .join(", ")
                    : "None"}
                </div>
                <div>
                  Groups:{" "}
                  {selectedGroupIds.length > 0
                    ? groups
                        .filter((g) => selectedGroupIds.includes(g.id))
                        .map((g) => g.name)
                        .join(", ")
                    : "None"}
                </div>
                <div>Check Mode: {checkMode ? "Enabled" : "Disabled"} | Forks: {forks}</div>
              </div>
              <label className="flex items-center gap-2 text-sm text-slate-200">
                <input
                  type="checkbox"
                  checked={confirmExec}
                  onChange={(e) => setConfirmExec(e.target.checked)}
                />
                I confirm executing this playbook against the selected targets.
              </label>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setExecStep(3)}
                  className="px-4 py-2 rounded-lg bg-slate-800 text-slate-300 text-sm"
                >
                  Back
                </button>
                <button
                  onClick={handleRunExecution}
                  disabled={!confirmExec || executing}
                  className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium disabled:opacity-50"
                >
                  {executing ? "Executing..." : "Execute Playbook"}
                </button>
              </div>
            </div>
          )}

          {execStep === 5 && execResult && (
            <div className="space-y-4">
              <h3 className="text-sm font-semibold text-white">
                Step 5: Execution Result (Job #{execResult.job_id} — {execResult.status.toUpperCase()})
              </h3>
              <div className="text-xs text-slate-400">
                Targets: {execResult.target_hosts.join(", ")} | Check Mode: {execResult.check_mode ? "Yes" : "No"}
              </div>
              <pre className="p-4 rounded-lg bg-[#060b16] border border-slate-800 text-xs text-emerald-200 overflow-x-auto max-h-80">
                {execResult.stdout || "(no stdout)"}
              </pre>
              {execResult.stderr && (
                <pre className="p-4 rounded-lg bg-[#060b16] border border-red-500/30 text-xs text-red-300 overflow-x-auto max-h-60">
                  {execResult.stderr}
                </pre>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (mode === "detail" && selected) {
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-xl font-semibold text-white">{selected.name}</h2>
            <p className="text-xs text-slate-400 font-mono mt-0.5">{selected.relative_path}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setMode("list")}
              className="px-3 py-2 rounded-lg bg-slate-800 text-slate-300 text-sm"
            >
              Back
            </button>
            {canExecute && (
              <>
                <button
                  onClick={() => handleValidate("yaml")}
                  disabled={validating}
                  className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-sm"
                >
                  Validate YAML
                </button>
                <button
                  onClick={() => handleValidate("syntax")}
                  disabled={validating}
                  className="px-3 py-2 rounded-lg bg-sky-600/20 border border-sky-500/40 text-sky-300 text-sm"
                >
                  {validating ? "Checking..." : "Ansible Syntax-Check"}
                </button>
                <button
                  onClick={() => openExecuteWizard(selected)}
                  className="px-3.5 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium flex items-center gap-1.5"
                >
                  <Play className="w-4 h-4" />
                  Execute
                </button>
              </>
            )}
            {isAdmin && (
              <>
                <button
                  onClick={() => handleApproval(!selected.approved)}
                  disabled={saving}
                  className={`px-3 py-2 rounded-lg text-sm flex items-center gap-1.5 border ${
                    selected.approved
                      ? "bg-amber-500/15 hover:bg-amber-500/25 border-amber-500/30 text-amber-300"
                      : "bg-emerald-500/15 hover:bg-emerald-500/25 border-emerald-500/30 text-emerald-300"
                  }`}
                >
                  <ShieldCheck className="w-4 h-4" />
                  {selected.approved ? "Revoke Approval" : "Approve"}
                </button>
                <button
                  onClick={() => openEdit(selected)}
                  className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-white text-sm flex items-center gap-1.5"
                >
                  <Code2 className="w-4 h-4" />
                  Edit
                </button>
                <button
                  onClick={() => handleDelete(selected)}
                  className="px-3 py-2 rounded-lg bg-red-500/15 hover:bg-red-500/25 text-red-300 text-sm flex items-center gap-1.5"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete
                </button>
              </>
            )}
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm">
            {error}
          </div>
        )}

        {valResult && (
          <div
            className={`p-3.5 rounded-xl border text-sm ${
              valResult.valid
                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
                : "bg-red-500/10 border-red-500/30 text-red-300"
            }`}
          >
            <div className="font-medium">{valResult.message}</div>
            {valResult.stderr && <pre className="mt-2 text-xs whitespace-pre-wrap">{valResult.stderr}</pre>}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-2 text-xs">
            <div className="text-sm font-semibold text-white mb-2">Metadata</div>
            <div className="flex justify-between">
              <span className="text-slate-400">Category</span>
              <span className="text-slate-200">{selected.category}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">OS</span>
              <span className="text-slate-200">{selected.os_compatibility}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Approval</span>
              <span
                className={`px-2 py-0.5 rounded-full ${
                  selected.approved
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-amber-500/15 text-amber-300"
                }`}
              >
                {selected.approved ? "Approved" : "Pending"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Validation</span>
              <span className={`px-2 py-0.5 rounded-full ${statusBadge(selected.validation_status)}`}>
                {selected.validation_status}
              </span>
            </div>
            {!valResult && selected.validation_message && (
              <div className="pt-2 border-t border-slate-800 text-[11px] text-slate-400 whitespace-pre-wrap">
                {selected.validation_message}
              </div>
            )}
          </div>

          <div className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 space-y-2 text-xs lg:col-span-2">
            <div className="text-sm font-semibold text-white mb-2">Tasks Summary</div>
            {selected.tasks_summary.length === 0 ? (
              <p className="text-slate-400">No named tasks found.</p>
            ) : (
              <ul className="space-y-1 text-slate-300 list-disc list-inside">
                {selected.tasks_summary.map((t, i) => (
                  <li key={i}>{t}</li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <pre className="p-4 rounded-xl bg-[#060b16] border border-slate-800 text-xs text-teal-100 font-mono overflow-x-auto max-h-96">
          {selected.content}
        </pre>
      </div>
    );
  }

  const cards = [
    { label: "Total Playbooks", value: summary?.total_playbooks ?? 0, icon: FileCode2, color: "text-teal-400" },
    { label: "Valid", value: summary?.valid_playbooks ?? 0, icon: CheckCircle2, color: "text-emerald-400" },
    { label: "Invalid", value: summary?.invalid_playbooks ?? 0, icon: XCircle, color: "text-red-400" },
    { label: "Not Validated", value: summary?.not_validated ?? 0, icon: HelpCircle, color: "text-slate-400" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-white">Playbook Library</h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Discover, validate, edit, and execute approved Ansible playbooks.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadList}
            className="px-3 py-2 rounded-lg bg-[#0a1120] border border-slate-800 text-slate-300 text-sm flex items-center gap-2"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          {isAdmin && (
            <button
              onClick={openCreate}
              className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-sm font-medium flex items-center gap-2"
            >
              <Plus className="w-4 h-4" />
              Create Playbook
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <div
              key={c.label}
              className="p-4 rounded-xl bg-[#0a1120] border border-slate-800/80 flex items-center justify-between"
            >
              <div>
                <p className="text-xs text-slate-400">{c.label}</p>
                <p className="text-2xl font-semibold text-white mt-1">{c.value}</p>
              </div>
              <Icon className={`w-6 h-6 ${c.color}`} />
            </div>
          );
        })}
      </div>

      <div className="p-4 rounded-xl bg-[#0a1120] border border-slate-800/80 flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search playbooks..."
            className="w-full pl-9 pr-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
          />
        </div>
        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All Categories</option>
          <option value="linux">Linux</option>
          <option value="windows">Windows</option>
          <option value="audits">Audits</option>
          <option value="general">General</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[#060b16] border border-slate-800 text-sm text-slate-200"
        >
          <option value="">All Statuses</option>
          <option value="valid">Valid</option>
          <option value="invalid">Invalid</option>
          <option value="validation_failed">Validation Failed</option>
          <option value="not_validated">Not Validated</option>
        </select>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-300 text-sm flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {playbooks.length === 0 && !loading ? (
        <div className="p-8 rounded-xl bg-[#0a1120] border border-slate-800/80 text-center text-slate-400 text-sm">
          No playbooks found under the configured playbook directory.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {playbooks.map((pb) => (
            <div
              key={pb.id}
              onClick={() => openDetail(pb.id)}
              className="p-5 rounded-xl bg-[#0a1120] border border-slate-800/80 hover:border-teal-500/40 cursor-pointer transition space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-white">{pb.name}</h3>
                  <p className="text-xs text-slate-400 font-mono">{pb.relative_path}</p>
                </div>
                <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${statusBadge(pb.validation_status)}`}>
                  {pb.validation_status}
                </span>
              </div>
              <p className="text-xs text-slate-400 line-clamp-2">{pb.description || "No description"}</p>
              <div className="flex items-center justify-between text-[11px] text-slate-500 pt-1 border-t border-slate-800/60">
                <span className="uppercase">{pb.category} • {pb.os_compatibility}</span>
                <span className="inline-flex items-center gap-1 text-teal-400">
                  <ShieldCheck className="w-3.5 h-3.5" />
                  {pb.approved ? "Approved" : "Pending"}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
