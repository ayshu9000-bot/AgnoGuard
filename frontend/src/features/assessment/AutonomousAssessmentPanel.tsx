import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, Input, Tag, type InputRef } from 'antd';
import { FlaskConical, Layers, Rocket, ShieldCheck } from 'lucide-react';
import { apiRequest } from '@/api/client';
import { describeError } from '@/api/errors';
import { cn } from '@/lib/utils';
import { useAppToast } from '@/state/toast';
import type { Product } from '@/types/domain';
import { LiveExecutionMonitor } from './LiveExecutionMonitor';

type FocusOptionKey = 'qa' | 'security' | 'devops' | 'all';

const FOCUS_OPTIONS: Array<{
  key: FocusOptionKey;
  label: string;
  subtitle: string;
  domains: string[];
  icon: typeof FlaskConical;
  quickTasks: string[];
  placeholder: string;
}> = [
  {
    key: 'qa',
    label: 'Testing (QA)',
    subtitle: 'UI flows, forms, API endpoints & unit tests',
    domains: ['qa'],
    icon: FlaskConical,
    quickTasks: [
      'Test every form and user flow in the application',
      'Test all API endpoints and error handling',
      'Run unit and functional tests',
    ],
    placeholder: 'Describe what you want to test (e.g. "Test login and checkout forms")...',
  },
  {
    key: 'security',
    label: 'Security',
    subtitle: 'Vulnerabilities, secrets, dependencies & DAST',
    domains: ['security'],
    icon: ShieldCheck,
    quickTasks: [
      'Scan for security vulnerabilities and leaked secrets',
      'Check authentication, input validation & OWASP risks',
      'Audit dependencies and container security',
    ],
    placeholder: 'Describe your security focus (e.g. "Check auth & SQL injection risks")...',
  },
  {
    key: 'devops',
    label: 'Development / DevOps',
    subtitle: 'Build health, Docker & deployment readiness',
    domains: ['devops'],
    icon: Rocket,
    quickTasks: [
      'Assess whether the application is ready for deployment',
      'Verify Docker build, startup & health checks',
    ],
    placeholder: 'Describe your build or deployment check...',
  },
  {
    key: 'all',
    label: 'Full Release Check',
    subtitle: 'QA + Security + DevOps end-to-end',
    domains: ['qa', 'security', 'devops'],
    icon: Layers,
    quickTasks: [
      'Conduct a complete QA, Security, and Deployment readiness check',
    ],
    placeholder: 'Describe your full release assessment goal...',
  },
];

export function AutonomousAssessmentPanel({ product }: { product: Product }) {
  const [params] = useSearchParams();
  const askMode = params.get('ask') === '1';
  const toast = useAppToast();
  const inputRef = useRef<InputRef | null>(null);

  const [selectedOption, setSelectedOption] = useState<FocusOptionKey | null>(null);
  const [taskPrompt, setTaskPrompt] = useState('');
  const [starting, setStarting] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [activeAssessmentId, setActiveAssessmentId] = useState<string | null>(product.assessment?.id ?? null);

  useEffect(() => {
    if (!activeAssessmentId && product.assessment?.id) {
      setActiveAssessmentId(product.assessment.id);
    }
  }, [product.assessment?.id, activeAssessmentId]);

  useEffect(() => {
    if (askMode && selectedOption) {
      inputRef.current?.focus();
    }
  }, [askMode, selectedOption]);

  const ready = product.status === 'ready';
  const activeOption = FOCUS_OPTIONS.find((o) => o.key === selectedOption) ?? null;

  const handleSelectOption = (opt: (typeof FOCUS_OPTIONS)[number]) => {
    setSelectedOption(opt.key);
    setTaskPrompt('');
    setErr(null);
  };

  const handlePlan = async () => {
    const prompt = taskPrompt.trim();
    if (!activeOption || prompt.length < 3) return;
    setStarting(true);
    setErr(null);
    try {
      const res = await apiRequest<{ assessmentId: string; workflowRunId: string; status: string }>(
        `/products/${product.id}/assessments/autonomous`,
        {
          method: 'POST',
          body: {
            task_prompt: prompt,
            focus_domains: activeOption.domains,
          },
        },
      );
      setActiveAssessmentId(res.assessmentId);
      toast.info('Workflow plan ready for approval', `Tailored for ${activeOption.label}. Approve to start.`);
    } catch (e) {
      const msg = describeError(e).message;
      setErr(msg);
      toast.error('Unable to generate workflow plan', msg);
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card
        size="small"
        style={askMode ? { borderColor: '#2563eb' } : undefined}
      >
        <div className="space-y-3">
          <div>
            <div className="text-xs font-semibold text-foreground">1. Choose what you want to do</div>
            <div className="text-[11px] text-muted-foreground">
              Select an option first so AgnoGuard only builds and shows what you need.
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {FOCUS_OPTIONS.map((opt) => {
              const Icon = opt.icon;
              const active = selectedOption === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => handleSelectOption(opt)}
                  className={cn(
                    'flex items-start gap-2.5 rounded-lg border p-2.5 text-left transition-all',
                    active
                      ? 'border-primary bg-primary/10 shadow-sm'
                      : 'border-border/80 bg-background hover:border-primary/40 hover:bg-muted/30',
                  )}
                >
                  <div
                    className={cn(
                      'mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md',
                      active ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground',
                    )}
                  >
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-foreground">{opt.label}</div>
                    <div className="text-[11px] leading-snug text-muted-foreground">{opt.subtitle}</div>
                  </div>
                </button>
              );
            })}
          </div>

          {activeOption && (
            <div className="space-y-3 border-t pt-3">
              <div className="text-xs font-semibold text-foreground">
                2. Specify your {activeOption.label} goal
              </div>

              <div className="flex flex-wrap gap-1.5">
                {activeOption.quickTasks.map((t) => (
                  <Tag
                    key={t}
                    className="cursor-pointer select-none"
                    color={taskPrompt === t ? 'blue' : undefined}
                    onClick={() => setTaskPrompt(t)}
                  >
                    {t}
                  </Tag>
                ))}
              </div>

              <Input.TextArea
                ref={inputRef}
                rows={2}
                value={taskPrompt}
                onChange={(e) => setTaskPrompt(e.target.value)}
                placeholder={activeOption.placeholder}
                maxLength={2000}
                style={{ resize: 'none' }}
              />

              {err && <Alert type="error" message={err} showIcon />}

              <div className="flex items-center justify-between gap-2">
                {!ready ? (
                  <span className="text-xs text-muted-foreground">Waiting for product source analysis to finish…</span>
                ) : (
                  <span className="text-[11px] text-muted-foreground">
                    Only <strong>{activeOption.label}</strong> steps will be planned.
                  </span>
                )}
                <Button
                  type="primary"
                  loading={starting}
                  disabled={!ready || taskPrompt.trim().length < 3}
                  onClick={() => void handlePlan()}
                >
                  Generate Workflow Plan
                </Button>
              </div>
            </div>
          )}
        </div>
      </Card>

      {activeAssessmentId && <LiveExecutionMonitor assessmentId={activeAssessmentId} productId={product.id} />}
    </div>
  );
}
