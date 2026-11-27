import type { AgentCategory, AgentDevelopmentStatus, AgentOrganization } from './domain';

export interface AgentTemplate {
  id: string;
  name: string;
  description: string;
  organization: AgentOrganization;
  role: string;
  category: AgentCategory;
  system_prompt: string;
  purpose: string;
  responsibilities: string[];
  tasks: string[];
  expected_outcomes: string[];
  assigned_tools: string[];
  execution_scope: 'read_only' | 'sandbox' | 'restricted';
  read_access: boolean;
  write_access: boolean;
  requires_approval: boolean;
}

export interface CredentialRef {
  ref: string;
  scope: string;
  configured: boolean;
}

export interface CustomAgentInput {
  id?: string;
  name: string;
  description: string;
  organization: AgentOrganization;
  role: string;
  category: AgentCategory;
  provider: 'anthropic' | 'openrouter' | 'ollama' | 'vllm' | 'mock' | null;
  model: string | null;
  temperature: number;
  max_tokens: number;
  credential_ref: string | null;
  purpose: string;
  responsibilities: string[];
  tasks: string[];
  expected_outcomes: string[];
  system_prompt: string;
  assigned_tools: string[];
  execution_scope: 'read_only' | 'sandbox' | 'restricted';
  read_access: boolean;
  write_access: boolean;
  restrictions: string[];
  requires_approval: boolean;
  input_schema_spec: Record<string, unknown>;
  output_schema_spec: Record<string, unknown>;
  timeout_s: number;
  max_retries: number;
  token_budget: number;
  max_concurrent_runs: number;
  context_config: Record<string, unknown>;
  workflow_assignments: Record<string, unknown>;
  development_status: AgentDevelopmentStatus;
  enabled: boolean;
  published: boolean;
  template_id?: string | null;
  change_note?: string;
}

export interface CustomAgent extends CustomAgentInput {
  id: string;
  current_version: number;
  runtime_status: 'Enabled' | 'Disabled' | 'Unavailable';
  created_by: string;
  updated_by: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface AgentVersionItem {
  id: string;
  agent_id: string;
  version: number;
  change_note: string;
  snapshot: Record<string, unknown>;
  created_by: string;
  created_at: string | null;
}

export interface PlaygroundRunResult {
  run_id: string;
  status: string;
  output: Record<string, unknown> | null;
  summary: string | null;
  error: string | null;
  provider: string | null;
  model: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  tool_calls: Array<{
    id: string;
    tool_name: string;
    status: string;
    error: string | null;
    duration_ms: number;
  }>;
}

export interface AuditLogItem {
  id: number;
  ts: string | null;
  actor: string;
  action: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown> | null;
}
