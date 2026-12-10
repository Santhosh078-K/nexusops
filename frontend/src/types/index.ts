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
