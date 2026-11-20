import { useState, type FormEvent } from 'react';
import { Loader2 } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useChangePassword } from '@/api/queries';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/form';

export function ChangePasswordDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const change = useChangePassword();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const short = next.length > 0 && next.length < 10;

  const close = (value: boolean) => {
    if (!value) {
      setCurrent('');
      setNext('');
      change.reset();
    }
    onOpenChange(value);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!short) change.mutate({ currentPassword: current, newPassword: next });
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent title="Change password" description="Other browsers are signed out.">
        {change.isSuccess ? (
          <div className="space-y-4">
            <Notice tone="success" title="Password changed." />
            <div className="flex justify-end">
              <Button onClick={() => close(false)}>Done</Button>
            </div>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <Field label="Current password">
              {(id) => <Input id={id} type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required autoFocus />}
            </Field>
            <Field label="New password" hint="At least 10 characters." error={short ? 'At least 10 characters.' : null}>
              {(id) => <Input id={id} type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required />}
            </Field>
            {change.isError && <Notice tone="danger" title={describeError(change.error).message} />}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => close(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={change.isPending || short}>
                {change.isPending && <Loader2 className="animate-spin" />}
                Save
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
