export interface AIModelItem {
  id: number;
  model_name: string;
  display_name: string;
  is_default: boolean;
  context_limit: number | null;
  supports_tools: boolean;
}

export interface AIProviderItem {
  id: number;
  name: string;
  provider_type: "ollama" | "openai_compatible" | "openai" | "anthropic" | string;
  base_url: string;
  has_api_key: boolean;
  is_local: boolean;
  is_enabled: boolean;
  is_default: boolean;
  timeout_seconds: number;
  temperature: number;
  context_limit: number | null;
  health_status: string;
  last_error: string | null;
  last_checked_at: string | null;
  models: AIModelItem[];
}

export interface AIAgentItem {
  id: number;
  slug: string;
  name: string;
  description: string | null;
  system_instructions: string;
  provider_id: number | null;
  model_name: string | null;
  enabled_tools: string[];
  permission_profile: string;
  skill_slugs: string[];
  is_builtin: boolean;
  is_enabled: boolean;
}

export interface AISessionItem {
  id: number;
  session_uuid: string;
  title: string;
  user_id: number;
  agent_id: number | null;
  provider_id: number | null;
  model_name: string | null;
  host_id: number | null;
  is_archived: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface AIMessageItem {
  id: number;
  role: "user" | "assistant" | "system" | "tool" | string;
  content: string;
  plan_summary: string | null;
  slash_command: string | null;
  status: string;
  model_name: string | null;
  created_at: string | null;
}

export interface AIApprovalItem {
  id: number;
  tool_call_id: number;
  session_id: number;
  tool_name: string | null;
  arguments: Record<string, unknown>;
  risk_level: string;
  summary: string;
  target_hosts: string | null;
  status: "pending" | "approved" | "rejected" | "expired" | string;
  review_note: string | null;
  created_at: string | null;
  reviewed_at: string | null;
}

export interface AIToolCallItem {
  id: number;
  message_id: number | null;
  tool_name: string;
  risk_level: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  status: string;
  error_message: string | null;
  duration_ms: number | null;
  approval?: Partial<AIApprovalItem> | null;
  created_at: string | null;
}

export interface AIToolMeta {
  name: string;
  description: string;
  risk_level: string;
  allowed: boolean;
  requires_approval: boolean;
  timeout_seconds: number;
}
