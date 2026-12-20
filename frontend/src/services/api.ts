import type { DashboardStats, User } from "../types";

const TOKEN_KEY = "nexusops_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (!(options.body instanceof FormData) && !(options.body instanceof URLSearchParams)) {
    headers["Content-Type"] = headers["Content-Type"] || "application/json";
  }

  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  if (res.status === 204 || res.status === 205 || res.headers.get("content-length") === "0") {
    return undefined as T;
  }
  const text = await res.text();
  if (!text) {
    return undefined as T;
  }
  return JSON.parse(text) as T;
}

export async function login(username: string, password: string): Promise<string> {
  const body = new URLSearchParams({ username, password });
  const data = await request<{ access_token: string }>("/api/auth/login", {
    method: "POST",
    body,
  });
  setToken(data.access_token);
  return data.access_token;
}

export async function fetchMe(): Promise<User> {
  return request<User>("/api/auth/me");
}

export async function fetchDashboardStats(): Promise<DashboardStats> {
  return request<DashboardStats>("/api/dashboard/stats");
}

import type {
  ConnectivityTestResponse,
  HostDetail,
  HostListResponse,
  InventoryGroup,
  InventoryImportCommitResponse,
  InventoryImportPreviewResponse,
  InventorySummary,
} from "../types";

export async function fetchInventorySummary(): Promise<InventorySummary> {
  return request<InventorySummary>("/api/inventory/summary");
}

export async function fetchInventoryGroups(): Promise<InventoryGroup[]> {
  return request<InventoryGroup[]>("/api/inventory/groups");
}

export interface HostQueryParams {
  search?: string;
  group_id?: number | "";
  os?: string;
  status?: string;
  connection_type?: string;
  sort_by?: string;
  sort_dir?: "asc" | "desc";
  page?: number;
  page_size?: number;
}

export async function fetchInventoryHosts(params: HostQueryParams): Promise<HostListResponse> {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") {
      qs.set(k, String(v));
    }
  });
  return request<HostListResponse>(`/api/inventory/hosts?${qs.toString()}`);
}

export async function fetchHostDetail(hostId: number): Promise<HostDetail> {
  return request<HostDetail>(`/api/inventory/hosts/${hostId}`);
}

export async function testHostConnectivity(hostId: number): Promise<ConnectivityTestResponse> {
  return request<ConnectivityTestResponse>(`/api/inventory/hosts/${hostId}/test-connectivity`, {
    method: "POST",
  });
}

export interface ConnectivityJob {
  id: number;
  host_id: number;
  status: "queued" | "running" | "successful" | "failed" | "cancelled" | string;
  error_message: string | null;
  check_id: number | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export async function testHostConnectivityAsync(hostId: number): Promise<ConnectivityJob> {
  return request<ConnectivityJob>(`/api/inventory/hosts/${hostId}/test-connectivity-async`, {
    method: "POST",
  });
}

export async function fetchConnectivityJob(jobId: number): Promise<ConnectivityJob> {
  return request<ConnectivityJob>(`/api/inventory/connectivity-jobs/${jobId}`);
}

export async function pollConnectivityJob(hostId: number): Promise<ConnectivityJob> {
  const job = await testHostConnectivityAsync(hostId);
  for (let i = 0; i < 30; i++) {
    if (job.status === "successful" || job.status === "failed" || job.status === "cancelled") {
      return job;
    }
    await new Promise((r) => setTimeout(r, 800));
    const current = await fetchConnectivityJob(job.id);
    if (current.status === "successful" || current.status === "failed" || current.status === "cancelled") {
      return current;
    }
  }
  return fetchConnectivityJob(job.id);
}

import type {
  PlaybookDetail,
  PlaybookExecutionResult,
  PlaybookItem,
  PlaybookSummary,
  PlaybookValidationResult,
} from "../types";

export async function fetchPlaybookSummary(): Promise<PlaybookSummary> {
  return request<PlaybookSummary>("/api/playbooks/summary");
}

export async function fetchPlaybooks(params?: {
  search?: string;
  category?: string;
  validation_status?: string;
}): Promise<PlaybookItem[]> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.category) qs.set("category", params.category);
  if (params?.validation_status) qs.set("validation_status", params.validation_status);
  const query = qs.toString();
  return request<PlaybookItem[]>(`/api/playbooks${query ? `?${query}` : ""}`);
}

export async function fetchPlaybookDetail(id: number): Promise<PlaybookDetail> {
  return request<PlaybookDetail>(`/api/playbooks/${id}`);
}

export async function createPlaybook(payload: {
  name: string;
  relative_path: string;
  description?: string;
  category: string;
  os_compatibility: string;
  content: string;
  approved?: boolean;
}): Promise<PlaybookDetail> {
  return request<PlaybookDetail>("/api/playbooks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updatePlaybook(
  id: number,
  payload: {
    description?: string;
    category?: string;
    os_compatibility?: string;
    content?: string;
    approved?: boolean;
  }
): Promise<PlaybookDetail> {
  return request<PlaybookDetail>(`/api/playbooks/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function deletePlaybook(id: number): Promise<void> {
  await request<void>(`/api/playbooks/${id}?confirm=true`, { method: "DELETE" });
}

export async function validatePlaybookYaml(id: number): Promise<PlaybookValidationResult> {
  return request<PlaybookValidationResult>(`/api/playbooks/${id}/validate`, { method: "POST" });
}

export async function syntaxCheckPlaybook(id: number): Promise<PlaybookValidationResult> {
  return request<PlaybookValidationResult>(`/api/playbooks/${id}/syntax-check`, { method: "POST" });
}

export async function approvePlaybook(id: number): Promise<PlaybookItem> {
  return request<PlaybookItem>(`/api/playbooks/${id}/approve`, { method: "POST" });
}

export async function rejectPlaybook(id: number): Promise<PlaybookItem> {
  return request<PlaybookItem>(`/api/playbooks/${id}/reject`, { method: "POST" });
}

export async function executePlaybook(
  id: number,
  payload: {
    host_ids: number[];
    group_ids: number[];
    check_mode: boolean;
    forks: number;
    extra_vars: Record<string, unknown>;
    confirm_execution: boolean;
  }
): Promise<PlaybookExecutionResult> {
  return request<PlaybookExecutionResult>(`/api/playbooks/${id}/execute`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function previewInventoryImport(payload: {
  file_path?: string;
  ini_content?: string;
}): Promise<InventoryImportPreviewResponse> {
  return request<InventoryImportPreviewResponse>("/api/inventory/import/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function commitInventoryImport(payload: {
  file_path?: string;
  ini_content?: string;
  overwrite_existing?: boolean;
}): Promise<InventoryImportCommitResponse> {
  return request<InventoryImportCommitResponse>("/api/inventory/import/commit", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// Phase 4: Software Deployment API
export async function fetchSoftwarePackages(params?: {
  search?: string;
  os?: string;
  version?: string;
}): Promise<import("../types").SoftwarePackage[]> {
  const qs = new URLSearchParams();
  if (params?.search) qs.set("search", params.search);
  if (params?.os) qs.set("os", params.os);
  if (params?.version) qs.set("version", params.version);
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/software/packages${query}`);
}

export async function createSoftwarePackage(
  payload: Record<string, unknown>
): Promise<import("../types").SoftwarePackage> {
  return request("/api/software/packages", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateSoftwarePackage(
  id: number,
  payload: Record<string, unknown>
): Promise<import("../types").SoftwarePackage> {
  return request(`/api/software/packages/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function deleteSoftwarePackage(id: number): Promise<void> {
  const token = getToken();
  const res = await fetch(`/api/software/packages/${id}`, {
    method: "DELETE",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Failed to delete package");
  }
}

export async function uploadSoftwarePackageFile(
  id: number,
  file: File
): Promise<import("../types").SoftwarePackage> {
  const formData = new FormData();
  formData.append("file", file);
  return request(`/api/software/packages/${id}/upload`, {
    method: "POST",
    body: formData,
  });
}

export async function previewSoftwareDeployment(payload: {
  package_id: number;
  target_os: string;
  group_ids: number[];
  host_ids: number[];
}): Promise<import("../types").DeploymentPreviewResponse> {
  return request("/api/software/deployments/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createSoftwareDeployment(payload: {
  package_id: number;
  target_os: string;
  install_mode: string;
  host_ids: number[];
  confirmed: boolean;
}): Promise<import("../types").SoftwareDeployment> {
  return request("/api/software/deployments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchSoftwareDeployments(): Promise<
  import("../types").SoftwareDeployment[]
> {
  return request("/api/software/deployments");
}

export async function retrySoftwareDeployment(
  id: number
): Promise<import("../types").SoftwareDeployment> {
  return request(`/api/software/deployments/${id}/retry`, { method: "POST" });
}

export async function cancelSoftwareDeployment(
  id: number
): Promise<import("../types").SoftwareDeployment> {
  return request(`/api/software/deployments/${id}/cancel`, { method: "POST" });
}

export async function fetchSoftwareSources(): Promise<import("../types").SoftwareSource[]> {
  return request("/api/software/sources");
}

export async function createSoftwareSource(
  payload: Record<string, unknown>
): Promise<import("../types").SoftwareSource> {
  return request("/api/software/sources", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateSoftwareSource(
  id: number,
  payload: Record<string, unknown>
): Promise<import("../types").SoftwareSource> {
  return request(`/api/software/sources/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function cacheSoftwarePackage(
  id: number
): Promise<import("../types").SoftwarePackage> {
  return request(`/api/software/packages/${id}/cache`, { method: "POST" });
}

export async function fetchInstalledUpdates(): Promise<import("../types").InstalledApplication[]> {
  return request("/api/software/updates");
}

export async function checkForUpdates(payload: {
  host_ids?: number[];
  group_ids?: number[];
}): Promise<import("../types").InstalledApplication[]> {
  return request("/api/software/updates/check", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
