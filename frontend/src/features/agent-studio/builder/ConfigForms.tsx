import type { ReactNode } from 'react';
import { CheckCircle2, Lock, XCircle } from 'lucide-react';
import { CheckOption, Field, Input, NumberInput, Select, Textarea } from '@/components/ui/form';
import { InfoTip } from '@/components/ui/tooltip';
import {
  APPROVER_ROLES,
  EVIDENCE_ARTIFACTS,
  MODEL_OPTIONS,
  PERMISSIONS,
  POLICIES,
  ROLE_META,
  ROLE_PERMISSIONS,
  TOOLS,
  getTool,
} from '../workflow/catalog';
import {
  CONDITION_OPERATORS,
  type AgentConfig,
  type ApprovalConfig,
  type ConditionConfig,
  type ConditionOperator,
  type EvidenceConfig,
  type McpConfig,
  type PolicyConfig,
  type ToolConfig,
} from '../workflow/types';
import { checkJsonSchema } from '../workflow/validation';

const toggle = (list: string[], item: string, on: boolean) =>
  on ? (list.includes(item) ? list : [...list, item]) : list.filter((x) => x !== item);

export function Section({ title, info, children }: { title: string; info?: ReactNode; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-1">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{title}</h3>
        {info ? <InfoTip label={title}>{info}</InfoTip> : null}
      </div>
      {children}
    </section>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <p className="rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground">{children}</p>;
}

// ── Agent ────────────────────────────────────────────────────────────────────
export function AgentForm({ config, onChange }: { config: AgentConfig; onChange: (config: AgentConfig) => void }) {
  const set = <K extends keyof AgentConfig>(key: K, value: AgentConfig[K]) => onChange({ ...config, [key]: value });
  const role = ROLE_META[config.role];
  const allowedPermissions = PERMISSIONS.filter((p) => ROLE_PERMISSIONS[config.role].includes(p.id));
  const roleTools = TOOLS.filter((t) => t.roles.includes(config.role));
  const foreignTools = config.tools.filter((id) => !roleTools.some((t) => t.id === id));

  return (
    <div className="space-y-6">
      <Section title="Responsibility">
        <Field label="Agent role" info="The role fixes which tools and permissions this agent can ever be granted.">
          {(id) => <Input id={id} value={role.label} readOnly disabled />}
        </Field>
        <Field label="Responsibility" hint="What this agent is accountable for in the workflow.">
          {(id) => (
            <Textarea id={id} rows={3} maxLength={2000} value={config.responsibility} onChange={(e) => set('responsibility', e.target.value)} />
          )}
        </Field>
      </Section>

      <Section title="Model" info="Models are referenced by ID. Credentials and provider access are managed by the AgnoGuard backend.">
        <Field label="Model" hint={MODEL_OPTIONS.find((m) => m.id === config.model.modelId)?.hint}>
          {(id) => (
            <Select id={id} value={config.model.modelId} onChange={(e) => set('model', { ...config.model, modelId: e.target.value })}>
              {MODEL_OPTIONS.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Temperature" info="0 = deterministic, 1 = more varied. Assessments usually use 0–0.3.">
            {(id) => (
              <NumberInput
                id={id}
                value={config.model.temperature}
                min={0}
                max={1}
                step={0.1}
                onChange={(v) => set('model', { ...config.model, temperature: v })}
              />
            )}
          </Field>
          <Field label="Max output tokens">
            {(id) => (
              <NumberInput
                id={id}
                value={config.model.maxOutputTokens}
                min={256}
                max={32000}
                step={256}
                onChange={(v) => set('model', { ...config.model, maxOutputTokens: v })}
              />
            )}
          </Field>
        </div>
        <Note>No API keys are stored in workflows or in the browser.</Note>
      </Section>

      <Section title="Available tools" info={`Only tools approved for ${role.label}s are listed. Tools run through the AgnoGuard adapter framework, never from the browser.`}>
        <div className="space-y-1.5">
          {roleTools.map((tool) => (
            <CheckOption
              key={tool.id}
              checked={config.tools.includes(tool.id)}
              onChange={(on) => set('tools', toggle(config.tools, tool.id, on))}
              label={tool.label}
              description={tool.summary}
            />
          ))}
          {foreignTools.map((id) => (
            <CheckOption
              key={id}
              checked
              onChange={(on) => set('tools', toggle(config.tools, id, on))}
              label={<span className="text-danger">{getTool(id)?.label ?? id}</span>}
              description="Not permitted for this role — uncheck to remove."
            />
          ))}
        </div>
      </Section>

      <Section
        title="Permissions"
        info="Scoped permissions the backend will enforce. Permissions outside this role are not offered, and sensitive ones require an upstream Approval gate."
      >
        <div className="space-y-1.5">
          {allowedPermissions.map((p) => (
            <CheckOption
              key={p.id}
              checked={config.permissions.includes(p.id)}
              onChange={(on) => set('permissions', toggle(config.permissions, p.id, on))}
              label={
                <>
                  {p.label}
                  <code className="font-mono text-[10px] text-muted-foreground">{p.id}</code>
                  {p.sensitive && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-warning/10 px-1 text-[10px] font-medium text-warning">
                      <Lock className="h-2.5 w-2.5" aria-hidden /> Sensitive
                    </span>
                  )}
                </>
              }
              description={p.sensitive ? `${p.description} Requires an Approval gate before this agent.` : p.description}
            />
          ))}
          {config.permissions
            .filter((id) => !allowedPermissions.some((p) => p.id === id))
            .map((id) => (
              <CheckOption
                key={id}
                checked
                onChange={(on) => set('permissions', toggle(config.permissions, id, on))}
                label={<span className="font-mono text-danger">{id}</span>}
                description="Exceeds this role's allowlist — uncheck to remove."
              />
            ))}
        </div>
      </Section>

      <Section title="Input / output schema" info="JSON Schemas describing the data this agent accepts and produces. The orchestrator validates handoffs against them.">
        <SchemaField label="Input schema" value={config.inputSchema} onChange={(v) => set('inputSchema', v)} />
        <SchemaField label="Output schema" value={config.outputSchema} onChange={(v) => set('outputSchema', v)} />
      </Section>

      <Section title="Execution limits" info="Hard limits applied by the orchestrator. They bound cost and prevent runaway agents.">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Timeout">
            {(id) => <NumberInput id={id} value={config.timeoutSeconds} min={10} max={3600} suffix="sec" onChange={(v) => set('timeoutSeconds', v)} />}
          </Field>
          <Field label="Max retries">
            {(id) => <NumberInput id={id} value={config.maxRetries} min={0} max={5} onChange={(v) => set('maxRetries', v)} />}
          </Field>
          <Field label="Max tool calls" className="col-span-2">
            {(id) => <NumberInput id={id} value={config.maxToolCalls} min={1} max={200} onChange={(v) => set('maxToolCalls', v)} />}
          </Field>
        </div>
      </Section>
    </div>
  );
}

function SchemaField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const error = checkJsonSchema(value);
  return (
    <Field label={label} error={error ? `Schema ${error}` : null}>
      {(id) => (
        <div className="space-y-1">
          <Textarea
            id={id}
            rows={6}
            spellCheck={false}
            maxLength={20000}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            aria-invalid={!!error}
            className="font-mono text-xs leading-relaxed"
          />
          {!error && (
            <span className="inline-flex items-center gap-1 text-xs text-success">
              <CheckCircle2 className="h-3 w-3" aria-hidden /> Valid JSON Schema object
            </span>
          )}
        </div>
      )}
    </Field>
  );
}

// ── Tool ─────────────────────────────────────────────────────────────────────
export function ToolForm({ config, onChange }: { config: ToolConfig; onChange: (config: ToolConfig) => void }) {
  const tool = getTool(config.toolId);
  return (
    <div className="space-y-6">
      <Section title="Tool">
        <Field label="Tool adapter" info="Adapters are registered in the AgnoGuard adapter framework.">
          {(id) => (
            <Select id={id} value={config.toolId} onChange={(e) => onChange({ ...config, toolId: e.target.value })}>
              {!tool && <option value={config.toolId}>Unknown: {config.toolId}</option>}
              {TOOLS.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {tool && (
          <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-2 text-xs">
            <dt className="text-muted-foreground">Integration type</dt>
            <dd>{tool.integrationType}</dd>
            <dt className="text-muted-foreground">Capabilities</dt>
            <dd className="flex flex-wrap gap-1">
              {tool.capabilities.map((c) => (
                <code key={c} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                  {c}
                </code>
              ))}
            </dd>
            <dt className="text-muted-foreground">Usable by</dt>
            <dd>{tool.roles.map((r) => ROLE_META[r].label).join(', ')}</dd>
          </dl>
        )}
      </Section>
      <Section title="Permission requirements">
        <CheckOption
          checked={config.requiresApproval}
          onChange={(requiresApproval) => onChange({ ...config, requiresApproval })}
          label="Require approval before running"
          description="The workflow must place an Approval gate before this tool."
        />
        <Note>Tools execute on AgnoGuard infrastructure through the adapter framework. The browser never runs tools or commands.</Note>
      </Section>
    </div>
  );
}

// ── MCP ──────────────────────────────────────────────────────────────────────
export function McpForm({ config, onChange }: { config: McpConfig; onChange: (config: McpConfig) => void }) {
  return (
    <div className="space-y-6">
      <Note>
        MCP (Model Context Protocol) is an integration protocol, not an agent. This node gives the upstream agent access to
        specific capabilities of an MCP server registered under Integrations. Nothing is granted by default.
      </Note>
      <Section title="Server">
        <Field label="Server identifier" hint="The ID of a registered MCP server, e.g. issue-tracker." >
          {(id) => (
            <Input
              id={id}
              value={config.serverId}
              maxLength={64}
              placeholder="issue-tracker"
              onChange={(e) => onChange({ ...config, serverId: e.target.value.trim() })}
            />
          )}
        </Field>
        <Field label="Transport">
          {(id) => (
            <Select id={id} value={config.transport} onChange={(e) => onChange({ ...config, transport: e.target.value as McpConfig['transport'] })}>
              <option value="http">HTTP (streamable)</option>
              <option value="stdio">stdio (backend-hosted)</option>
            </Select>
          )}
        </Field>
      </Section>
      <Section title="Allowed capabilities" info="Explicit allowlist of MCP tools/resources the agent may use. One per line.">
        <Field label="Capabilities" hint="Example: issues.read">
          {(id) => (
            <Textarea
              id={id}
              rows={4}
              className="font-mono text-xs"
              spellCheck={false}
              value={config.allowedCapabilities.join('\n')}
              onChange={(e) =>
                onChange({
                  ...config,
                  allowedCapabilities: e.target.value
                    .split('\n')
                    .map((s) => s.trim())
                    .filter(Boolean)
                    .slice(0, 50),
                })
              }
            />
          )}
        </Field>
      </Section>
    </div>
  );
}

// ── Condition ────────────────────────────────────────────────────────────────
const OPERATOR_LABELS: Record<ConditionOperator, string> = {
  equals: 'equals',
  not_equals: 'does not equal',
  greater_than: 'is greater than',
  less_than: 'is less than',
  contains: 'contains',
};

export function ConditionForm({ config, onChange }: { config: ConditionConfig; onChange: (config: ConditionConfig) => void }) {
  return (
    <div className="space-y-6">
      <Section title="Rule" info="Conditions are declarative comparisons evaluated by the orchestrator. They are data, never code.">
        <Field label="Field" hint="Dotted path in the upstream output, e.g. findings.critical">
          {(id) => <Input id={id} className="font-mono text-xs" value={config.field} maxLength={120} onChange={(e) => onChange({ ...config, field: e.target.value })} />}
        </Field>
        <Field label="Operator">
          {(id) => (
            <Select id={id} value={config.operator} onChange={(e) => onChange({ ...config, operator: e.target.value as ConditionOperator })}>
              {CONDITION_OPERATORS.map((op) => (
                <option key={op} value={op}>
                  {OPERATOR_LABELS[op]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Value">
          {(id) => <Input id={id} value={config.value} maxLength={200} onChange={(e) => onChange({ ...config, value: e.target.value })} />}
        </Field>
        <Note>
          Continue when <code className="font-mono">{config.field || '…'}</code> {OPERATOR_LABELS[config.operator]}{' '}
          <code className="font-mono">{config.value || '…'}</code>.
        </Note>
      </Section>
    </div>
  );
}

// ── Approval ─────────────────────────────────────────────────────────────────
export function ApprovalForm({ config, onChange }: { config: ApprovalConfig; onChange: (config: ApprovalConfig) => void }) {
  return (
    <div className="space-y-6">
      <Section title="Approval" info="The backend pauses the run and only resumes when a user holding the approver role approves it.">
        <Field label="Approver role">
          {(id) => (
            <Select id={id} value={config.approverRole} onChange={(e) => onChange({ ...config, approverRole: e.target.value })}>
              {APPROVER_ROLES.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Instructions for the approver" hint="Shown in the approval request.">
          {(id) => (
            <Textarea id={id} rows={3} maxLength={1000} value={config.instructions} onChange={(e) => onChange({ ...config, instructions: e.target.value })} />
          )}
        </Field>
        <Field label="Expires after" hint="If not approved in time, the step is cancelled — never auto-approved.">
          {(id) => (
            <NumberInput id={id} value={config.expiresAfterHours} min={1} max={168} suffix="hours" onChange={(v) => onChange({ ...config, expiresAfterHours: v })} />
          )}
        </Field>
      </Section>
    </div>
  );
}

// ── Evidence ─────────────────────────────────────────────────────────────────
export function EvidenceForm({ config, onChange }: { config: EvidenceConfig; onChange: (config: EvidenceConfig) => void }) {
  return (
    <div className="space-y-6">
      <Section title="Required artifacts" info="If any required artifact is missing, the Policy engine cannot issue PASS.">
        <div className="space-y-1.5">
          {EVIDENCE_ARTIFACTS.map((a) => (
            <CheckOption
              key={a.id}
              checked={config.requiredArtifacts.includes(a.id)}
              onChange={(on) => onChange({ ...config, requiredArtifacts: toggle(config.requiredArtifacts, a.id, on) })}
              label={a.label}
            />
          ))}
        </div>
      </Section>
      <Section title="Retention">
        <Field label="Retain evidence for">
          {(id) => <NumberInput id={id} value={config.retentionDays} min={1} max={3650} suffix="days" onChange={(v) => onChange({ ...config, retentionDays: v })} />}
        </Field>
      </Section>
    </div>
  );
}

// ── Policy ───────────────────────────────────────────────────────────────────
export function PolicyForm({ config, onChange }: { config: PolicyConfig; onChange: (config: PolicyConfig) => void }) {
  const policy = POLICIES.find((p) => p.id === config.policyId);
  return (
    <div className="space-y-6">
      <Section title="Policy">
        <Field label="Policy" hint={policy?.description}>
          {(id) => (
            <Select id={id} value={config.policyId} onChange={(e) => onChange({ ...config, policyId: e.target.value })}>
              {POLICIES.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </Section>
      <Section title="Verdict safeguards" info="These safeguards protect the integrity of the verdict and cannot be weakened.">
        <CheckOption
          checked
          disabled
          onChange={() => undefined}
          label={
            <>
              Missing evidence prevents PASS <Lock className="h-3 w-3 text-muted-foreground" aria-hidden />
            </>
          }
          description="Always on. A run without its required evidence ends INCONCLUSIVE or FAIL."
        />
        <Field label="When a tool fails" hint="A failed tool can never produce PASS.">
          {(id) => (
            <Select
              id={id}
              value={config.treatToolFailureAs}
              onChange={(e) => onChange({ ...config, treatToolFailureAs: e.target.value as PolicyConfig['treatToolFailureAs'] })}
            >
              <option value="inconclusive">Verdict is INCONCLUSIVE</option>
              <option value="fail">Verdict is FAIL</option>
            </Select>
          )}
        </Field>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <XCircle className="h-3.5 w-3.5" aria-hidden /> “PASS on failure” is not an available option.
        </div>
      </Section>
    </div>
  );
}
