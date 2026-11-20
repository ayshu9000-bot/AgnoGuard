import { useState, type FormEvent } from 'react';
import { Loader2, Plus, Trash2 } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useCreateUser, useCurrentUser, useDeleteUser, useRole, useUpdateUser, useUsers } from '@/api/queries';
import { PageHeader } from '@/components/layout/PageHeader';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ConfirmDialog, Dialog, DialogContent } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { Field, Input, Select } from '@/components/ui/form';
import type { AppUser, Role } from '@/types/domain';

const ROLES: { value: Role; label: string; hint: string }[] = [
  { value: 'admin', label: 'Admin', hint: 'Everything, plus users' },
  { value: 'tester', label: 'Tester', hint: 'Add products, run checks' },
  { value: 'viewer', label: 'Viewer', hint: 'Read only' },
];

export function UsersPage() {
  const role = useRole();
  const users = useUsers();
  const [adding, setAdding] = useState(false);

  if (role !== null && role !== 'admin')
    return (
      <div className="mx-auto max-w-3xl p-6">
        <Notice tone="info" title="Only admins can manage users." />
      </div>
    );

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <PageHeader
        title="Users"
        actions={
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus /> Add user
          </Button>
        }
      />
      <p className="text-sm text-muted-foreground">
        {ROLES.map((r) => `${r.label}: ${r.hint.toLowerCase()}`).join(' · ')}
      </p>
      {users.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : users.isError ? (
        <ErrorState error={users.error} onRetry={() => void users.refetch()} />
      ) : (
        <Card>
          <CardHeader title={`${users.data.length} ${users.data.length === 1 ? 'user' : 'users'}`} />
          <ul className="divide-y">
            {users.data.map((u) => (
              <UserRow key={u.id} user={u} />
            ))}
          </ul>
        </Card>
      )}
      <AddUserDialog open={adding} onOpenChange={setAdding} />
    </div>
  );
}

function UserRow({ user }: { user: AppUser }) {
  const me = useCurrentUser().data?.data;
  const update = useUpdateUser();
  const remove = useDeleteUser();
  const [confirm, setConfirm] = useState(false);
  const [resetting, setResetting] = useState(false);
  const isMe = me?.id === user.id;
  const error = update.error ?? remove.error;

  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">
            {user.name} {isMe && <span className="text-xs text-muted-foreground">(you)</span>}
            {!user.active && <span className="ml-1 rounded border px-1.5 py-px text-[10px] uppercase text-muted-foreground">Off</span>}
          </div>
          <div className="truncate text-xs text-muted-foreground">
            {user.email} · {user.lastLoginAt ? `last sign-in ${new Date(user.lastLoginAt).toLocaleString()}` : 'never signed in'}
          </div>
        </div>
        <Select
          aria-label={`Role of ${user.name}`}
          className="w-28"
          value={user.role}
          disabled={update.isPending}
          onChange={(e) => update.mutate({ id: user.id, role: e.target.value as Role })}
        >
          {ROLES.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </Select>
        <Button variant="outline" size="sm" onClick={() => setResetting(true)}>
          New password
        </Button>
        {!isMe && (
          <>
            <Button variant="outline" size="sm" disabled={update.isPending} onClick={() => update.mutate({ id: user.id, active: !user.active })}>
              {user.active ? 'Turn off' : 'Turn on'}
            </Button>
            <Button variant="ghost" size="icon" aria-label={`Delete ${user.name}`} onClick={() => setConfirm(true)}>
              <Trash2 />
            </Button>
          </>
        )}
      </div>
      {error && <Notice tone="danger" title={describeError(error).message} />}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={`Delete ${user.name}?`}
        description="They are signed out and can't sign in again. Their past actions stay in the audit log."
        confirmLabel="Delete"
        onConfirm={() => remove.mutate(user.id)}
      />
      <NewPasswordDialog user={user} open={resetting} onOpenChange={setResetting} />
    </li>
  );
}

function AddUserDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const create = useCreateUser();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('tester');
  const [password, setPassword] = useState('');
  const short = password.length > 0 && password.length < 10;

  const close = (next: boolean) => {
    if (!next) {
      setName('');
      setEmail('');
      setRole('tester');
      setPassword('');
      create.reset();
    }
    onOpenChange(next);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!short) create.mutate({ name, email, role, password }, { onSuccess: () => close(false) });
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent title="Add user" description="Give them the email and password to sign in.">
        <form onSubmit={submit} className="space-y-4">
          <Field label="Name">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} required autoFocus />}</Field>
          <Field label="Email">{(id) => <Input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />}</Field>
          <Field label="Role" hint={ROLES.find((r) => r.value === role)?.hint}>
            {(id) => (
              <Select id={id} value={role} onChange={(e) => setRole(e.target.value as Role)}>
                {ROLES.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Password" hint="At least 10 characters." error={short ? 'At least 10 characters.' : null}>
            {(id) => <Input id={id} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />}
          </Field>
          {create.isError && <Notice tone="danger" title={describeError(create.error).message} />}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending || short}>
              {create.isPending && <Loader2 className="animate-spin" />}
              Add
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function NewPasswordDialog({ user, open, onOpenChange }: { user: AppUser; open: boolean; onOpenChange: (open: boolean) => void }) {
  const update = useUpdateUser();
  const [password, setPassword] = useState('');
  const short = password.length > 0 && password.length < 10;
  const close = (next: boolean) => {
    if (!next) {
      setPassword('');
      update.reset();
    }
    onOpenChange(next);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!short) update.mutate({ id: user.id, password }, { onSuccess: () => close(false) });
  };
  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent title={`New password for ${user.name}`} description="They are signed out everywhere.">
        <form onSubmit={submit} className="space-y-4">
          <Field label="Password" hint="At least 10 characters." error={short ? 'At least 10 characters.' : null}>
            {(id) => <Input id={id} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required autoFocus />}
          </Field>
          {update.isError && <Notice tone="danger" title={describeError(update.error).message} />}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={update.isPending || short}>
              {update.isPending && <Loader2 className="animate-spin" />}
              Save
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
