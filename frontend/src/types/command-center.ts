export interface CommandCenterSummary {
  total_agents: number;
  enabled_agents: number;
  running_agents: number;
  agents_requiring_attention: number;
  total_organizations: number;
  active_tools_count: number;
}

export interface OrganizationSummary {
  id: 'qa' | 'security' | 'devops' | string;
  name: string;
  description: string;
  registered_agents_count: number;
  enabled_agents_count: number;
  running_agents_count: number;
  health: 'healthy' | 'degraded' | 'failed' | 'unknown';
  agents: string[];
  agent_ids: string[];
  recent_activity?: string | null;
}

export interface RecentAgentActivityItem {
  id: string;
  event_type: string;
  agent_name: string;
  agent_id: string;
  organization: string;
  event_description: string;
  timestamp: string;
  status: 'running' | 'completed' | 'failed' | 'info' | 'warning';
  link_url?: string | null;
  run_id?: string | null;
  product_name?: string | null;
}

export interface AgentHealthItem {
  agent_id: string;
  name: string;
  organization: string;
  category: string;
  status: 'healthy' | 'degraded' | 'unavailable' | 'failed' | 'disabled' | 'idle';
  execution_status: 'running' | 'idle' | 'failed' | 'disabled';
  last_heartbeat?: string | null;
  last_successful_execution?: string | null;
  recent_errors: string[];
  runtime_availability: 'operational' | 'degraded' | 'not_reported' | 'down';
  built: boolean;
  uses_ai: boolean;
}

export interface ModelProviderItem {
  provider_name: string;
  provider_id: string;
  model_identifier: string;
  availability: 'operational' | 'configured' | 'not_configured' | 'down';
  is_active: boolean;
  assigned_agents_count: number;
  assigned_agents: string[];
  last_successful_request?: string | null;
  recent_errors: string[];
  license?: string | null;
  self_hostable: boolean;
}

export interface EngineeringToolItem {
  name: string;
  tool_key: string;
  version: string;
  category: 'QA' | 'Security' | 'DevOps' | 'Shared Infrastructure';
  organization: string;
  assigned_agents: string[];
  availability: 'operational' | 'available' | 'degraded' | 'unavailable';
  last_execution?: string | null;
  last_execution_result: 'passed' | 'failed' | 'error' | 'running' | 'not_run';
  last_execution_detail?: string | null;
}

export interface CommandCenterOverviewResponse {
  summary: CommandCenterSummary;
  organizations: OrganizationSummary[];
  recent_activity: RecentAgentActivityItem[];
  agent_health: AgentHealthItem[];
  model_providers: ModelProviderItem[];
  tools: EngineeringToolItem[];
  refreshed_at: string;
}
