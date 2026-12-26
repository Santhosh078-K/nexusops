import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Clock,
  Download,
  Edit3,
  Eye,
  FileCheck2,
  Monitor,
  Package,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  ShieldCheck,
  Terminal,
  Trash2,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import {
  cacheSoftwarePackage,
  cancelSoftwareDeployment,
  checkForUpdates,
  createSoftwareDeployment,
  createSoftwarePackage,
  createSoftwareSource,
  deleteSoftwarePackage,
  fetchInstalledUpdates,
  fetchInventoryGroups,
  fetchInventoryHosts,
  fetchSoftwareDeployments,
  fetchSoftwarePackages,
  fetchSoftwareSources,
  previewSoftwareDeployment,
  retrySoftwareDeployment,
  updateSoftwarePackage,
  updateSoftwareSource,
  uploadSoftwarePackageFile,
} from "../services/api";
import type {
  DeploymentPreviewResponse,
  InstalledApplication,
  InventoryGroup,
  InventoryHost,
  SoftwareDeployment,
  SoftwarePackage,
  SoftwareSource,
  User,
} from "../types";

interface SoftwarePageProps {
  user: User;
}

type TabId = "catalogue" | "sources" | "updates" | "wizard" | "jobs";

export function SoftwarePage({ user }: SoftwarePageProps) {
  const [activeTab, setActiveTab] = useState<TabId>("catalogue");
  const [packages, setPackages] = useState<SoftwarePackage[]>([]);
  const [deployments, setDeployments] = useState<SoftwareDeployment[]>([]);
  const [sources, setSources] = useState<SoftwareSource[]>([]);
  const [updates, setUpdates] = useState<InstalledApplication[]>([]);
  const [hosts, setHosts] = useState<InventoryHost[]>([]);
  const [groups, setGroups] = useState<InventoryGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [osFilter, setOsFilter] = useState("");
  const [versionFilter, setVersionFilter] = useState("");

  // Modals
  const [showAddModal, setShowAddModal] = useState(false);
  const [editingPkg, setEditingPkg] = useState<SoftwarePackage | null>(null);
  const [detailPkg, setDetailPkg] = useState<SoftwarePackage | null>(null);
  const [selectedJob, setSelectedJob] = useState<SoftwareDeployment | null>(null);

  // Add/Edit form state
  const [formName, setFormName] = useState("");
  const [formDisplayName, setFormDisplayName] = useState("");
  const [formVersion, setFormVersion] = useState("");
  const [formOs, setFormOs] = useState<"windows" | "linux">("windows");
  const [formArch, setFormArch] = useState("x86_64");
  const [formType, setFormType] = useState<"msi" | "exe" | "deb">("msi");
  const [formDesc, setFormDesc] = useState("");
  const [formSilentArgs, setFormSilentArgs] = useState("");
  const [formArgsApproved, setFormArgsApproved] = useState(false);
  const [formActive, setFormActive] = useState(true);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [cachingPkgId, setCachingPkgId] = useState<number | null>(null);

  // Wizard state
  const [wizStep, setWizStep] = useState(1);
  const [wizPkgId, setWizPkgId] = useState<number | null>(null);
  const [wizOs, setWizOs] = useState<"windows" | "linux">("windows");
  const [wizGroupIds, setWizGroupIds] = useState<number[]>([]);
  const [wizHostIds, setWizHostIds] = useState<number[]>([]);
  const [wizPreview, setWizPreview] = useState<DeploymentPreviewResponse | null>(null);
  const [wizMode, setWizMode] = useState<"install" | "upgrade" | "reinstall">("install");
  const [wizConfirmed, setWizConfirmed] = useState(false);

  const isAdmin = user.role === "administrator";
  const canDeploy = user.role === "administrator" || user.role === "operator";

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pkgs, deps, hRes, gList, srcList, updList] = await Promise.all([
        fetchSoftwarePackages({ search, os: osFilter, version: versionFilter }),
        fetchSoftwareDeployments(),
        fetchInventoryHosts({ page_size: 100 }),
        fetchInventoryGroups(),
        fetchSoftwareSources(),
        fetchInstalledUpdates(),
      ]);
      setPackages(pkgs);
      setDeployments(deps);
      setSelectedJob((prev) =>
        prev ? deps.find((d) => d.id === prev.id) ?? prev : null
      );
      setHosts(hRes.items);
      setGroups(gList);
      setSources(srcList);
      setUpdates(updList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load software data");
    } finally {
      setLoading(false);
    }
  }, [search, osFilter, versionFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const openAddModal = () => {
    setEditingPkg(null);
    setFormName("");
    setFormDisplayName("");
    setFormVersion("");
    setFormOs("windows");
    setFormArch("x86_64");
    setFormType("msi");
    setFormDesc("");
    setFormSilentArgs("");
    setFormArgsApproved(false);
    setFormActive(true);
    setUploadFile(null);
    setShowAddModal(true);
  };

  const openEditModal = (pkg: SoftwarePackage) => {
    setEditingPkg(pkg);
    setFormName(pkg.name);
    setFormDisplayName(pkg.display_name);
    setFormVersion(pkg.version);
    setFormOs(pkg.operating_system);
    setFormArch(pkg.architecture);
    setFormType(pkg.package_type);
    setFormDesc(pkg.description || "");
    setFormSilentArgs(pkg.silent_args || "");
    setFormArgsApproved(pkg.args_approved);
    setFormActive(pkg.is_active);
    setUploadFile(null);
    setShowAddModal(true);
  };

  const handleSavePackage = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      let saved: SoftwarePackage;
      if (editingPkg) {
        saved = await updateSoftwarePackage(editingPkg.id, {
          display_name: formDisplayName,
          version: formVersion,
          architecture: formArch,
          description: formDesc,
          silent_args: formSilentArgs || null,
          args_approved: formArgsApproved,
          is_active: formActive,
        });
      } else {
        saved = await createSoftwarePackage({
          name: formName,
          display_name: formDisplayName || formName,
          version: formVersion,
          operating_system: formOs,
          architecture: formArch,
          package_type: formType,
          description: formDesc || null,
          silent_args: formSilentArgs || null,
          args_approved: formArgsApproved,
          is_active: formActive,
        });
      }
      if (uploadFile) {
        await uploadSoftwarePackageFile(saved.id, uploadFile);
      }
      setShowAddModal(false);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save package");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeletePackage = async (pkg: SoftwarePackage) => {
    if (!window.confirm(`Delete package "${pkg.display_name || pkg.name}" v${pkg.version}?`)) {
      return;
    }
    try {
      await deleteSoftwarePackage(pkg.id);
      if (detailPkg?.id === pkg.id) {
        setDetailPkg(null);
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete package");
    }
  };

  const handleWizardPreview = async () => {
    if (!wizPkgId) return;
    setError(null);
    try {
      const res = await previewSoftwareDeployment({
        package_id: wizPkgId,
        target_os: wizOs,
        group_ids: wizGroupIds,
        host_ids: wizHostIds,
      });
      setWizPreview(res);
      setWizStep(4);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Preview failed");
    }
  };

  const handleWizardSubmit = async () => {
    if (!wizPkgId || !wizPreview || !wizConfirmed) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createSoftwareDeployment({
        package_id: wizPkgId,
        target_os: wizOs,
        install_mode: wizMode,
        host_ids: wizPreview.compatible_hosts.map((h) => h.id),
        confirmed: true,
      });
      setWizStep(1);
      setWizPkgId(null);
      setWizPreview(null);
      setWizConfirmed(false);
      setSelectedJob(created);
      setActiveTab("jobs");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deployment failed");
    } finally {
      setSubmitting(false);
    }
  };

  const formatBytes = (bytes: number) => {
    if (!bytes) return "0 B";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`;
  };

  const selectedWizPkg = packages.find((p) => p.id === wizPkgId) || null;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-blue-500/15 border border-blue-500/30 text-blue-700 dark:text-blue-400">
            <Package size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-nx-text">Software Deployment Center</h1>
            <p className="text-xs text-nx-muted">
              Centralized package repository, compatibility-checked wizard, and job centre.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary text-xs font-medium border border-nx"
          >
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
          {isAdmin && (
            <button
              onClick={openAddModal}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
            >
              <Plus size={14} /> Add Package
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-rose-700 dark:text-rose-400 hover:text-rose-200">
            <X size={14} />
          </button>
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-2 border-b border-nx pb-2">
        <button
          onClick={() => setActiveTab("catalogue")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
            activeTab === "catalogue"
              ? "bg-blue-600/20 text-blue-400 border border-blue-500/30"
              : "text-nx-muted hover:text-nx-secondary"
          }`}
        >
          Application Catalogue ({packages.length})
        </button>
        <button
          onClick={() => setActiveTab("sources")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
            activeTab === "sources"
              ? "bg-blue-600/20 text-blue-400 border border-blue-500/30"
              : "text-nx-muted hover:text-nx-secondary"
          }`}
        >
          Online / Hybrid Sources ({sources.length})
        </button>
        <button
          onClick={() => setActiveTab("updates")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
            activeTab === "updates"
              ? "bg-blue-600/20 text-blue-400 border border-blue-500/30"
              : "text-nx-muted hover:text-nx-secondary"
          }`}
        >
          Update Manager ({updates.filter((u) => u.update_available).length})
        </button>
        {canDeploy && (
          <button
            onClick={() => setActiveTab("wizard")}
            className={`px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
              activeTab === "wizard"
                ? "bg-blue-600/20 text-blue-400 border border-blue-500/30"
                : "text-nx-muted hover:text-nx-secondary"
            }`}
          >
            Deployment Wizard
          </button>
        )}
        <button
          onClick={() => setActiveTab("jobs")}
          className={`px-4 py-2 rounded-lg text-xs font-medium transition-colors ${
            activeTab === "jobs"
              ? "bg-blue-600/20 text-blue-400 border border-blue-500/30"
              : "text-nx-muted hover:text-nx-secondary"
          }`}
        >
          Deployment Job Centre ({deployments.length})
        </button>
      </div>

      {/* TAB 1: SOFTWARE CATALOGUE */}
      {activeTab === "catalogue" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <div className="relative flex-1 min-w-[200px]">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-nx-subtle-text" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search software packages..."
                className="w-full pl-9 pr-3 py-2 rounded-lg bg-nx-surface border border-nx text-xs text-nx-secondary"
              />
            </div>
            <select
              value={osFilter}
              onChange={(e) => setOsFilter(e.target.value)}
              className="px-3 py-2 rounded-lg bg-nx-surface border border-nx text-xs text-nx-secondary"
            >
              <option value="">All Operating Systems</option>
              <option value="windows">Windows</option>
              <option value="linux">Linux</option>
            </select>
            <input
              type="text"
              value={versionFilter}
              onChange={(e) => setVersionFilter(e.target.value)}
              placeholder="Filter version..."
              className="px-3 py-2 rounded-lg bg-nx-surface border border-nx text-xs text-nx-secondary w-36"
            />
          </div>

          {packages.length === 0 ? (
            <div className="p-10 rounded-xl bg-nx-surface border border-nx text-center text-xs text-nx-muted">
              No software packages found. {isAdmin ? "Click 'Add Package' to register one." : ""}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {packages.map((pkg) => (
                <div
                  key={pkg.id}
                  className="p-4 rounded-xl bg-nx-surface border border-nx flex flex-col justify-between space-y-3"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <div className="p-2.5 rounded-lg bg-nx-chip text-blue-700 dark:text-blue-400">
                        {pkg.operating_system === "windows" ? (
                          <Monitor size={18} />
                        ) : (
                          <Terminal size={18} />
                        )}
                      </div>
                      <div>
                        <div className="text-sm font-semibold text-nx-text">
                          {pkg.display_name || pkg.name}
                        </div>
                        <div className="text-[11px] text-nx-muted">
                          v{pkg.version} • {pkg.package_type.toUpperCase()} • {pkg.architecture}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                        pkg.is_active
                          ? "bg-emerald-500/15 text-emerald-400"
                          : "bg-slate-700 text-nx-muted"
                      }`}
                    >
                      {pkg.is_active ? "Active" : "Inactive"}
                    </span>
                  </div>

                  <div className="text-xs text-nx-muted line-clamp-2">
                    {pkg.description || "No description provided."}
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-nx-muted pt-2 border-t border-nx">
                    <span>Size: {formatBytes(pkg.file_size)}</span>
                    <span className="flex items-center gap-1">
                      {pkg.sha256_checksum ? (
                        <>
                          <FileCheck2 size={12} className="text-emerald-700 dark:text-emerald-400" />
                          <span className="text-emerald-700 dark:text-emerald-400">SHA-256 Verified</span>
                        </>
                      ) : (
                        <span className="text-amber-700 dark:text-amber-400">No file uploaded</span>
                      )}
                    </span>
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <div className="flex gap-1.5">
                      <button
                        onClick={() => setDetailPkg(pkg)}
                        className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                        title="View Details"
                      >
                        <Eye size={14} />
                      </button>
                      {isAdmin && (
                        <>
                          {pkg.source_url && (
                            <button
                              disabled={cachingPkgId === pkg.id}
                              onClick={async () => {
                                setCachingPkgId(pkg.id);
                                setError(null);
                                try {
                                  await cacheSoftwarePackage(pkg.id);
                                  await loadAll();
                                } catch (err) {
                                  setError(
                                    err instanceof Error
                                      ? err.message
                                      : "Failed to cache package"
                                  );
                                } finally {
                                  setCachingPkgId(null);
                                }
                              }}
                              className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover disabled:opacity-40 text-sky-700 dark:text-sky-400"
                              title="Cache to Internal Repository"
                            >
                              <Download
                                size={14}
                                className={cachingPkgId === pkg.id ? "animate-pulse" : ""}
                              />
                            </button>
                          )}
                          <button
                            onClick={() => openEditModal(pkg)}
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-nx-hover text-nx-secondary"
                            title="Edit Package"
                          >
                            <Edit3 size={14} />
                          </button>
                          <button
                            onClick={() => handleDeletePackage(pkg)}
                            className="p-1.5 rounded-lg bg-nx-chip hover:bg-rose-500/20 text-rose-700 dark:text-rose-400"
                            title="Delete Package"
                          >
                            <Trash2 size={14} />
                          </button>
                        </>
                      )}
                    </div>
                    {canDeploy && pkg.is_active && (
                      <button
                        onClick={() => {
                          setWizPkgId(pkg.id);
                          setWizOs(pkg.operating_system);
                          setWizStep(2);
                          setActiveTab("wizard");
                        }}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
                      >
                        <Play size={12} /> Deploy
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB: ONLINE / HYBRID SOURCES */}
      {activeTab === "sources" && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-nx-text">Approved Software Sources (Allowlist)</h3>
              {isAdmin && (
                <button
                  onClick={async () => {
                    const name = window.prompt("Source Name (e.g. Microsoft Official):");
                    const base_url = window.prompt("Base HTTPS URL (e.g. https://download.microsoft.com):");
                    if (name && base_url) {
                      setError(null);
                      try {
                        await createSoftwareSource({ name, base_url, operating_system: "mixed", approved: true, verify_tls: true });
                        await loadAll();
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Failed to add software source");
                      }
                    }
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
                >
                  <Plus size={13} /> Add Approved Source
                </button>
              )}
            </div>
            {sources.length === 0 ? (
              <div className="text-xs text-nx-muted py-6 text-center">No external/internal software sources configured.</div>
            ) : (
              <div className="space-y-2">
                {sources.map((s) => (
                  <div key={s.id} className="p-3 rounded-lg bg-nx-subtle border border-nx flex items-center justify-between text-xs">
                    <div>
                      <div className="font-semibold text-nx-text">{s.name} ({s.domain})</div>
                      <div className="text-[11px] text-nx-muted">{s.base_url} • TLS Verify: {s.verify_tls ? "Yes" : "No"}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`px-2 py-0.5 rounded text-[10px] ${s.approved ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400" : "bg-amber-500/20 text-amber-700 dark:text-amber-300"}`}>
                        {s.approved ? "Approved" : "Pending Approval"}
                      </span>
                      {isAdmin && (
                        <button
                          onClick={async () => {
                            setError(null);
                            try {
                              await updateSoftwareSource(s.id, { approved: !s.approved });
                              await loadAll();
                            } catch (err) {
                              setError(err instanceof Error ? err.message : "Failed to update software source");
                            }
                          }}
                          className="px-2 py-1 rounded bg-nx-chip hover:bg-nx-hover text-nx-secondary text-[11px]"
                        >
                          {s.approved ? "Revoke" : "Approve"}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB: APPLICATION UPDATE MANAGER */}
      {activeTab === "updates" && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-nx-surface border border-nx space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-nx-text">Application Update Manager</h3>
              {canDeploy && (
                <button
                  disabled={checkingUpdates}
                  onClick={async () => {
                    setCheckingUpdates(true);
                    setError(null);
                    try {
                      const res = await checkForUpdates({});
                      setUpdates(res);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Failed to check for updates");
                    } finally {
                      setCheckingUpdates(false);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-medium"
                >
                  <RefreshCw size={13} className={checkingUpdates ? "animate-spin" : ""} />{" "}
                  {checkingUpdates ? "Checking..." : "Check for Updates"}
                </button>
              )}
            </div>
            {updates.length === 0 ? (
              <div className="text-xs text-nx-muted py-6 text-center">No installed applications recorded yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-nx text-nx-muted">
                      <th className="pb-2">Host</th>
                      <th className="pb-2">Application</th>
                      <th className="pb-2">Installed</th>
                      <th className="pb-2">Latest</th>
                      <th className="pb-2">Source</th>
                      <th className="pb-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-nx-divider">
                    {updates.map((u) => (
                      <tr key={u.id}>
                        <td className="py-2 text-nx-text font-medium">{u.hostname}</td>
                        <td className="py-2 text-nx-secondary">{u.app_name}</td>
                        <td className="py-2 text-nx-muted">{u.installed_version}</td>
                        <td className="py-2 text-nx-secondary">{u.latest_version || "—"}</td>
                        <td className="py-2 text-nx-muted">{u.update_source}</td>
                        <td className="py-2">
                          <span className={`px-2 py-0.5 rounded text-[10px] ${u.update_available ? "bg-amber-500/20 text-amber-700 dark:text-amber-300" : "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400"}`}>
                            {u.update_status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: GUIDED 6-STEP DEPLOYMENT WIZARD */}
      {activeTab === "wizard" && canDeploy && (
        <div className="p-6 rounded-xl bg-nx-surface border border-nx space-y-6">
          <div className="flex items-center justify-between border-b border-nx pb-4">
            <div>
              <h2 className="text-sm font-bold text-nx-text">
                Guided Deployment Wizard — Step {wizStep} of 6
              </h2>
              <p className="text-xs text-nx-muted">
                Select package, target OS, hosts, verify compatibility, and confirm execution.
              </p>
            </div>
            <div className="flex gap-1">
              {[1, 2, 3, 4, 5, 6].map((s) => (
                <span
                  key={s}
                  className={`h-2 w-6 rounded-full ${
                    s <= wizStep ? "bg-blue-500" : "bg-slate-800"
                  }`}
                />
              ))}
            </div>
          </div>

          {wizStep === 1 && (
            <div className="space-y-3">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 1: Select Software Package
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {packages
                  .filter((p) => p.is_active)
                  .map((p) => (
                    <button
                      key={p.id}
                      onClick={() => {
                        setWizPkgId(p.id);
                        setWizOs(p.operating_system);
                      }}
                      className={`p-3 rounded-lg border text-left transition-colors ${
                        wizPkgId === p.id
                          ? "bg-blue-600/20 border-blue-500 text-nx-text"
                          : "bg-nx-subtle border-nx text-nx-secondary"
                      }`}
                    >
                      <div className="text-xs font-semibold">{p.display_name || p.name}</div>
                      <div className="text-[11px] text-nx-muted">
                        v{p.version} • {p.operating_system} ({p.package_type})
                      </div>
                    </button>
                  ))}
              </div>
              <div className="flex justify-end">
                <button
                  disabled={!wizPkgId}
                  onClick={() => setWizStep(2)}
                  className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-blue-600 disabled:opacity-40 text-white text-xs font-medium"
                >
                  Next <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}

          {wizStep === 2 && (
            <div className="space-y-4">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 2: Confirm Target Operating System
              </h3>
              <div className="flex gap-3">
                {(["windows", "linux"] as const).map((osVal) => (
                  <button
                    key={osVal}
                    onClick={() => setWizOs(osVal)}
                    className={`px-4 py-3 rounded-lg border text-xs font-medium capitalize ${
                      wizOs === osVal
                        ? "bg-blue-600/20 border-blue-500 text-nx-text"
                        : "bg-nx-subtle border-nx text-nx-muted"
                    }`}
                  >
                    {osVal}
                  </button>
                ))}
              </div>
              <div className="flex justify-between">
                <button
                  onClick={() => setWizStep(1)}
                  className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
                >
                  Back
                </button>
                <button
                  onClick={() => setWizStep(3)}
                  className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium"
                >
                  Next <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}

          {wizStep === 3 && (
            <div className="space-y-4">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 3: Select Inventory Groups or Individual Hosts
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="p-3 rounded-lg bg-nx-subtle border border-nx space-y-2 max-h-56 overflow-y-auto">
                  <div className="text-[11px] font-semibold text-nx-muted">Groups</div>
                  {groups.map((g) => (
                    <label key={g.id} className="flex items-center gap-2 text-xs text-nx-secondary">
                      <input
                        type="checkbox"
                        checked={wizGroupIds.includes(g.id)}
                        onChange={(e) =>
                          setWizGroupIds(
                            e.target.checked
                              ? [...wizGroupIds, g.id]
                              : wizGroupIds.filter((id) => id !== g.id)
                          )
                        }
                      />
                      {g.name}
                    </label>
                  ))}
                </div>
                <div className="p-3 rounded-lg bg-nx-subtle border border-nx space-y-2 max-h-56 overflow-y-auto">
                  <div className="text-[11px] font-semibold text-nx-muted">Individual Hosts</div>
                  {hosts.map((h) => (
                    <label key={h.id} className="flex items-center gap-2 text-xs text-nx-secondary">
                      <input
                        type="checkbox"
                        checked={wizHostIds.includes(h.id)}
                        onChange={(e) =>
                          setWizHostIds(
                            e.target.checked
                              ? [...wizHostIds, h.id]
                              : wizHostIds.filter((id) => id !== h.id)
                          )
                        }
                      />
                      {h.hostname} ({h.ip_address}) — {h.connection_type}
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex justify-between">
                <button
                  onClick={() => setWizStep(2)}
                  className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
                >
                  Back
                </button>
                <button
                  disabled={wizGroupIds.length === 0 && wizHostIds.length === 0}
                  onClick={handleWizardPreview}
                  className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-blue-600 disabled:opacity-40 text-white text-xs font-medium"
                >
                  Check Compatibility <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}

          {wizStep === 4 && wizPreview && (
            <div className="space-y-4">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 4: Compatibility Results &amp; Excluded Hosts
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30">
                  <div className="text-xs font-semibold text-emerald-700 dark:text-emerald-400 mb-2">
                    Compatible Hosts ({wizPreview.compatible_hosts.length})
                  </div>
                  {wizPreview.compatible_hosts.map((h) => (
                    <div key={h.id} className="text-xs text-nx-secondary py-0.5">
                      • {h.hostname} ({h.ip_address})
                    </div>
                  ))}
                </div>
                <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/30">
                  <div className="text-xs font-semibold text-rose-700 dark:text-rose-400 mb-2">
                    Excluded Hosts ({wizPreview.excluded_hosts.length})
                  </div>
                  {wizPreview.excluded_hosts.map((h) => (
                    <div key={h.id} className="text-xs text-rose-200 py-0.5">
                      • {h.hostname}: {h.reason}
                    </div>
                  ))}
                </div>
              </div>
              <div className="flex justify-between">
                <button
                  onClick={() => setWizStep(3)}
                  className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
                >
                  Back
                </button>
                <button
                  disabled={wizPreview.compatible_hosts.length === 0}
                  onClick={() => setWizStep(5)}
                  className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-blue-600 disabled:opacity-40 text-white text-xs font-medium"
                >
                  Next <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}

          {wizStep === 5 && (
            <div className="space-y-4">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 5: Select Installation Mode
              </h3>
              <div className="flex gap-3">
                {(["install", "upgrade", "reinstall"] as const).map((m) => (
                  <button
                    key={m}
                    onClick={() => setWizMode(m)}
                    className={`px-4 py-3 rounded-lg border text-xs font-medium capitalize ${
                      wizMode === m
                        ? "bg-blue-600/20 border-blue-500 text-nx-text"
                        : "bg-nx-subtle border-nx text-nx-muted"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
              <div className="flex justify-between">
                <button
                  onClick={() => setWizStep(4)}
                  className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
                >
                  Back
                </button>
                <button
                  onClick={() => setWizStep(6)}
                  className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium"
                >
                  Review Summary <ChevronRight size={14} />
                </button>
              </div>
            </div>
          )}

          {wizStep === 6 && selectedWizPkg && wizPreview && (
            <div className="space-y-4">
              <h3 className="text-xs font-semibold text-nx-secondary">
                Step 6: Review, Confirm &amp; Submit Deployment
              </h3>
              <div className="p-4 rounded-lg bg-nx-subtle border border-nx text-xs space-y-1.5">
                <div>
                  <span className="text-nx-muted">Package:</span>{" "}
                  <span className="text-nx-text font-semibold">
                    {selectedWizPkg.display_name || selectedWizPkg.name} v{selectedWizPkg.version}
                  </span>
                </div>
                <div>
                  <span className="text-nx-muted">Mode:</span>{" "}
                  <span className="text-nx-text capitalize">{wizMode}</span>
                </div>
                <div>
                  <span className="text-nx-muted">Target Hosts:</span>{" "}
                  <span className="text-nx-text">
                    {wizPreview.compatible_hosts.map((h) => h.hostname).join(", ")}
                  </span>
                </div>
              </div>

              <label className="flex items-center gap-2 text-xs text-amber-700 dark:text-amber-300">
                <input
                  type="checkbox"
                  checked={wizConfirmed}
                  onChange={(e) => setWizConfirmed(e.target.checked)}
                />
                I confirm this software deployment ({wizMode}) on the selected hosts.
              </label>

              <div className="flex justify-between">
                <button
                  onClick={() => setWizStep(5)}
                  className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
                >
                  Back
                </button>
                <button
                  disabled={!wizConfirmed || submitting}
                  onClick={handleWizardSubmit}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-xs font-medium"
                >
                  <ShieldCheck size={14} />
                  {submitting ? "Submitting..." : "Submit Deployment Job"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: DEPLOYMENT JOB CENTRE & HISTORY */}
      {activeTab === "jobs" && (
        <div className="space-y-4">
          {deployments.length === 0 ? (
            <div className="p-10 rounded-xl bg-nx-surface border border-nx text-center text-xs text-nx-muted">
              No software deployments have been executed yet.
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <div className="lg:col-span-5 space-y-2">
                {deployments.map((dep) => (
                  <button
                    key={dep.id}
                    onClick={() => setSelectedJob(dep)}
                    className={`w-full p-3.5 rounded-xl border text-left transition-colors ${
                      selectedJob?.id === dep.id
                        ? "bg-blue-600/15 border-blue-500/40"
                        : "bg-nx-surface border-nx hover:border-nx"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-nx-text">
                        #{dep.id} {dep.package_name} v{dep.package_version}
                      </span>
                      <span className="px-2 py-0.5 rounded text-[10px] bg-nx-chip text-nx-secondary capitalize">
                        {dep.status}
                      </span>
                    </div>
                    <div className="text-[11px] text-nx-muted mt-1">
                      Mode: {dep.install_mode} • OS: {dep.target_os}
                    </div>
                  </button>
                ))}
              </div>

              <div className="lg:col-span-7 p-4 rounded-xl bg-nx-surface border border-nx">
                {!selectedJob ? (
                  <div className="h-48 flex items-center justify-center text-xs text-nx-subtle-text">
                    Select a deployment job to inspect per-host results and logs.
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="flex items-center justify-between border-b border-nx pb-3">
                      <div>
                        <h3 className="text-sm font-bold text-nx-text">
                          Deployment #{selectedJob.id} — {selectedJob.package_name} v
                          {selectedJob.package_version}
                        </h3>
                        <p className="text-[11px] text-nx-muted">
                          Status: {selectedJob.status} • Mode: {selectedJob.install_mode}
                        </p>
                      </div>
                      {canDeploy && (
                        <div className="flex gap-2">
                          {selectedJob.results.some((r) =>
                            ["failed", "unreachable", "cancelled"].includes(r.status)
                          ) &&
                            selectedJob.status !== "queued" &&
                            selectedJob.status !== "running" && (
                              <button
                                onClick={async () => {
                                  setError(null);
                                  try {
                                    const updated = await retrySoftwareDeployment(selectedJob.id);
                                    setSelectedJob(updated);
                                    await loadAll();
                                  } catch (err) {
                                    setError(
                                      err instanceof Error
                                        ? err.message
                                        : "Failed to retry deployment"
                                    );
                                  }
                                }}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-amber-600/20 border border-amber-500/30 text-amber-700 dark:text-amber-300 text-xs"
                              >
                                <RotateCcw size={12} /> Retry Failed
                              </button>
                            )}
                          {(selectedJob.status === "queued" || selectedJob.status === "running") && (
                            <button
                              onClick={async () => {
                                setError(null);
                                try {
                                  const updated = await cancelSoftwareDeployment(selectedJob.id);
                                  setSelectedJob(updated);
                                  await loadAll();
                                } catch (err) {
                                  setError(
                                    err instanceof Error
                                      ? err.message
                                      : "Failed to cancel deployment"
                                  );
                                }
                              }}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600/20 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs"
                            >
                              <XCircle size={12} /> Cancel
                            </button>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="space-y-2">
                      {selectedJob.results.map((r) => (
                        <div
                          key={r.id}
                          className="p-3 rounded-lg bg-nx-subtle border border-nx text-xs space-y-1.5"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-nx-text flex items-center gap-1.5">
                              <Server size={13} className="text-blue-700 dark:text-blue-400" /> {r.hostname}
                            </span>
                            <div className="flex items-center gap-2">
                              <span className="text-[11px] text-nx-muted">
                                Verify: {r.verification_status}
                              </span>
                              <span
                                className={`px-2 py-0.5 rounded text-[10px] ${
                                  r.status === "success"
                                    ? "bg-emerald-500/20 text-emerald-400"
                                    : r.status === "failed"
                                    ? "bg-rose-500/20 text-rose-400"
                                    : r.status === "unreachable"
                                    ? "bg-orange-500/20 text-orange-300"
                                    : r.status === "running"
                                    ? "bg-blue-500/20 text-blue-300"
                                    : r.status === "cancelled"
                                    ? "bg-amber-500/20 text-amber-300"
                                    : r.status === "skipped"
                                    ? "bg-slate-700/70 text-nx-secondary"
                                    : "bg-nx-chip text-nx-secondary"
                                }`}
                              >
                                {r.status}
                              </span>
                            </div>
                          </div>
                          {r.error_message && (
                            <div className="text-rose-700 dark:text-rose-300 text-[11px]">{r.error_message}</div>
                          )}
                          {r.output && (
                            <pre className="p-2 rounded bg-nx-subtle text-[11px] text-nx-secondary overflow-x-auto max-h-40">
                              {r.output}
                            </pre>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* ADD / EDIT PACKAGE MODAL */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <form
            onSubmit={handleSavePackage}
            className="w-full max-w-lg bg-nx-surface border border-nx rounded-2xl p-6 space-y-4 max-h-[90vh] overflow-y-auto"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-nx-text">
                {editingPkg ? "Edit Software Package" : "Add Software Package"}
              </h3>
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="text-nx-muted hover:text-nx-text"
              >
                <X size={16} />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-nx-muted mb-1">Package Name</label>
                <input
                  required
                  disabled={!!editingPkg}
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-muted mb-1">Display Name</label>
                <input
                  value={formDisplayName}
                  onChange={(e) => setFormDisplayName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-muted mb-1">Version</label>
                <input
                  required
                  value={formVersion}
                  onChange={(e) => setFormVersion(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                />
              </div>
              <div>
                <label className="block text-nx-muted mb-1">OS</label>
                <select
                  disabled={!!editingPkg}
                  value={formOs}
                  onChange={(e) => {
                    const osVal = e.target.value as "windows" | "linux";
                    setFormOs(osVal);
                    setFormType(osVal === "windows" ? "msi" : "deb");
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="windows">Windows</option>
                  <option value="linux">Linux</option>
                </select>
              </div>
              <div>
                <label className="block text-nx-muted mb-1">Format</label>
                <select
                  disabled={!!editingPkg}
                  value={formType}
                  onChange={(e) => setFormType(e.target.value as "msi" | "exe" | "deb")}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  {formOs === "windows" ? (
                    <>
                      <option value="msi">MSI</option>
                      <option value="exe">EXE</option>
                    </>
                  ) : (
                    <option value="deb">DEB</option>
                  )}
                </select>
              </div>
              <div>
                <label className="block text-nx-muted mb-1">Architecture</label>
                <select
                  value={formArch}
                  onChange={(e) => setFormArch(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
                >
                  <option value="x86_64">x86_64</option>
                  <option value="x86">x86</option>
                  <option value="arm64">arm64</option>
                  <option value="any">any</option>
                </select>
              </div>
            </div>

            <div className="text-xs">
              <label className="block text-nx-muted mb-1">Silent Install Arguments</label>
              <input
                value={formSilentArgs}
                onChange={(e) => setFormSilentArgs(e.target.value)}
                placeholder={formType === "exe" ? "Required for EXE (e.g. /S)" : "/qn /norestart"}
                className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
              />
              {formType === "exe" && (
                <label className="flex items-center gap-2 mt-2 text-amber-700 dark:text-amber-300">
                  <input
                    type="checkbox"
                    checked={formArgsApproved}
                    onChange={(e) => setFormArgsApproved(e.target.checked)}
                  />
                  Approve EXE silent arguments for production deployment
                </label>
              )}
            </div>

            <div className="text-xs space-y-2">
              <label className="block text-nx-muted mb-1">Description</label>
              <textarea
                rows={2}
                value={formDesc}
                onChange={(e) => setFormDesc(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-nx-subtle border border-nx text-nx-text"
              />
              <label className="flex items-center gap-2 text-nx-secondary cursor-pointer pt-1">
                <input
                  type="checkbox"
                  checked={formActive}
                  onChange={(e) => setFormActive(e.target.checked)}
                />
                Active in software catalogue (available for deployment)
              </label>
            </div>

            <div className="text-xs">
              <label className="block text-nx-muted mb-1">
                Upload Package File ({formType.toUpperCase()})
              </label>
              <input
                type="file"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="w-full text-nx-secondary"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="px-4 py-2 rounded-lg bg-nx-chip text-nx-secondary text-xs"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
              >
                {submitting ? "Saving..." : "Save Package"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* PACKAGE DETAILS MODAL */}
      {detailPkg && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-nx-surface border border-nx rounded-2xl p-6 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-nx-text">
                {detailPkg.display_name || detailPkg.name}
              </h3>
              <button onClick={() => setDetailPkg(null)} className="text-nx-muted hover:text-nx-text">
                <X size={16} />
              </button>
            </div>
            <div><span className="text-nx-muted">Version:</span> {detailPkg.version}</div>
            <div><span className="text-nx-muted">OS / Arch:</span> {detailPkg.operating_system} / {detailPkg.architecture}</div>
            <div><span className="text-nx-muted">Format:</span> {detailPkg.package_type.toUpperCase()}</div>
            <div><span className="text-nx-muted">Size:</span> {formatBytes(detailPkg.file_size)}</div>
            <div className="break-all">
              <span className="text-nx-muted">SHA-256:</span> {detailPkg.sha256_checksum || "Not uploaded"}
            </div>
            <div><span className="text-nx-muted">Silent Args:</span> {detailPkg.silent_args || "None"}</div>
            <div><span className="text-nx-muted">Description:</span> {detailPkg.description || "—"}</div>
          </div>
        </div>
      )}
    </div>
  );
}
