import { useEffect, useState } from 'react';
import { Accordion, AccordionTab } from 'primereact/accordion';
import { Button as AntButton } from 'antd';
import { Save } from 'lucide-react';
import { Button as PrimeButton } from 'primereact/button';
import { StatusTag } from '@/components/antd/small';
import { Checkbox } from 'primereact/checkbox';
import { confirmDialog } from 'primereact/confirmdialog';
import { DataTable } from 'primereact/datatable';
import { Column } from 'primereact/column';
import { Dropdown } from 'primereact/dropdown';
import { InputNumber } from 'primereact/inputnumber';
import { InputSwitch } from 'primereact/inputswitch';
import { InputText } from 'primereact/inputtext';
import { InputTextarea } from 'primereact/inputtextarea';
import { Panel } from 'primereact/panel';
import { Tag } from 'primereact/tag';
import { Timeline } from 'primereact/timeline';
import { describeError } from '@/api/errors';
import {
  useAgentConfig,
  useAiSettings,
  useAgentInfo,
  useAgentRunList,
  useCommandCenterOverview,
  useCredentialRefs,
  useCustomAgentMutations,
  useAgentVersions,
  useCustomAgents,
  useRole,
  useSaveAgentConfig,
} from '@/api/queries';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { formatDuration, formatRelative } from '@/lib/utils';
import { useAppToast } from '@/state/toast';
import type { CustomAgent, CustomAgentInput } from '@/types/agent-management';
import type { AgentCategory, AgentDevelopmentStatus, AgentOrganization, AgentSummary } from '@/types/domain';
import { AgentChatBox } from './AgentChatBox';
import {
  CATEGORY_LABELS,
  developmentStatus,
  ORGANIZATION_LABELS,
  organizationOf,
  runtimeStatus,
} from './registry';

interface AgentConfigViewProps {
  agent: AgentSummary;
  onClose?: () => void;
}

export function AgentConfigView({ agent }: AgentConfigViewProps) {
  const isAdmin = useRole() === 'admin';
  const toast = useAppToast();
  const aiSettings = useAiSettings();

  const customAgents = useCustomAgents();
  const customRecord: CustomAgent | undefined = customAgents.data?.find((c) => c.id === agent.id);
  const agentInfo = useAgentInfo(agent.id);
  const globalCfg = useAgentConfig(agent.id, null, isAdmin && agent.built !== false);
  const saveCfg = useSaveAgentConfig(agent.id, null);
  const credRefs = useCredentialRefs(isAdmin);
  const overview = useCommandCenterOverview(60_000);
  const customMut = useCustomAgentMutations();
  const allVersions = useAgentVersions(agent.id); // built-in and custom
  const recentRuns = useAgentRunList({ agentId: agent.id, limit: 5 });

  // Editable state for built-in AgentConfig OR full CustomAgent
  const [enabled, setEnabled] = useState(true);
  const [provider, setProvider] = useState<string>('');
  const [model, setModel] = useState<string>('');
  const [temperature, setTemperature] = useState<number>(0.2);
  const [maxTokens, setMaxTokens] = useState<number>(2048);
  const [timeoutS, setTimeoutS] = useState<number>(120);

  // Custom agent extended fields
  const [org, setOrg] = useState<AgentOrganization>(organizationOf(agent));
  const [role, setRole] = useState('');
  const [category, setCategory] = useState<AgentCategory>(agent.category);
  const [credRef, setCredRef] = useState<string>('');
  const [purpose, setPurpose] = useState('');
  const [responsibilities, setResponsibilities] = useState('');
  const [tasks, setTasks] = useState('');
  const [outcomes, setOutcomes] = useState('');
  const [systemPrompt, setSystemPrompt] = useState('');
  const [assignedTools, setAssignedTools] = useState<string[]>([]);
  const [execScope, setExecScope] = useState<'read_only' | 'sandbox' | 'restricted'>('read_only');
  const [readAccess, setReadAccess] = useState(true);
  const [writeAccess, setWriteAccess] = useState(false);
  const [requiresApproval, setRequiresApproval] = useState(true);
  const [restrictions, setRestrictions] = useState('');
  const [inputSchemaText, setInputSchemaText] = useState('{}');
  const [outputSchemaText, setOutputSchemaText] = useState('{}');
  const [maxRetries, setMaxRetries] = useState(1);
  const [tokenBudget, setTokenBudget] = useState(8192);
  const [maxConcurrent, setMaxConcurrent] = useState(2);
  const [devStatus, setDevStatus] = useState<AgentDevelopmentStatus>(developmentStatus(agent));

  useEffect(() => {
    if (customRecord) {
      setEnabled(customRecord.enabled);
      setProvider(customRecord.provider ?? '');
      setModel(customRecord.model ?? '');
      setTemperature(customRecord.temperature);
      setMaxTokens(customRecord.max_tokens);
      setTimeoutS(customRecord.timeout_s);
      setOrg(customRecord.organization);
      setRole(customRecord.role);
      setCategory(customRecord.category);
      setCredRef(customRecord.credential_ref ?? '');
      setPurpose(customRecord.purpose);
      setResponsibilities((customRecord.responsibilities ?? []).join('\n'));
      setTasks((customRecord.tasks ?? []).join('\n'));
      setOutcomes((customRecord.expected_outcomes ?? []).join('\n'));
      setSystemPrompt(customRecord.system_prompt);
      setAssignedTools(customRecord.assigned_tools ?? []);
      setExecScope(customRecord.execution_scope);
      setReadAccess(customRecord.read_access);
      setWriteAccess(customRecord.write_access);
      setRequiresApproval(customRecord.requires_approval);
      setRestrictions((customRecord.restrictions ?? []).join('\n'));
      setInputSchemaText(JSON.stringify(customRecord.input_schema_spec ?? {}, null, 2));
      setOutputSchemaText(JSON.stringify(customRecord.output_schema_spec ?? {}, null, 2));
      setMaxRetries(customRecord.max_retries);
      setTokenBudget(customRecord.token_budget);
      setMaxConcurrent(customRecord.max_concurrent_runs);
      setDevStatus(customRecord.development_status);
    } else if (globalCfg.data) {
      const p = (globalCfg.data.parameters ?? {}) as Record<string, unknown>;
      setEnabled(globalCfg.data.enabled);
      setProvider(globalCfg.data.providerOverride ?? '');
      setModel(globalCfg.data.modelOverride ?? agent.assignedModel ?? '');
      setTemperature(globalCfg.data.temperature ?? 0.2);
      setMaxTokens(globalCfg.data.maxTokens);
      setTimeoutS(globalCfg.data.timeoutS);
      setPurpose(typeof p.purpose === 'string' ? p.purpose : (agent.summary ?? ''));
      setResponsibilities(Array.isArray(p.responsibilities) ? p.responsibilities.join('\n') : '');
      setTasks(Array.isArray(p.tasks) ? p.tasks.join('\n') : '');
      setOutcomes(Array.isArray(p.expected_outcomes) ? p.expected_outcomes.join('\n') : '');
      const defaultP =
        globalCfg.data?.defaultSystemPrompt ||
        agent.defaultSystemPrompt ||
        agent.systemPrompt ||
        agent.rule ||
        '';
      setSystemPrompt(
        typeof p.system_prompt === 'string' && p.system_prompt.trim()
          ? p.system_prompt
          : (globalCfg.data?.systemPrompt || defaultP)
      );
      setAssignedTools(Array.isArray(p.assigned_tools) ? (p.assigned_tools as string[]) : (agent.assignedTools ?? []));
      if (p.execution_scope === 'read_only' || p.execution_scope === 'sandbox' || p.execution_scope === 'restricted') {
        setExecScope(p.execution_scope);
      }
      if (typeof p.read_access === 'boolean') setReadAccess(p.read_access);
      if (typeof p.write_access === 'boolean') setWriteAccess(p.write_access);
      if (typeof p.requires_approval === 'boolean') setRequiresApproval(p.requires_approval);
      setRestrictions(Array.isArray(p.restrictions) ? p.restrictions.join('\n') : (agent.rule ?? ''));
      if (p.input_schema_spec) setInputSchemaText(JSON.stringify(p.input_schema_spec, null, 2));
      if (p.output_schema_spec) setOutputSchemaText(JSON.stringify(p.output_schema_spec, null, 2));
      if (typeof p.max_retries === 'number') setMaxRetries(p.max_retries);
      if (typeof p.token_budget === 'number') setTokenBudget(p.token_budget);
      if (typeof p.max_concurrent_runs === 'number') setMaxConcurrent(p.max_concurrent_runs);
    }
  }, [agent.id, customRecord, globalCfg.data]);

  const availableTools = Array.from(
    new Set(['filesystem_tool', ...(overview.data?.tools.map((t) => t.tool_key) ?? [])]),
  );

  const handleSave = async () => {
    try {
      if (customRecord) {
        const inpSchema = JSON.parse(inputSchemaText || '{}');
        const outSchema = JSON.parse(outputSchemaText || '{}');
        const payload: CustomAgentInput = {
          name: customRecord.name,
          description: customRecord.description,
          organization: org,
          role,
          category,
          provider: (provider || null) as CustomAgentInput['provider'],
          model: model.trim() || null,
          temperature,
          max_tokens: maxTokens,
          credential_ref: credRef || null,
          purpose,
          responsibilities: responsibilities.split('\n').map((s) => s.trim()).filter(Boolean),
          tasks: tasks.split('\n').map((s) => s.trim()).filter(Boolean),
          expected_outcomes: outcomes.split('\n').map((s) => s.trim()).filter(Boolean),
          system_prompt: systemPrompt,
          assigned_tools: assignedTools,
          execution_scope: execScope,
          read_access: readAccess,
          write_access: writeAccess,
          restrictions: restrictions.split('\n').map((s) => s.trim()).filter(Boolean),
          requires_approval: requiresApproval,
          input_schema_spec: inpSchema,
          output_schema_spec: outSchema,
          timeout_s: timeoutS,
          max_retries: maxRetries,
          token_budget: tokenBudget,
          max_concurrent_runs: maxConcurrent,
          context_config: customRecord.context_config,
          workflow_assignments: customRecord.workflow_assignments,
          development_status: devStatus,
          enabled,
          published: customRecord.published,
          change_note: 'Updated in Agent Configuration',
        };
        await customMut.update.mutateAsync({ id: customRecord.id, input: payload });
      } else {
        const inpSchema = inputSchemaText.trim() ? JSON.parse(inputSchemaText) : {};
        const outSchema = outputSchemaText.trim() ? JSON.parse(outputSchemaText) : {};
        await saveCfg.mutateAsync({
          enabled,
          providerOverride: provider === 'anthropic' || provider === 'openrouter' || provider === 'ollama' ? provider : null,
          modelOverride: model.trim() || null,
          temperature,
          maxTokens,
          timeoutS,
          parameters: {
            ...(globalCfg.data?.parameters ?? {}),
            purpose,
            responsibilities: responsibilities.split('\n').map((s) => s.trim()).filter(Boolean),
            tasks: tasks.split('\n').map((s) => s.trim()).filter(Boolean),
            expected_outcomes: outcomes.split('\n').map((s) => s.trim()).filter(Boolean),
            system_prompt: systemPrompt,
            assigned_tools: assignedTools,
            execution_scope: execScope,
            read_access: readAccess,
            write_access: writeAccess,
            requires_approval: requiresApproval,
            restrictions: restrictions.split('\n').map((s) => s.trim()).filter(Boolean),
            input_schema_spec: inpSchema,
            output_schema_spec: outSchema,
            max_retries: maxRetries,
            token_budget: tokenBudget,
            max_concurrent_runs: maxConcurrent,
          },
        });
      }
      toast.success('Configuration saved', agent.name);
    } catch (e) {
      toast.error('Save failed', describeError(e).message);
    }
  };

  const confirmToggle = (next: boolean) => {
    if (!next && agent.critical) {
      confirmDialog({
        message: `Disable critical agent "${agent.name}"? Active workflows may block this change.`,
        header: 'Confirm Disable',
        icon: 'pi pi-exclamation-triangle',
        accept: () => setEnabled(false),
      });
      return;
    }
    setEnabled(next);
  };

  const saving = saveCfg.isPending || customMut.update.isPending;
  const saveErr = saveCfg.error || customMut.update.error;

  return (
    <div className="space-y-4">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/30 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <StatusTag status={devStatus} label={devStatus} />
          <StatusTag status={enabled ? 'enabled' : 'disabled'} label={runtimeStatus(agent)} />
          {agent.critical && <StatusTag status="critical" label="Critical" />}
        </div>
        <div className="flex items-center gap-2">
          {isAdmin && agent.built !== false && (
            <AntButton
              type="primary"
              size="small"
              icon={<Save className="h-3.5 w-3.5" />}
              loading={saving}
              onClick={() => void handleSave()}
            >
              Save Configuration
            </AntButton>
          )}
        </div>
      </div>

      {saveErr && (
        <Notice tone="danger" title={describeError(saveErr).title}>
          {describeError(saveErr).message}
        </Notice>
      )}

      {globalCfg.isPending && isAdmin && agent.built !== false && <Skeleton className="h-24 w-full" />}
      {globalCfg.isError && <ErrorState error={globalCfg.error} compact />}

      {(devStatus === 'PLANNED' || devStatus === 'IN_DEVELOPMENT') && (
        <Panel header="Development Progress" className="text-xs">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <div className="font-medium text-muted-foreground">Lifecycle Status</div>
              <div className="mt-1">
                <Tag value={devStatus} severity={devStatus === 'PLANNED' ? 'secondary' : 'info'} />
              </div>
            </div>
            <div>
              <div className="font-medium text-muted-foreground">Implementation Progress</div>
              <div className="mt-1 font-medium">Not reported</div>
            </div>
            <div>
              <div className="font-medium text-muted-foreground">Assigned Organization</div>
              <div className="mt-1 font-medium">{ORGANIZATION_LABELS[organizationOf(agent)]}</div>
            </div>
            <div>
              <div className="font-medium text-muted-foreground">Testing Status</div>
              <div className="mt-1 font-medium">Not started</div>
            </div>
            <div className="sm:col-span-2">
              <div className="font-medium text-muted-foreground">Dependencies / Missing Integrations</div>
              <div className="mt-1 text-foreground">
                {agent.lastEvent
                  ? agent.lastEvent
                  : devStatus === 'PLANNED'
                    ? 'Awaiting backend implementation and tool integration.'
                    : 'In active development.'}
              </div>
            </div>
            {agent.summary && (
              <div className="sm:col-span-2">
                <div className="font-medium text-muted-foreground">Notes</div>
                <div className="mt-1 text-foreground">{agent.summary}</div>
              </div>
            )}
          </div>
        </Panel>
      )}

      <AgentChatBox agent={agent} />

      <Accordion multiple activeIndex={[0, 2, 4]}>
        {/* 1. Agent Identity */}
        <AccordionTab header="1. Agent Identity">
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Name</label>
              <InputText value={agent.name} disabled className="w-full p-inputtext-sm" />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Identifier</label>
              <InputText value={agent.id} disabled className="w-full p-inputtext-sm font-mono" />
            </div>
            <div className="sm:col-span-2 flex items-center justify-between gap-4 rounded-md border bg-muted/30 p-3">
              <div>
                <div className="font-medium text-foreground">Runtime Enabled</div>
                <div className="text-[11px] text-muted-foreground">
                  Allow this agent to be selected and executed during assessments.
                </div>
              </div>
              <InputSwitch
                checked={enabled}
                disabled={!isAdmin || agent.built === false}
                onChange={(e) => confirmToggle(e.value)}
              />
            </div>
          </div>
        </AccordionTab>

        {/* 2. Organization and Role */}
        <AccordionTab header="2. Organization and Role">
          <div className="grid gap-3 text-xs sm:grid-cols-3">
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Organization</label>
              <Dropdown
                value={org}
                options={Object.entries(ORGANIZATION_LABELS).map(([v, l]) => ({ label: l, value: v }))}
                onChange={(e) => setOrg(e.value)}
                disabled={!customRecord || !isAdmin}
                className="w-full text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Category</label>
              <Dropdown
                value={category}
                options={Object.entries(CATEGORY_LABELS).map(([v, l]) => ({ label: l, value: v }))}
                onChange={(e) => setCategory(e.value)}
                disabled={!customRecord || !isAdmin}
                className="w-full text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Role</label>
              <InputText
                value={role || CATEGORY_LABELS[agent.category]}
                onChange={(e) => setRole(e.target.value)}
                disabled={!customRecord || !isAdmin}
                className="w-full p-inputtext-sm"
              />
            </div>
          </div>
        </AccordionTab>

        {/* 3. Provider and Model */}
        <AccordionTab header="3. Provider and Model">
          {!agent.usesAi ? (
            <div className="rounded-md border bg-muted/30 p-3 text-xs text-muted-foreground">
              This agent runs on <strong className="text-foreground">deterministic fixed rules</strong> and does not require an AI model or provider.
            </div>
          ) : (
            <div className="grid gap-3 text-xs sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Provider</label>
                <Dropdown
                  value={provider}
                  options={[
                    { label: `System Default${aiSettings.data ? ` (${aiSettings.data.provider})` : ''}`, value: '' },
                    ...(aiSettings.data?.providers ?? []).map((p) => ({ label: p.label, value: p.id })),
                  ]}
                  onChange={(e) => setProvider(e.value)}
                  disabled={!isAdmin}
                  className="w-full text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Model</label>
                <InputText
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  placeholder="System or agent default"
                  disabled={!isAdmin}
                  className="w-full p-inputtext-sm font-mono"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Temperature</label>
                <InputNumber
                  value={temperature}
                  onValueChange={(e) => setTemperature(e.value ?? 0.2)}
                  min={0}
                  max={2}
                  step={0.1}
                  minFractionDigits={1}
                  disabled={!isAdmin}
                  className="w-full"
                  inputClassName="p-inputtext-sm w-full"
                />
                <div className="mt-1 text-[11px] text-muted-foreground">0.0 = consistent, 1.0 = creative</div>
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Max Tokens</label>
                <InputNumber
                  value={maxTokens}
                  onValueChange={(e) => setMaxTokens(e.value ?? 2048)}
                  min={256}
                  max={8192}
                  disabled={!isAdmin}
                  className="w-full"
                  inputClassName="p-inputtext-sm w-full"
                />
                <div className="mt-1 text-[11px] text-muted-foreground">Maximum response length</div>
              </div>
            {customRecord && (
              <div className="sm:col-span-2">
                <label className="mb-1 block font-medium text-muted-foreground">Credential Reference</label>
                <Dropdown
                  value={credRef}
                  options={[{ label: 'System Default', value: '' }, ...(credRefs.data ?? []).map((c) => ({ label: c.ref, value: c.ref }))]}
                  onChange={(e) => setCredRef(e.value)}
                  disabled={!isAdmin}
                  className="w-full text-xs"
                />
              </div>
            )}
          </div>
          )}
        </AccordionTab>

        {/* 4. Work Definition */}
        <AccordionTab header="4. Work Definition">
          <div className="space-y-3 text-xs">
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Purpose</label>
              <InputTextarea
                value={purpose}
                onChange={(e) => setPurpose(e.target.value)}
                rows={2}
                disabled={!isAdmin}
                className="w-full text-xs"
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Responsibilities</label>
                <InputTextarea value={responsibilities} onChange={(e) => setResponsibilities(e.target.value)} rows={3} disabled={!isAdmin} className="w-full text-xs" />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Tasks</label>
                <InputTextarea value={tasks} onChange={(e) => setTasks(e.target.value)} rows={3} disabled={!isAdmin} className="w-full text-xs" />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Expected Outcomes</label>
                <InputTextarea value={outcomes} onChange={(e) => setOutcomes(e.target.value)} rows={3} disabled={!isAdmin} className="w-full text-xs" />
              </div>
            </div>
          </div>
        </AccordionTab>

        {/* 5. System Prompt */}
        <AccordionTab header="5. System Prompt">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs text-muted-foreground">
                Active System Prompt sent to LLM for this agent
              </span>
              {(globalCfg.data?.defaultSystemPrompt || agent.defaultSystemPrompt) && (
                <PrimeButton
                  label="Reset to Default"
                  icon="pi pi-refresh"
                  size="small"
                  text
                  className="text-xs"
                  onClick={() =>
                    setSystemPrompt(
                      globalCfg.data?.defaultSystemPrompt || agent.defaultSystemPrompt || agent.rule || ''
                    )
                  }
                />
              )}
            </div>
            <InputTextarea
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              rows={8}
              disabled={!isAdmin}
              placeholder="Enter system prompt / instructions for this agent..."
              className="w-full font-mono text-xs"
            />
          </div>
        </AccordionTab>

        {/* 6. Tool Assignment */}
        <AccordionTab header="6. Tool Assignment">
          <div className="grid gap-2 text-xs sm:grid-cols-3">
            {availableTools.map((toolKey) => {
              const checked = assignedTools.includes(toolKey);
              return (
                <label key={toolKey} className="flex items-center gap-2 rounded border p-2">
                  <Checkbox
                    checked={checked}
                    disabled={!isAdmin}
                    onChange={(e) =>
                      setAssignedTools((prev) => (e.checked ? [...prev, toolKey] : prev.filter((t) => t !== toolKey)))
                    }
                  />
                  <span className="font-mono">{toolKey}</span>
                </label>
              );
            })}
          </div>
        </AccordionTab>

        {/* 7. Permissions */}
        <AccordionTab header="7. Permissions">
          <div className="space-y-3 text-xs">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-muted-foreground">Execution Scope</label>
                <Dropdown
                  value={execScope}
                  options={[
                    { label: 'Read-Only', value: 'read_only' },
                    { label: 'Isolated Sandbox', value: 'sandbox' },
                    { label: 'Restricted', value: 'restricted' },
                  ]}
                  onChange={(e) => setExecScope(e.value)}
                  disabled={!isAdmin}
                  className="w-full text-xs"
                />
              </div>
              <div className="space-y-2 pt-2">
                <div className="flex items-center justify-between">
                  <span>Read Access</span>
                  <InputSwitch checked={readAccess} disabled={!isAdmin} onChange={(e) => setReadAccess(e.value)} />
                </div>
                <div className="flex items-center justify-between">
                  <span>Write Access</span>
                  <InputSwitch checked={writeAccess} disabled={!isAdmin} onChange={(e) => setWriteAccess(e.value)} />
                </div>
                <div className="flex items-center justify-between">
                  <span>Requires Approval</span>
                  <InputSwitch checked={requiresApproval} disabled={!isAdmin} onChange={(e) => setRequiresApproval(e.value)} />
                </div>
              </div>
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Rule / Restrictions</label>
              <InputTextarea
                value={restrictions}
                onChange={(e) => setRestrictions(e.target.value)}
                rows={2}
                disabled={!isAdmin}
                className="w-full text-xs"
              />
            </div>
          </div>
        </AccordionTab>

        {/* 8. Input / Output Schema */}
        <AccordionTab header="8. Input / Output Schema">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted-foreground">Input Schema (JSON)</label>
              <InputTextarea value={inputSchemaText} onChange={(e) => setInputSchemaText(e.target.value)} rows={6} disabled={!isAdmin} className="w-full font-mono text-xs" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted-foreground">Output Schema (JSON)</label>
              <InputTextarea value={outputSchemaText} onChange={(e) => setOutputSchemaText(e.target.value)} rows={6} disabled={!isAdmin} className="w-full font-mono text-xs" />
            </div>
          </div>
          {!customRecord && agentInfo.data?.inputSchema && (
            <pre className="mt-2 max-h-40 overflow-auto rounded border bg-muted/20 p-2 font-mono text-[11px]">
              {JSON.stringify(agentInfo.data.inputSchema, null, 2)}
            </pre>
          )}
        </AccordionTab>

        {/* 9. Execution Parameters */}
        <AccordionTab header="9. Execution Parameters">
          <div className="grid gap-3 text-xs sm:grid-cols-4">
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Timeout (s)</label>
              <InputNumber value={timeoutS} onValueChange={(e) => setTimeoutS(e.value ?? 120)} min={10} max={900} disabled={!isAdmin} className="w-full" inputClassName="p-inputtext-sm w-full" />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Max Retries</label>
              <InputNumber value={maxRetries} onValueChange={(e) => setMaxRetries(e.value ?? 1)} min={0} max={5} disabled={!isAdmin} className="w-full" inputClassName="p-inputtext-sm w-full" />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Token Budget</label>
              <InputNumber value={tokenBudget} onValueChange={(e) => setTokenBudget(e.value ?? 8192)} min={256} max={100000} disabled={!isAdmin} className="w-full" inputClassName="p-inputtext-sm w-full" />
            </div>
            <div>
              <label className="mb-1 block font-medium text-muted-foreground">Max Concurrent</label>
              <InputNumber value={maxConcurrent} onValueChange={(e) => setMaxConcurrent(e.value ?? 2)} min={1} max={10} disabled={!isAdmin} className="w-full" inputClassName="p-inputtext-sm w-full" />
            </div>
          </div>
        </AccordionTab>

        {/* 10. Version History */}
        <AccordionTab header="10. Version History">
          {(allVersions.data?.length ?? 0) > 0 ? (
            <Timeline
              value={allVersions.data}
              content={(v) => (
                <div className="flex items-center justify-between gap-2 pb-2 text-xs">
                  <div>
                    <Tag value={`v${v.version}`} severity="info" />{' '}
                    <span>{v.changeNote || 'Snapshot'}</span>
                    <span className="ml-2 font-mono text-muted-foreground">prompt {v.promptVersion}</span>
                    <span className="ml-2 text-muted-foreground">{v.createdAt ? formatRelative(v.createdAt) : ''}</span>
                  </div>
                  {isAdmin && customRecord && (
                    <PrimeButton
                      label="Rollback"
                      icon="pi pi-history"
                      size="small"
                      outlined
                      onClick={() =>
                        confirmDialog({
                          message: `Rollback "${agent.name}" to v${v.version}?`,
                          header: 'Confirm Rollback',
                          accept: () => void customMut.rollback.mutateAsync({ id: customRecord.id, version: v.version }),
                        })
                      }
                    />
                  )}
                </div>
              )}
            />
          ) : (
            <DataTable value={[]} emptyMessage="No version snapshots recorded." size="small">
              <Column field="version" header="Version" />
              <Column field="change_note" header="Note" />
            </DataTable>
          )}
        </AccordionTab>

        {/* 11. Recent Executions & Errors */}
        <AccordionTab header="11. Recent Executions & Errors">
          {recentRuns.isPending ? (
            <Skeleton className="h-20 w-full" />
          ) : recentRuns.isError ? (
            <ErrorState error={recentRuns.error} compact />
          ) : (
            <DataTable
              value={recentRuns.data?.items ?? []}
              dataKey="id"
              size="small"
              emptyMessage="No recent executions recorded."
              className="text-xs"
            >
              <Column
                header="Status"
                body={(r) => (
                  <Tag
                    value={r.status}
                    severity={r.status === 'failed' ? 'danger' : r.status === 'completed' ? 'success' : 'info'}
                    className="text-[10px]"
                  />
                )}
              />
              <Column
                header="When"
                body={(r) => (r.startedAt ? formatRelative(r.startedAt) : '—')}
              />
              <Column
                header="Duration"
                body={(r) => (r.durationMs != null ? formatDuration(r.durationMs) : '—')}
              />
              <Column
                header="Summary / Error"
                body={(r) => (
                  <span className={r.error ? 'text-red-600' : 'text-muted-foreground'}>
                    {r.error || r.summary || '—'}
                  </span>
                )}
              />
            </DataTable>
          )}
        </AccordionTab>
      </Accordion>
    </div>
  );
}
