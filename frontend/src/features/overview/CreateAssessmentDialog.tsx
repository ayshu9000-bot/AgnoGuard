import { useState, type FormEvent } from 'react';
import { Loader2 } from 'lucide-react';
import { useCreateAssessment } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { Field, Select, Textarea } from '@/components/ui/form';
import { ASSESSMENT_TYPE_LABELS, type Assessment, type AssessmentType, type Product } from '@/types/domain';

const MAX_OBJECTIVES = 10;
const MAX_OBJECTIVE_LENGTH = 300;

interface CreateAssessmentDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  products: Product[];
  defaultProductId: string | null;
  onCreated: (assessment: Assessment) => void;
}

export function CreateAssessmentDialog({ open, onOpenChange, products, defaultProductId, onCreated }: CreateAssessmentDialogProps) {
  const [productId, setProductId] = useState(defaultProductId ?? '');
  const [assessmentType, setAssessmentType] = useState<AssessmentType>('full');
  const [objectivesText, setObjectivesText] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const mutation = useCreateAssessment();

  const objectives = objectivesText
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

  const productError = !productId ? 'Select the product to assess.' : null;
  const objectivesError =
    objectives.length > MAX_OBJECTIVES
      ? `Enter at most ${MAX_OBJECTIVES} objectives.`
      : objectives.some((o) => o.length > MAX_OBJECTIVE_LENGTH)
        ? `Each objective must be ${MAX_OBJECTIVE_LENGTH} characters or fewer.`
        : null;

  const reset = () => {
    setProductId(defaultProductId ?? '');
    setAssessmentType('full');
    setObjectivesText('');
    setSubmitted(false);
    mutation.reset();
  };

  const handleOpenChange = (next: boolean) => {
    if (!next && mutation.isPending) return;
    if (!next) reset();
    onOpenChange(next);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (productError || objectivesError) return;
    mutation.mutate(
      { productId, assessmentType, objectives },
      {
        onSuccess: (assessment) => {
          onCreated(assessment);
          reset();
          onOpenChange(false);
        },
      },
    );
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="New assessment"
        description="AgnoGuard's Planning Agent will propose a plan for this request. Tools only run after the backend's policy and approval checks."
      >
        <form onSubmit={submit} className="space-y-4" noValidate>
          <Field label="Product" error={submitted ? productError : null}>
            {(id) => (
              <Select id={id} value={productId} onChange={(e) => setProductId(e.target.value)} aria-invalid={submitted && !!productError}>
                <option value="">Select a product…</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.environment})
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Assessment type" info="Determines which specialist agents the Planning Agent may include in the plan.">
            {(id) => (
              <Select id={id} value={assessmentType} onChange={(e) => setAssessmentType(e.target.value as AssessmentType)}>
                {(Object.keys(ASSESSMENT_TYPE_LABELS) as AssessmentType[]).map((t) => (
                  <option key={t} value={t}>
                    {ASSESSMENT_TYPE_LABELS[t]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field
            label="Objectives (optional)"
            hint="One per line, e.g. “Verify checkout regression suite”."
            error={submitted ? objectivesError : null}
          >
            {(id) => (
              <Textarea
                id={id}
                rows={4}
                value={objectivesText}
                onChange={(e) => setObjectivesText(e.target.value)}
                maxLength={MAX_OBJECTIVES * (MAX_OBJECTIVE_LENGTH + 1)}
                aria-invalid={submitted && !!objectivesError}
              />
            )}
          </Field>

          {mutation.isError && (
            <Notice tone="danger" title={describeError(mutation.error).title}>
              {describeError(mutation.error).message}
            </Notice>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" onClick={() => handleOpenChange(false)} disabled={mutation.isPending}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending && <Loader2 className="animate-spin" />}
              Request assessment
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
