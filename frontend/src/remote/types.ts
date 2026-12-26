import { getToken } from "../services/api";

export type RemoteAccessSection =
  | "ssh"
  | "terminals"
  | "sftp"
  | "tunnels"
  | "rdp"
  | "vnc"
  | "recent"
  | "favorites";

export interface LinuxHost {
  id: number;
  hostname: string;
  ip_address: string;
  operating_system: string | null;
  status: string;
  fingerprint_verified: boolean;
  fingerprint_sha256: string | null;
  fingerprint_port: number | null;
  fingerprint_approved_at: string | null;
}

export interface SshProfile {
  id: number;
  name: string;
  host_id: number;
  hostname: string | null;
  ip_address: string | null;
  host_status: string;
  host_active?: boolean;
  fingerprint_verified: boolean;
  ssh_username: string;
  ssh_port: number;
  auth_method: "ssh_key" | "password";
  font_size: number;
  is_favorite: boolean;
  description: string | null;
  tags: string | null;
  has_password: boolean;
  has_private_key: boolean;
  has_passphrase: boolean;
  last_connected_at: string | null;
  created_by: number | null;
  created_at: string | null;
}

export interface TerminalSessionRecord {
  id: number;
  session_uuid: string;
  host_id: number;
  hostname: string | null;
  ip_address: string | null;
  user_id: number;
  profile_id: number | null;
  ssh_username: string;
  ssh_port: number;
  status: string;
  started_at: string;
  ended_at: string | null;
  duration_seconds: number;
  close_reason: string | null;
}

export interface TerminalLaunchRequest {
  requestId: string;
  hostId: number;
  profileId?: number | null;
  label: string;
  hostname: string;
  sshUsername: string;
  sshPort: number;
  fontSize?: number;
}

export interface SftpEntry {
  filename: string;
  full_path: string;
  is_dir: boolean;
  size: number;
  permissions: string;
  mtime: string | null;
  uid: number | null;
  gid: number | null;
}

export interface SftpTransferLog {
  id: number;
  host_id: number;
  hostname: string | null;
  operation: string;
  remote_path: string;
  size_bytes: number;
  status: string;
  error_message: string | null;
  created_at: string;
}

export interface TunnelProfile {
  id: number;
  name: string;
  host_id: number;
  hostname: string | null;
  profile_id: number | null;
  ssh_username: string;
  ssh_port: number;
  tunnel_type: "local" | "remote" | "dynamic";
  bind_address: string;
  listen_port: number;
  target_host: string | null;
  target_port: number | null;
  status: string;
  active_tunnel_id: string | null;
  last_started_at: string | null;
  last_error: string | null;
}

export interface ActiveTunnel {
  tunnel_id: string;
  host_id: number;
  tunnel_profile_id: number | null;
  tunnel_type: "local" | "remote" | "dynamic";
  bind_address: string;
  listen_port: number;
  target_host: string | null;
  target_port: number | null;
  status: string;
}

export interface WindowsHost {
  id: number;
  hostname: string;
  ip_address: string;
  operating_system: string | null;
  connection_type: string;
  status: string;
}

export interface RdpProfile {
  id: number;
  name: string;
  host_id: number;
  hostname: string | null;
  ip_address: string | null;
  operating_system: string | null;
  host_status: string;
  host_active?: boolean;
  rdp_port: number;
  username: string;
  domain: string | null;
  resolution: string;
  color_depth: number;
  clipboard_enabled: boolean;
  file_transfer_enabled: boolean;
  nla_enabled: boolean;
  is_favorite: boolean;
  has_password: boolean;
  last_connected_at: string | null;
  created_by: number | null;
  created_at: string | null;
}

export interface RdpSessionRecord {
  session_uuid: string;
  profile_id: number | null;
  profile_name: string | null;
  host_id: number;
  hostname: string | null;
  ip_address: string | null;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  duration_seconds: number;
  close_reason: string | null;
}

export interface RdpGatewayStatus {
  configured: boolean;
  public_url_configured: boolean;
  tls_verification_enabled: boolean;
  token_ttl_seconds: number;
}

export interface RdpGatewayHealth extends RdpGatewayStatus {
  secret_key_valid: boolean;
  public_url_browser_safe: boolean;
  reachable: boolean;
  api_tokens_status: "unconfigured" | "ready" | "missing" | "unexpected" | "unreachable" | "gateway_error";
  http_status: number | null;
  error: string | null;
  checked_at: string;
}

export interface RemoteAccessHealth {
  status: string;
  total_linux_hosts: number;
  verified_linux_hosts: number;
  active_terminals: number;
  active_tunnels: number;
}

export interface VncCandidateHost {
  id: number;
  hostname: string;
  ip_address: string;
  operating_system: string | null;
  connection_type: string;
  status: string;
  source: "inventory";
  vnc_detected: false;
}

export interface VncProfile {
  id: number;
  name: string;
  host_source: "inventory" | "manual";
  host_id: number | null;
  hostname: string;
  ip_address: string;
  target_host: string;
  operating_system: string | null;
  host_status: string;
  vnc_port: number;
  display_number: number | null;
  effective_port: number;
  server_type: "tigervnc" | "tightvnc" | "realvnc" | "ultravnc" | "other";
  auth_mode: "vnc_password" | "username_password" | "none";
  encryption_mode: "standard" | "ssh_tunnel" | "tls_required";
  ssh_profile_id: number | null;
  ssh_profile_name: string | null;
  ssh_fingerprint_verified: boolean;
  remote_vnc_host: string;
  username: string | null;
  has_username: boolean;
  has_password: boolean;
  color_depth: number;
  clipboard_enabled: boolean;
  read_only: boolean;
  compress_level: number;
  cursor_mode: "local" | "remote";
  timeout_seconds: number;
  is_favorite: boolean;
  notes: string | null;
  last_connected_at: string | null;
  created_by: number | null;
  created_at: string | null;
}

export interface VncSessionRecord {
  session_uuid: string;
  profile_id: number | null;
  profile_name: string | null;
  host_id: number | null;
  hostname: string;
  target_host: string;
  target_port: number;
  ssh_tunneled?: boolean;
  tunnel_active?: boolean;
  tunnel_endpoint?: string | null;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  duration_seconds: number;
  close_reason: string | null;
}

export interface VncGatewayHealth extends RdpGatewayHealth {
  vnc_tls_supported: boolean;
}

export async function remoteApiFetch<T = any>(
  url: string,
  opts: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(opts.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (!(opts.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(url, { ...opts, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  if (res.status === 204 || res.status === 205 || res.headers.get("content-length") === "0") {
    return null as T;
  }
  const text = await res.text();
  if (!text) {
    return null as T;
  }
  return JSON.parse(text) as T;
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let value = bytes;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value < 10 && idx > 0 ? value.toFixed(1) : Math.round(value)} ${units[idx]}`;
}

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs > 0) {
    return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function formatRelativeTime(iso: string | null): string {
  if (!iso) return "Never";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const diffSec = Math.floor((Date.now() - dt.getTime()) / 1000);
  if (diffSec < 60) return "Just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return dt.toLocaleString();
}
