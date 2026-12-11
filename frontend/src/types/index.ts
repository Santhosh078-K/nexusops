export type UserRole = "administrator" | "operator" | "viewer";

export interface User {
  id: number;
  username: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface JobSummary {
  id: number;
  job_name: string;
  playbook_id: number | null;
  status: string;
  target_hosts: string | null;
  check_mode: boolean;
  started_by: number | null;
  started_at: string | null;
  completed_at: string | null;
  execution_duration: number | null;
}

export interface DashboardStats {
  total_hosts: number;
  online_hosts: number;
  offline_hosts: number;
  unknown_hosts: number;
  windows_hosts: number;
  linux_hosts: number;
  active_jobs: number;
  successful_jobs: number;
  failed_jobs: number;
  total_playbooks: number;
  recent_jobs: JobSummary[];
}

export interface InventorySummary {
  total_hosts: number;
  linux_hosts: number;
  windows_hosts: number;
  online_hosts: number;
  offline_hosts: number;
  unknown_hosts: number;
}

export interface InventoryGroup {
  id: number;
  name: string;
  description: string | null;
  operating_system: string | null;
  host_count: number;
}

export interface InventoryHost {
  id: number;
  hostname: string;
  ip_address: string;
  operating_system: string | null;
  os_version: string | null;
  connection_type: "ssh" | "winrm" | string;
  status: "online" | "offline" | "unknown" | string;
  inventory_group_id: number | null;
  group_name: string | null;
  ansible_port: number | null;
  ansible_user: string | null;
  host_vars: Record<string, unknown>;
  source_inventory: string | null;
  last_seen: string | null;
  last_checked: string | null;
  created_at: string;
}

export interface HostListResponse {
  items: InventoryHost[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ConnectivityCheck {
  id: number;
  host_id: number;
  connection_type: string;
  status: string;
  error_type: string | null;
  message: string | null;
  latency_ms: number | null;
  checked_at: string;
}

export interface AutomationHistoryItem {
  job_id: number;
  playbook_name: string | null;
  status: string;
  changed: boolean;
  failed: boolean;
  started_at: string | null;
  finished_at: string | null;
}

export interface HostDetail extends InventoryHost {
  facts: Record<string, unknown> | null;
  connectivity_history: ConnectivityCheck[];
  automation_history: AutomationHistoryItem[];
}

export interface ParsedGroupPreview {
  name: string;
  operating_system: string;
  host_count: number;
  group_vars: Record<string, unknown>;
}

export interface ParsedHostPreview {
  hostname: string;
  ip_address: string;
  group_name: string;
  operating_system: string;
  connection_type: string;
  ansible_port: number | null;
  ansible_user: string | null;
  host_vars: Record<string, unknown>;
  action: "create" | "update" | "unchanged";
}

export interface InventoryImportPreviewResponse {
  source: string;
  groups: ParsedGroupPreview[];
  hosts: ParsedHostPreview[];
  warnings: string[];
}

export interface InventoryImportCommitResponse {
  created_groups: number;
  created_hosts: number;
  updated_hosts: number;
  skipped_hosts: number;
  warnings: string[];
}

export interface ConnectivityTestResponse {
  host: InventoryHost;
  check: ConnectivityCheck;
}

export interface PlaybookItem {
  id: number;
  name: string;
  description: string | null;
  relative_path: string;
  category: string;
  os_compatibility: string;
  approved: boolean;
  validation_status: "not_validated" | "valid" | "invalid" | "validation_failed" | string;
  validation_message: string | null;
  validated_at: string | null;
  updated_at: string | null;
  created_at: string;
}

export interface PlaybookDetail extends PlaybookItem {
  content: string;
  tasks_summary: string[];
  variables_overview: string[];
}

export interface PlaybookSummary {
  total_playbooks: number;
  valid_playbooks: number;
  invalid_playbooks: number;
  not_validated: number;
}

export interface PlaybookValidationResult {
  playbook_id: number;
  stage: string;
  validation_status: string;
  valid: boolean;
  message: string;
  stdout?: string | null;
  stderr?: string | null;
  validated_at: string;
}

export interface PlaybookExecutionResult {
  job_id: number;
  playbook_id: number;
  status: string;
  check_mode: boolean;
  target_hosts: string[];
  started_at: string | null;
  completed_at: string | null;
  stdout: string;
  stderr: string;
}

export interface SoftwarePackage {
  id: number;
  name: string;
  display_name: string;
  version: string;
  operating_system: "windows" | "linux";
  architecture: string;
  package_type: "msi" | "exe" | "deb";
  repository_path: string;
  file_size: number;
  sha256_checksum: string | null;
  description: string | null;
  silent_args: string | null;
  args_approved: boolean;
  is_active: boolean;
  source_mode: "online" | "offline" | "hybrid";
  source_origin: "internet" | "internal_repo" | "manual_upload";
  source_url: string | null;
  source_id: number | null;
  requires_reboot: boolean;
  cached_at: string | null;
  uploaded_by: number | null;
  created_at: string;
  updated_at: string;
}

export interface DeploymentPreviewResponse {
  package_id: number;
  package_name: string;
  package_version: string;
  compatible_hosts: {
    id: number;
    hostname: string;
    ip_address: string;
    operating_system: string | null;
    connection_type: string;
    status: string;
  }[];
  excluded_hosts: {
    id: number;
    hostname: string;
    reason: string;
  }[];
}

export interface SoftwareDeploymentResult {
  id: number;
  deployment_id: number;
  hostname: string;
  status: string;
  verification_status: string;
  output: string | null;
  error_message: string | null;
  updated_at: string;
}

export interface SoftwareDeployment {
  id: number;
  package_id: number | null;
  package_name: string;
  package_version: string;
  target_os: string;
  install_mode: string;
  target_hosts: string;
  status: string;
  started_by: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  results: SoftwareDeploymentResult[];
}

export interface SoftwareSource {
  id: number;
  name: string;
  base_url: string;
  domain: string;
  operating_system: "windows" | "linux" | "mixed";
  approved: boolean;
  verify_tls: boolean;
  created_by: number | null;
  created_at: string;
}

export interface InstalledApplication {
  id: number;
  host_id: number;
  hostname: string;
  app_name: string;
  installed_version: string;
  latest_version: string | null;
  update_available: boolean;
  operating_system: string;
  update_source: string;
  update_status: string;
  last_checked: string;
}
