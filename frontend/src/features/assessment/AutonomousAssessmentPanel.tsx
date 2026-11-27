import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, Input, Tag, type InputRef } from 'antd';
import { apiRequest } from '@/api/client';
import { describeError } from '@/api/errors';
import { useAppToast } from '@/state/toast';
import type { Product } from '@/types/domain';
import { LiveExecutionMonitor } from './LiveExecutionMonitor';

const QUICK_TASKS = [
  'Perform complete QA testing',
  'Test all API endpoints',
  'Identify security vulnerabilities',
  'Conduct a complete QA and Security assessment',
  'Assess whether the application is ready for deployment',
];

export function AutonomousAssessmentPanel({ product }: { product: Product }) {
  const [params] = useSearchParams();
  const askMode = params.get('ask') === '1';
  const toast = useAppToast();
  const inputRef = useRef<InputRef | null>(null);

  const [taskPrompt, setTaskPrompt] = useState('');
  const [starting, setStarting] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [activeAssessmentId, setActiveAssessmentId] = useState<string | null>(product.assessment?.id ?? null);

  useEffect(() => {
    if (askMode) {
      inputRef.current?.focus();
    }
  }, [askMode]);

  const ready = product.status === 'ready';

  const handlePlan = async () => {
    const prompt = taskPrompt.trim();
    if (prompt.length < 3) return;
    setStarting(true);
    setErr(null);
    try {
      const res = await apiRequest<{ assessmentId: string; workflowRunId: string; status: string }>(
        `/products/${product.id}/assessments/autonomous`,
        {
          method: 'POST',
          body: { task_prompt: prompt },
        },
      );
      setActiveAssessmentId(res.assessmentId);
      toast.info('Workflow plan ready for approval', `Review the agents & flow architecture, then approve to run.`);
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
          <div className="flex flex-wrap gap-1.5">
            {QUICK_TASKS.map((t) => (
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
            placeholder="Tell the Orchestrator what needs to be done (agents will propose the workflow for your approval before running)..."
            maxLength={2000}
          />

          {err && <Alert type="error" message={err} showIcon />}

          <div className="flex items-center justify-between gap-2">
            {!ready ? (
              <span className="text-xs text-muted-foreground">Waiting for product source analysis to finish…</span>
            ) : (
              <div />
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
      </Card>

      {activeAssessmentId && <LiveExecutionMonitor assessmentId={activeAssessmentId} productId={product.id} />}
    </div>
  );
}
