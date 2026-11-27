import { useState } from 'react';
import { Descriptions, Steps, Switch, Tag, Timeline } from 'antd';
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  History,
  Loader2,
  Play,
  RotateCcw,
  Save,
  Send,
  Sparkles,
} from 'lucide-react';
import { describeError } from '@/api/errors';
import {
  useAgentTemplates,
  useCommandCenterOverview,
  useCredentialRefs,
  useCustomAgentMutations,
  useCustomAgents,
  useCustomAgentVersions,
  useProducts,
  useRole,
} from '@/api/queries';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardBody, CardHeader } from '@/components/ui/card';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select, Textarea } from '@/components/ui/form';
import { formatRelative } from '@/lib/utils';
import type { AgentTemplate, CustomAgent, CustomAgentInput, PlaygroundRunResult } from '@/types/agent-management';
import type { AgentCategory, AgentDevelopmentStatus, AgentOrganization } from '@/types/domain';

const STEPS = [
  '1. Basic Info',
  '2. Provider & Model',
  '3. Work Definition',
  '4. System Prompt',
  '5. Tool Assignment',
  '6. Permissions',
  '7. I/O Schemas',
  '8. Execution Settings',
  '9. Test Playground',
  '10. Review & Publish',
] as const;

const DEFAULT_INPUT: CustomAgentInput = {
  name: '',
  description: '',
  organization: 'qa',
  role: '',
  category: 'testing',
  provider: 'openrouter',
  model: '',
  temperature: 0.2,
  max_tokens: 2048,
  credential_ref: 'AGNOGUARD_AI_API_KEY',
  purpose: '',
  responsibilities: [],
  tasks: [],
  expected_outcomes: [],
  system_prompt: '',
  assigned_tools: ['filesystem_tool'],
  execution_scope: 'read_only',
  read_access: true,
  write_access: false,
  restrictions: ['Advisory only. Never alters release verdicts.'],
  requires_approval: true,
  input_schema_spec: { type: 'object', properties: { prompt: { type: 'string' } } },
  output_schema_spec: { type: 'object', properties: { response: { type: 'string' } } },
  timeout_s: 120,
  max_retries: 1,
  token_budget: 8192,
  max_concurrent_runs: 2,
  context_config: { include_product_snapshot: true, include_findings: true },
  workflow_assignments: { workflows: [], dependencies: [], triggers: ['manual'] },
  development_status: 'IN_DEVELOPMENT',
  enabled: false,
  published: false,
  change_note: '',
};

const toLines = (arr: string[]) => arr.join('\n');
const fromLines = (val: string) =>
  val
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);

export function CreateAgentWizard({ initialAgent }: { initialAgent?: CustomAgent | null } = {}) {
  const isAdmin = useRole() === 'admin';
  const templates = useAgentTemplates();
  const customAgents = useCustomAgents();
  const credRefs = useCredentialRefs(isAdmin);
  const overview = useCommandCenterOverview(60_000);
  const products = useProducts();
  const mutations = useCustomAgentMutations();

  const [editingId, setEditingId] = useState<string | null>(initialAgent?.id ?? null);
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<CustomAgentInput>(() => (initialAgent ? { ...DEFAULT_INPUT, ...initialAgent } : DEFAULT_INPUT));
  const [inputSchemaText, setInputSchemaText] = useState(() => JSON.stringify(form.input_schema_spec, null, 2));
  const [outputSchemaText, setOutputSchemaText] = useState(() => JSON.stringify(form.output_schema_spec, null, 2));
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const [promptPreview, setPromptPreview] = useState(false);

  const [pgPrompt, setPgPrompt] = useState('Analyze the target configuration and summarize findings.');
  const [pgProductId, setPgProductId] = useState<string>('');
  const [pgResult, setPgResult] = useState<PlaygroundRunResult | null>(null);

  const versions = useCustomAgentVersions(editingId);

  const availableTools = Array.from(
    new Set([
      'filesystem_tool',
      ...(overview.data?.tools.map((t) => t.tool_key) ?? []),
    ]),
  );

  const applyTemplate = (tpl: AgentTemplate) => {
    setEditingId(null);
    setForm({
      ...DEFAULT_INPUT,
      name: tpl.name,
      description: tpl.description,
      organization: tpl.organization,
      role: tpl.role,
      category: tpl.category,
      purpose: tpl.purpose,
      responsibilities: tpl.responsibilities,
      tasks: tpl.tasks,
      expected_outcomes: tpl.expected_outcomes,
      system_prompt: tpl.system_prompt,
      assigned_tools: tpl.assigned_tools,
      execution_scope: tpl.execution_scope,
      read_access: tpl.read_access,
      write_access: tpl.write_access,
      requires_approval: tpl.requires_approval,
      template_id: tpl.id,
      change_note: `Created from template ${tpl.name}`,
    });
    setPgResult(null);
  };

  const loadExisting = (ag: CustomAgent) => {
    setEditingId(ag.id);
    setForm({ ...DEFAULT_INPUT, ...ag, change_note: '' });
    setInputSchemaText(JSON.stringify(ag.input_schema_spec ?? {}, null, 2));
    setOutputSchemaText(JSON.stringify(ag.output_schema_spec ?? {}, null, 2));
    setPgResult(null);
  };

  const parseSchemas = (): CustomAgentInput | null => {
    try {
      const inp = JSON.parse(inputSchemaText || '{}');
      const out = JSON.parse(outputSchemaText || '{}');
      setSchemaError(null);
      return { ...form, input_schema_spec: inp, output_schema_spec: out };
    } catch (e) {
      setSchemaError(e instanceof Error ? e.message : 'Invalid JSON schema');
      return null;
    }
  };

  const handleSave = async () => {
    const payload = parseSchemas();
    if (!payload) return;
    if (editingId) {
      const updated = await mutations.update.mutateAsync({ id: editingId, input: payload });
      setEditingId(updated.id);
    } else {
      const created = await mutations.create.mutateAsync(payload);
      setEditingId(created.id);
    }
  };

  const handlePublish = async () => {
    const payload = parseSchemas();
    if (!payload) return;
    let id = editingId;
    if (!id) {
      const created = await mutations.create.mutateAsync(payload);
      id = created.id;
      setEditingId(id);
    } else {
      await mutations.update.mutateAsync({ id, input: payload });
    }
    const pub = await mutations.publish.mutateAsync(id);
    setForm((f) => ({ ...f, enabled: pub.enabled, published: pub.published, development_status: pub.development_status }));
  };

  const handlePlayground = async () => {
    if (!editingId) {
      const payload = parseSchemas();
      if (!payload) return;
      const created = await mutations.create.mutateAsync(payload);
      setEditingId(created.id);
      const res = await mutations.playground.mutateAsync({
        id: created.id,
        prompt: pgPrompt,
        product_id: pgProductId || null,
      });
      setPgResult(res);
      return;
    }
    const res = await mutations.playground.mutateAsync({
      id: editingId,
      prompt: pgPrompt,
      product_id: pgProductId || null,
    });
    setPgResult(res);
  };

  const busy =
    mutations.create.isPending ||
    mutations.update.isPending ||
    mutations.publish.isPending ||
    mutations.rollback.isPending;

  const mutationError =
    mutations.create.error ||
    mutations.update.error ||
    mutations.publish.error ||
    mutations.rollback.error ||
    mutations.playground.error;

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-4xl p-6">
        <Notice tone="warning" title="Admin required">
          Only administrators can create, configure, or publish agents.
        </Notice>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1280px] space-y-6 p-6">
      {/* Top Bar: Templates & Existing Custom Agents */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Start from Template" description="Preconfigured governed agent blueprints" />
          <CardBody className="flex flex-wrap gap-2">
            {(templates.data ?? []).map((tpl) => (
              <Button key={tpl.id} variant="outline" size="sm" onClick={() => applyTemplate(tpl)}>
                <Sparkles className="h-3.5 w-3.5" />
                {tpl.name}
              </Button>
            ))}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Edit Existing Custom Agent" description={`${customAgents.data?.length ?? 0} saved custom agent(s)`} />
          <CardBody className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="Select existing custom agent"
              value={editingId ?? ''}
              onChange={(e) => {
                const found = customAgents.data?.find((a) => a.id === e.target.value);
                if (found) loadExisting(found);
                else {
                  setEditingId(null);
                  setForm(DEFAULT_INPUT);
                }
              }}
              className="h-8 max-w-xs text-xs"
            >
              <option value="">+ New blank agent</option>
              {(customAgents.data ?? []).map((ag) => (
                <option key={ag.id} value={ag.id}>
                  {ag.name} (v{ag.current_version} · {ag.runtime_status})
                </option>
              ))}
            </Select>
            {editingId && <Badge tone="info">Editing: {editingId}</Badge>}
          </CardBody>
        </Card>
      </div>

      {/* Ant Design Stepper */}
      <Card className="p-4">
        <Steps
          size="small"
          current={step}
          onChange={(idx) => setStep(idx)}
          items={STEPS.map((label) => ({ title: label.replace(/^\d+\.\s*/, '') }))}
          className="overflow-x-auto"
        />
      </Card>

      {mutationError && (
        <Notice tone="danger" title={describeError(mutationError).title}>
          {describeError(mutationError).message}
        </Notice>
      )}
      {schemaError && (
        <Notice tone="danger" title="Schema Validation Error">
          {schemaError}
        </Notice>
      )}

      {/* Step Body */}
      <Card>
        <CardHeader
          title={STEPS[step]}
          actions={
            <div className="flex items-center gap-2">
              {editingId && <Badge tone="neutral">v{form.id ? (customAgents.data?.find((a) => a.id === editingId)?.current_version ?? 1) : 1}</Badge>}
              <Button variant="outline" size="sm" disabled={busy || !form.name.trim()} onClick={() => void handleSave()}>
                {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                Save Draft
              </Button>
            </div>
          }
        />
        <CardBody className="space-y-4">
          {step === 0 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Agent Name">
                {(id) => (
                  <Input
                    id={id}
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="e.g. API Contract Reviewer"
                  />
                )}
              </Field>
              <Field label="Agent ID (slug)" hint="Auto-generated if left blank">
                {(id) => (
                  <Input
                    id={id}
                    value={form.id ?? ''}
                    disabled={Boolean(editingId)}
                    onChange={(e) => setForm({ ...form, id: e.target.value })}
                    placeholder="api-contract-reviewer"
                    className="font-mono text-xs"
                  />
                )}
              </Field>
              <Field label="Organization">
                {(id) => (
                  <Select
                    id={id}
                    value={form.organization}
                    onChange={(e) => setForm({ ...form, organization: e.target.value as AgentOrganization })}
                  >
                    <option value="qa">AI Testing Organization</option>
                    <option value="security">AI Security Organization</option>
                    <option value="devops">AI DevOps Organization</option>
                  </Select>
                )}
              </Field>
              <Field label="Category">
                {(id) => (
                  <Select
                    id={id}
                    value={form.category}
                    onChange={(e) => setForm({ ...form, category: e.target.value as AgentCategory })}
                  >
                    <option value="planning">Planning</option>
                    <option value="testing">Testing</option>
                    <option value="security">Security</option>
                    <option value="deployment">Deployment</option>
                    <option value="monitoring">Monitoring</option>
                  </Select>
                )}
              </Field>
              <Field label="Role">
                {(id) => (
                  <Input
                    id={id}
                    value={form.role}
                    onChange={(e) => setForm({ ...form, role: e.target.value })}
                    placeholder="e.g. Unit, Integration and API"
                  />
                )}
              </Field>
              <Field label="Development Status">
                {(id) => (
                  <Select
                    id={id}
                    value={form.development_status}
                    onChange={(e) => setForm({ ...form, development_status: e.target.value as AgentDevelopmentStatus })}
                  >
                    <option value="Planned">Planned</option>
                    <option value="In Development">In Development</option>
                    <option value="Implemented">Implemented</option>
                    <option value="Testing">Testing</option>
                    <option value="Verified">Verified</option>
                  </Select>
                )}
              </Field>
              <div className="sm:col-span-2">
                <Field label="Description">
                  {(id) => (
                    <Textarea
                      id={id}
                      rows={2}
                      value={form.description}
                      onChange={(e) => setForm({ ...form, description: e.target.value })}
                      placeholder="Concise summary of what this agent does."
                    />
                  )}
                </Field>
              </div>
            </div>
          )}

          {step === 1 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Model Provider">
                {(id) => (
                  <Select
                    id={id}
                    value={form.provider ?? 'openrouter'}
                    onChange={(e) => setForm({ ...form, provider: e.target.value as CustomAgentInput['provider'] })}
                  >
                    <option value="openrouter">OpenRouter</option>
                    <option value="anthropic">Anthropic</option>
                    <option value="ollama">Ollama Cloud</option>
                    <option value="vllm">vLLM (Self-Hosted)</option>
                    <option value="mock">Mock (Testing)</option>
                  </Select>
                )}
              </Field>
              <Field label="Model Identifier" hint="Leave blank for provider default">
                {(id) => (
                  <Input
                    id={id}
                    value={form.model ?? ''}
                    onChange={(e) => setForm({ ...form, model: e.target.value || null })}
                    placeholder="e.g. claude-sonnet-4-5"
                    className="font-mono text-xs"
                  />
                )}
              </Field>
              <Field label="Temperature" hint="0.0 (deterministic) to 2.0">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    step="0.1"
                    min={0}
                    max={2}
                    value={form.temperature}
                    onChange={(e) => setForm({ ...form, temperature: Number(e.target.value) })}
                  />
                )}
              </Field>
              <Field label="Max Tokens">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={128}
                    max={8192}
                    value={form.max_tokens}
                    onChange={(e) => setForm({ ...form, max_tokens: Number(e.target.value) })}
                  />
                )}
              </Field>
              <div className="sm:col-span-2">
                <Field label="Credential Reference" hint="References stored backend secret names only; raw keys are never exposed.">
                  {(id) => (
                    <Select
                      id={id}
                      value={form.credential_ref ?? ''}
                      onChange={(e) => setForm({ ...form, credential_ref: e.target.value || null })}
                    >
                      <option value="">None (use system default)</option>
                      {(credRefs.data ?? []).map((c) => (
                        <option key={c.ref} value={c.ref}>
                          {c.ref} ({c.scope} · {c.configured ? 'Configured' : 'Not configured'})
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <Field label="Purpose">
                {(id) => (
                  <Textarea
                    id={id}
                    rows={2}
                    value={form.purpose}
                    onChange={(e) => setForm({ ...form, purpose: e.target.value })}
                    placeholder="Core objective of this agent."
                  />
                )}
              </Field>
              <div className="grid gap-4 sm:grid-cols-3">
                <Field label="Responsibilities (one per line)">
                  {(id) => (
                    <Textarea
                      id={id}
                      rows={4}
                      value={toLines(form.responsibilities)}
                      onChange={(e) => setForm({ ...form, responsibilities: fromLines(e.target.value) })}
                    />
                  )}
                </Field>
                <Field label="Tasks (one per line)">
                  {(id) => (
                    <Textarea
                      id={id}
                      rows={4}
                      value={toLines(form.tasks)}
                      onChange={(e) => setForm({ ...form, tasks: fromLines(e.target.value) })}
                    />
                  )}
                </Field>
                <Field label="Expected Outcomes (one per line)">
                  {(id) => (
                    <Textarea
                      id={id}
                      rows={4}
                      value={toLines(form.expected_outcomes)}
                      onChange={(e) => setForm({ ...form, expected_outcomes: fromLines(e.target.value) })}
                    />
                  )}
                </Field>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">System Instructions</span>
                <Button variant="outline" size="sm" onClick={() => setPromptPreview(!promptPreview)}>
                  {promptPreview ? 'Edit Prompt' : 'Preview Prompt'}
                </Button>
              </div>
              {promptPreview ? (
                <pre className="max-h-72 overflow-auto rounded-md border bg-muted/30 p-3 text-xs whitespace-pre-wrap">
                  {form.system_prompt || '(Empty system prompt)'}
                </pre>
              ) : (
                <Textarea
                  rows={8}
                  value={form.system_prompt}
                  onChange={(e) => setForm({ ...form, system_prompt: e.target.value })}
                  placeholder="Enter governed instructions for this agent..."
                  className="font-mono text-xs"
                />
              )}
              <Field label="Version Change Note">
                {(id) => (
                  <Input
                    id={id}
                    value={form.change_note ?? ''}
                    onChange={(e) => setForm({ ...form, change_note: e.target.value })}
                    placeholder="Describe what changed in this version"
                  />
                )}
              </Field>

              {editingId && (versions.data?.length ?? 0) > 0 && (
                <div className="space-y-3 border-t pt-4">
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <History className="h-3.5 w-3.5" /> Version History &amp; Rollback
                  </div>
                  <Timeline
                    items={versions.data!.map((v) => ({
                      children: (
                        <div className="flex items-center justify-between gap-3 text-xs">
                          <div>
                            <Tag color="blue">v{v.version}</Tag>
                            <span>{v.change_note || 'Snapshot'}</span>
                            <span className="ml-2 text-muted-foreground">
                              {v.created_at ? formatRelative(v.created_at) : ''}
                            </span>
                          </div>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busy}
                            onClick={() =>
                              void mutations.rollback.mutateAsync({ id: editingId, version: v.version }).then((rb) => loadExisting(rb))
                            }
                          >
                            <RotateCcw className="h-3 w-3" /> Rollback
                          </Button>
                        </div>
                      ),
                    }))}
                  />
                </div>
              )}
            </div>
          )}

          {step === 4 && (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Select registered tools this agent is permitted to invoke. Enforced server-side during execution.
              </p>
              <div className="grid gap-2 sm:grid-cols-3">
                {availableTools.map((toolKey) => {
                  const checked = form.assigned_tools.includes(toolKey);
                  return (
                    <div key={toolKey} className="rounded-md border p-2.5">
                      <CheckOption
                        checked={checked}
                        label={toolKey}
                        onChange={(v) =>
                          setForm({
                            ...form,
                            assigned_tools: v
                              ? [...form.assigned_tools, toolKey]
                              : form.assigned_tools.filter((t) => t !== toolKey),
                          })
                        }
                      />
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {step === 5 && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Execution Scope">
                  {(id) => (
                    <Select
                      id={id}
                      value={form.execution_scope}
                      onChange={(e) => setForm({ ...form, execution_scope: e.target.value as CustomAgentInput['execution_scope'] })}
                    >
                      <option value="read_only">Read-Only</option>
                      <option value="sandbox">Isolated Sandbox</option>
                      <option value="restricted">Restricted Workspace</option>
                    </Select>
                  )}
                </Field>
                <div className="space-y-3 pt-4 text-xs">
                  <div className="flex items-center justify-between">
                    <span>Read access</span>
                    <Switch size="small" checked={form.read_access} onChange={(v) => setForm({ ...form, read_access: v })} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Write access (within sandbox)</span>
                    <Switch size="small" checked={form.write_access} onChange={(v) => setForm({ ...form, write_access: v })} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Require human approval for consequential actions</span>
                    <Switch size="small" checked={form.requires_approval} onChange={(v) => setForm({ ...form, requires_approval: v })} />
                  </div>
                </div>
              </div>
              <Field label="Governance Restrictions (one per line)">
                {(id) => (
                  <Textarea
                    id={id}
                    rows={3}
                    value={toLines(form.restrictions)}
                    onChange={(e) => setForm({ ...form, restrictions: fromLines(e.target.value) })}
                  />
                )}
              </Field>
            </div>
          )}

          {step === 6 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Input JSON Schema">
                {(id) => (
                  <Textarea
                    id={id}
                    rows={8}
                    value={inputSchemaText}
                    onChange={(e) => setInputSchemaText(e.target.value)}
                    className="font-mono text-xs"
                  />
                )}
              </Field>
              <Field label="Output JSON Schema">
                {(id) => (
                  <Textarea
                    id={id}
                    rows={8}
                    value={outputSchemaText}
                    onChange={(e) => setOutputSchemaText(e.target.value)}
                    className="font-mono text-xs"
                  />
                )}
              </Field>
            </div>
          )}

          {step === 7 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Timeout (seconds)">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={5}
                    max={900}
                    value={form.timeout_s}
                    onChange={(e) => setForm({ ...form, timeout_s: Number(e.target.value) })}
                  />
                )}
              </Field>
              <Field label="Max Retries">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={0}
                    max={5}
                    value={form.max_retries}
                    onChange={(e) => setForm({ ...form, max_retries: Number(e.target.value) })}
                  />
                )}
              </Field>
              <Field label="Token Budget">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={256}
                    max={100000}
                    value={form.token_budget}
                    onChange={(e) => setForm({ ...form, token_budget: Number(e.target.value) })}
                  />
                )}
              </Field>
              <Field label="Max Concurrent Runs">
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={1}
                    max={10}
                    value={form.max_concurrent_runs}
                    onChange={(e) => setForm({ ...form, max_concurrent_runs: Number(e.target.value) })}
                  />
                )}
              </Field>
              <div className="sm:col-span-2 space-y-2 border-t pt-3">
                <div className="text-xs font-medium">Context Configuration</div>
                <CheckOption
                  checked={Boolean(form.context_config.include_product_snapshot)}
                  onChange={(v) => setForm({ ...form, context_config: { ...form.context_config, include_product_snapshot: v } })}
                  label="Include product snapshot"
                />
                <CheckOption
                  checked={Boolean(form.context_config.include_findings)}
                  onChange={(v) => setForm({ ...form, context_config: { ...form.context_config, include_findings: v } })}
                  label="Include recent findings"
                />
              </div>
            </div>
          )}

          {step === 8 && (
            <div className="space-y-4">
              {form.development_status === 'PLANNED' ? (
                <Notice tone="warning" title="Planned Agent">
                  Planned agents cannot be executed in the Test Playground. Change status to In Development or Implemented first.
                </Notice>
              ) : (
                <>
                  <div className="grid gap-4 sm:grid-cols-3">
                    <div className="sm:col-span-2">
                      <Field label="Test Prompt">
                        {(id) => (
                          <Input id={id} value={pgPrompt} onChange={(e) => setPgPrompt(e.target.value)} />
                        )}
                      </Field>
                    </div>
                    <Field label="Target Product (optional)">
                      {(id) => (
                        <Select id={id} value={pgProductId} onChange={(e) => setPgProductId(e.target.value)}>
                          <option value="">No product</option>
                          {(products.data?.data ?? []).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </Select>
                      )}
                    </Field>
                  </div>
                  <Button
                    type="button"
                    disabled={mutations.playground.isPending || !form.name.trim()}
                    onClick={() => void handlePlayground()}
                  >
                    {mutations.playground.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    Execute Test Run
                  </Button>

                  {pgResult && (
                    <div className="space-y-3 rounded-md border bg-muted/20 p-4 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Badge tone={pgResult.status === 'completed' ? 'success' : 'danger'}>{pgResult.status}</Badge>
                          <span className="font-mono text-[11px] text-muted-foreground">{pgResult.run_id}</span>
                        </div>
                        <span className="text-muted-foreground">
                          Tokens: {pgResult.prompt_tokens} in / {pgResult.completion_tokens} out
                        </span>
                      </div>
                      {pgResult.error && (
                        <div className="flex items-start gap-2 rounded bg-danger/10 p-2 text-danger">
                          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          <span>{pgResult.error}</span>
                        </div>
                      )}
                      {pgResult.output && (
                        <pre className="max-h-56 overflow-auto rounded border bg-background p-2.5 text-[11px]">
                          {JSON.stringify(pgResult.output, null, 2)}
                        </pre>
                      )}
                      {pgResult.tool_calls.length > 0 && (
                        <div>
                          <div className="mb-1 font-medium">Tool Calls ({pgResult.tool_calls.length})</div>
                          {pgResult.tool_calls.map((tc) => (
                            <div key={tc.id} className="flex items-center justify-between rounded border bg-background px-2 py-1">
                              <span>{tc.tool_name}</span>
                              <Badge tone={tc.status === 'success' ? 'success' : 'danger'}>{tc.status}</Badge>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {step === 9 && (
            <div className="space-y-4">
              <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
                <Descriptions.Item label="Name">{form.name || '—'}</Descriptions.Item>
                <Descriptions.Item label="Organization">{form.organization.toUpperCase()}</Descriptions.Item>
                <Descriptions.Item label="Development Status">
                  <Tag color="blue">{form.development_status}</Tag>
                </Descriptions.Item>
                <Descriptions.Item label="Provider / Model">
                  {form.provider || 'System'} / {form.model || 'Default'}
                </Descriptions.Item>
                <Descriptions.Item label="Assigned Tools">
                  {form.assigned_tools.length > 0 ? form.assigned_tools.map((t) => <Tag key={t}>{t}</Tag>) : 'None'}
                </Descriptions.Item>
                <Descriptions.Item label="Scope & Approval">
                  {form.execution_scope} · {form.requires_approval ? 'Approval Required' : 'No Approval'}
                </Descriptions.Item>
              </Descriptions>

              <div className="flex flex-wrap items-center gap-3">
                <Button variant="outline" disabled={busy || !form.name.trim()} onClick={() => void handleSave()}>
                  <Save className="h-3.5 w-3.5" /> Save Draft
                </Button>
                <Button
                  disabled={busy || !form.name.trim() || form.development_status === 'PLANNED' || !form.system_prompt.trim()}
                  onClick={() => void handlePublish()}
                >
                  {mutations.publish.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                  Publish &amp; Enable
                </Button>
                {form.published && (
                  <span className="flex items-center gap-1 text-xs text-success">
                    <CheckCircle2 className="h-4 w-4" /> Published &amp; Enabled
                  </span>
                )}
              </div>
              {!form.system_prompt.trim() && (
                <p className="text-xs text-muted-foreground">A system prompt is required before publishing.</p>
              )}
            </div>
          )}
        </CardBody>
      </Card>

      {/* Step Navigation */}
      <div className="flex items-center justify-between">
        <Button variant="outline" size="sm" disabled={step === 0} onClick={() => setStep((s) => Math.max(0, s - 1))}>
          <ChevronLeft className="h-3.5 w-3.5" /> Previous
        </Button>
        <div className="text-xs text-muted-foreground">
          Step {step + 1} of {STEPS.length}
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={step === STEPS.length - 1}
          onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
        >
          Next <ChevronRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  );
}
