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
  return res.json();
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
