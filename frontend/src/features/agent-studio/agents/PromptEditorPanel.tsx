import { useEffect, useState } from 'react';
import { Button as PrimeButton } from 'primereact/button';
import { Dropdown } from 'primereact/dropdown';
import { InputTextarea } from 'primereact/inputtextarea';
import { Panel } from 'primereact/panel';
import { ScrollPanel } from 'primereact/scrollpanel';
import { Splitter, SplitterPanel } from 'primereact/splitter';
import { Tag } from 'primereact/tag';
import { describeError } from '@/api/errors';
import {
  useAgentConfig,
  useAgents,
  useCustomAgentMutations,
  useCustomAgents,
  useCustomAgentVersions,
  useRole,
  useSaveAgentConfig,
} from '@/api/queries';
import { Notice } from '@/components/ui/feedback';
import { useAppToast } from '@/state/toast';
import type { PlaygroundRunResult } from '@/types/agent-management';

export function PromptEditorPanel({ initialAgentId }: { initialAgentId?: string | null }) {
  const isAdmin = useRole() === 'admin';
  const toast = useAppToast();
  const builtInAgents = useAgents();
  const customAgents = useCustomAgents();
  const mutations = useCustomAgentMutations();

  const customList = customAgents.data ?? [];
  const builtInAiList = (builtInAgents.data?.data ?? []).filter((a) => a.usesAi);
  const allSelectable = [
    ...customList.map((a) => ({ id: a.id, label: `${a.name} (Custom v${a.current_version})`, isCustom: true })),
    ...builtInAiList
      .filter((b) => !customList.some((c) => c.id === b.id))
      .map((b) => ({ id: b.id, label: `${b.name} (Built-in AI)`, isCustom: false })),
  ];

  const [selectedId, setSelectedId] = useState<string>(initialAgentId ?? '');

  useEffect(() => {
    if (!selectedId && allSelectable.length > 0) {
      setSelectedId(allSelectable[0].id);
    }
  }, [allSelectable.length, selectedId]);

  const selected = customList.find((a) => a.id === selectedId) ?? null;
  const selectedBuiltIn = !selected ? builtInAiList.find((a) => a.id === selectedId) ?? null : null;
  const builtInCfg = useAgentConfig(selectedBuiltIn?.id ?? '', null, isAdmin && !!selectedBuiltIn);
  const saveBuiltInCfg = useSaveAgentConfig(selectedBuiltIn?.id ?? '', null);
  const versions = useCustomAgentVersions(selected?.id ?? null);
  const versionList = versions.data ?? [];

  const [promptText, setPromptText] = useState('');
  const [changeNote, setChangeNote] = useState('');
  const [preview, setPreview] = useState(false);
  const [compareMode, setCompareMode] = useState(false);
  const [compareVerA, setCompareVerA] = useState<number | null>(null);
  const [compareVerB, setCompareVerB] = useState<number | null>(null);

  const [testPromptInput, setTestPromptInput] = useState('Validate configuration and summarize.');
  const [testResult, setTestResult] = useState<PlaygroundRunResult | null>(null);

  const defaultBuiltInPrompt =
    builtInCfg.data?.defaultSystemPrompt ||
    selectedBuiltIn?.defaultSystemPrompt ||
    selectedBuiltIn?.systemPrompt ||
    selectedBuiltIn?.rule ||
    '';

  const savedBuiltInPrompt =
    typeof builtInCfg.data?.parameters?.system_prompt === 'string' && builtInCfg.data.parameters.system_prompt.trim()
      ? builtInCfg.data.parameters.system_prompt
      : (builtInCfg.data?.systemPrompt || defaultBuiltInPrompt);

  useEffect(() => {
    if (selected) {
      setPromptText(selected.system_prompt ?? '');
      setChangeNote('');
      setTestResult(null);
    } else if (selectedBuiltIn) {
      setPromptText(savedBuiltInPrompt);
      setChangeNote('');
      setTestResult(null);
    }
  }, [selected?.id, selected?.current_version, selectedBuiltIn?.id, savedBuiltInPrompt]);

  useEffect(() => {
    if (versionList.length >= 2) {
      setCompareVerA(versionList[1].version);
      setCompareVerB(versionList[0].version);
    } else if (versionList.length === 1) {
      setCompareVerA(versionList[0].version);
      setCompareVerB(versionList[0].version);
    }
  }, [selected?.id, versionList.length]);

  const isDirty = selected
    ? promptText !== (selected.system_prompt ?? '')
    : selectedBuiltIn
      ? promptText !== savedBuiltInPrompt
      : false;

  const handleSave = async () => {
    if (selected) {
      try {
        await mutations.update.mutateAsync({
          id: selected.id,
          input: {
            ...selected,
            system_prompt: promptText,
            change_note: changeNote || 'Updated system prompt',
          },
        });
        setChangeNote('');
        toast.success('Prompt saved', `Saved as v${selected.current_version + 1}`);
      } catch (e) {
        toast.error('Failed to save prompt', describeError(e).message);
      }
      return;
    }
    if (selectedBuiltIn && builtInCfg.data) {
      try {
        await saveBuiltInCfg.mutateAsync({
          enabled: builtInCfg.data.enabled,
          providerOverride: builtInCfg.data.providerOverride,
          modelOverride: builtInCfg.data.modelOverride,
          temperature: builtInCfg.data.temperature,
          maxTokens: builtInCfg.data.maxTokens,
          timeoutS: builtInCfg.data.timeoutS,
          parameters: {
            ...(builtInCfg.data.parameters ?? {}),
            system_prompt: promptText,
          },
        });
        toast.success('Prompt saved', selectedBuiltIn.name);
      } catch (e) {
        toast.error('Failed to save prompt', describeError(e).message);
      }
    }
  };

  const handleReset = () => {
    if (selected) {
      setPromptText(selected.system_prompt ?? '');
      setChangeNote('');
    } else if (selectedBuiltIn) {
      setPromptText(savedBuiltInPrompt);
      setChangeNote('');
    }
  };

  const handleTest = async () => {
    if (!selected) return;
    try {
      const res = await mutations.playground.mutateAsync({
        id: selected.id,
        prompt: testPromptInput,
      });
      setTestResult(res);
    } catch (e) {
      toast.error('Test failed', describeError(e).message);
    }
  };

  const snapA = versionList.find((v) => v.version === compareVerA)?.snapshot as { system_prompt?: string } | undefined;
  const snapB = versionList.find((v) => v.version === compareVerB)?.snapshot as { system_prompt?: string } | undefined;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border bg-card p-3">
        <div className="flex flex-wrap items-center gap-3">
          <Dropdown
            value={selectedId}
            options={allSelectable.map((a) => ({ label: a.label, value: a.id }))}
            onChange={(e) => setSelectedId(e.value)}
            placeholder={customAgents.isPending ? 'Loading agents...' : 'Select agent'}
            className="w-72 text-xs"
          />
          {selected && (
            <>
              <Tag value={`v${selected.current_version}`} severity="info" />
              <Tag value={selected.development_status} severity="secondary" />
              {isDirty && <Tag value="Unsaved changes" severity="warning" />}
            </>
          )}
          {selectedBuiltIn && (
            <>
              <Tag value="Built-in AI" severity="info" />
              {isDirty && <Tag value="Unsaved changes" severity="warning" />}
            </>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <PrimeButton
            label={preview ? 'Edit' : 'Preview'}
            icon={preview ? 'pi pi-pencil' : 'pi pi-eye'}
            size="small"
            outlined
            disabled={!selected && !selectedBuiltIn}
            onClick={() => setPreview((v) => !v)}
          />
          <PrimeButton
            label="Compare Versions"
            icon="pi pi-history"
            size="small"
            outlined
            disabled={!selected || versionList.length === 0}
            onClick={() => setCompareMode((v) => !v)}
          />
          <PrimeButton
            label="Reset"
            icon="pi pi-undo"
            size="small"
            outlined
            disabled={!isDirty || mutations.update.isPending || saveBuiltInCfg.isPending}
            onClick={handleReset}
          />
          {selectedBuiltIn && defaultBuiltInPrompt && (
            <PrimeButton
              label="Default Prompt"
              icon="pi pi-refresh"
              size="small"
              outlined
              title="Reset prompt to factory backend default"
              onClick={() => setPromptText(defaultBuiltInPrompt)}
            />
          )}
          <PrimeButton
            label="Save Changes"
            icon="pi pi-save"
            size="small"
            disabled={!isAdmin || !isDirty || mutations.update.isPending || saveBuiltInCfg.isPending}
            loading={mutations.update.isPending || saveBuiltInCfg.isPending}
            onClick={() => void handleSave()}
          />
        </div>
      </div>

      {allSelectable.length === 0 && !customAgents.isPending && (
        <Notice tone="info" title="No AI agents">
          Create an agent in the Create Agent wizard to edit and version its system prompt here.
        </Notice>
      )}

      {(selected || selectedBuiltIn) && (
        <>
          {compareMode && (
            <Panel header="Compare Prompt Versions" toggleable>
              <div className="mb-3 flex flex-wrap items-center gap-3">
                <Dropdown
                  value={compareVerA}
                  options={versionList.map((v) => ({ label: `v${v.version} (${v.change_note || 'Snapshot'})`, value: v.version }))}
                  onChange={(e) => setCompareVerA(e.value)}
                  className="w-56 text-xs"
                />
                <span className="text-xs text-muted-foreground">vs</span>
                <Dropdown
                  value={compareVerB}
                  options={versionList.map((v) => ({ label: `v${v.version} (${v.change_note || 'Snapshot'})`, value: v.version }))}
                  onChange={(e) => setCompareVerB(e.value)}
                  className="w-56 text-xs"
                />
              </div>
              <Splitter style={{ height: '240px' }}>
                <SplitterPanel className="p-2">
                  <ScrollPanel style={{ width: '100%', height: '210px' }}>
                    <div className="mb-1 text-xs font-semibold">v{compareVerA}</div>
                    <pre className="whitespace-pre-wrap font-mono text-xs">{snapA?.system_prompt ?? '(empty)'}</pre>
                  </ScrollPanel>
                </SplitterPanel>
                <SplitterPanel className="p-2">
                  <ScrollPanel style={{ width: '100%', height: '210px' }}>
                    <div className="mb-1 text-xs font-semibold">v{compareVerB}</div>
                    <pre className="whitespace-pre-wrap font-mono text-xs">{snapB?.system_prompt ?? '(empty)'}</pre>
                  </ScrollPanel>
                </SplitterPanel>
              </Splitter>
            </Panel>
          )}

          <Panel header="System Prompt">
            {preview ? (
              <ScrollPanel style={{ width: '100%', height: '320px' }}>
                <pre className="whitespace-pre-wrap rounded border bg-muted/20 p-3 font-mono text-xs">
                  {promptText || '(Empty prompt)'}
                </pre>
              </ScrollPanel>
            ) : (
              <InputTextarea
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                rows={14}
                disabled={!isAdmin}
                className="w-full font-mono text-xs leading-relaxed"
                placeholder="Enter system instructions..."
              />
            )}
            {isAdmin && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={changeNote}
                  onChange={(e) => setChangeNote(e.target.value)}
                  placeholder="Change note (optional)"
                  className="h-8 flex-1 rounded border bg-background px-2.5 text-xs"
                />
              </div>
            )}
          </Panel>

          <Panel header="Test Prompt">
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={testPromptInput}
                onChange={(e) => setTestPromptInput(e.target.value)}
                className="h-9 flex-1 rounded border bg-background px-3 text-xs"
                placeholder="Enter test input..."
              />
              <PrimeButton
                label="Test Prompt"
                icon="pi pi-play"
                size="small"
                disabled={selected?.development_status === 'PLANNED' || mutations.playground.isPending || (!selected && !selectedBuiltIn)}
                loading={mutations.playground.isPending}
                onClick={() => void handleTest()}
              />
            </div>
            {testResult && (
              <div className="mt-3 rounded border bg-muted/20 p-3 text-xs space-y-2">
                <div className="flex items-center justify-between">
                  <Tag value={testResult.status} severity={testResult.status === 'completed' ? 'success' : 'danger'} />
                  <span className="text-muted-foreground">
                    Tokens: {testResult.prompt_tokens} in / {testResult.completion_tokens} out
                  </span>
                </div>
                {testResult.error && <div className="text-danger">{testResult.error}</div>}
                {testResult.output && (
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px]">
                    {JSON.stringify(testResult.output, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
