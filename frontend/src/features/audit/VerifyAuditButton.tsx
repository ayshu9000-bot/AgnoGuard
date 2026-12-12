import { useMutation } from '@tanstack/react-query';
import { App, Button } from 'antd';
import { ShieldCheck } from 'lucide-react';
import { apiRequest } from '@/api/client';
import { describeError } from '@/api/errors';

interface Verification {
  intact: boolean;
  problem: string | null;
  checked: number;
  beforeChaining: number;
  headHash: string;
}

/** Asks the backend to check that no audit entry was changed, removed or reordered. */
export function VerifyAuditButton() {
  const { modal } = App.useApp();
  const verify = useMutation({
    mutationFn: () => apiRequest<Verification>('/audit/verify'),
    onError: (error) => void modal.error({ title: "Couldn't verify the log", content: describeError(error).message }),
    onSuccess: (result) => {
      const detail = `${result.checked} entries checked, ${result.beforeChaining} older than the check. Head ${result.headHash.slice(0, 16)}.`;
      if (result.intact) modal.success({ title: 'The audit log is intact', content: detail });
      else modal.error({ title: 'The audit log was tampered with', content: `${result.problem} ${detail}` });
    },
  });
  return (
    <Button icon={<ShieldCheck className="h-3.5 w-3.5" />} loading={verify.isPending} onClick={() => verify.mutate()}>
      Verify
    </Button>
  );
}
