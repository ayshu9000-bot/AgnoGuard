import { useState, type FormEvent, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useAuthStatus, useLogin, useSetup } from '@/api/queries';
import { env } from '@/config/env';
import { Logo } from '@/components/layout/Logo';
import { Button } from '@/components/ui/button';
import { ErrorState, Notice, Spinner } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/form';

/** Shows the app only to signed-in users. First run: create the admin account. */
export function AuthGate({ children }: { children: ReactNode }) {
  if (!env.apiBaseUrl) return <>{children}</>; // no backend: sample mode, nothing to sign in to
  return <LiveAuthGate>{children}</LiveAuthGate>;
}

function LiveAuthGate({ children }: { children: ReactNode }) {
  const status = useAuthStatus();
  if (status.isPending)
    return (
      <div className="flex h-screen items-center justify-center">
        <Spinner label="Loading" />
      </div>
    );
  if (status.isError)
    return (
      <Screen>
        <ErrorState error={status.error} onRetry={() => void status.refetch()} />
      </Screen>
    );
  if (status.data.setupNeeded) return <SetupForm />;
  if (!status.data.user) return <LoginForm ssoEnabled={status.data.ssoEnabled ?? false} />;
  return <>{children}</>;
}

function Screen({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="bg-antigravity-grid flex min-h-screen items-center justify-center bg-background p-4">
      <div className="glass-panel w-full max-w-sm space-y-6 rounded-2xl border border-border/80 p-7 shadow-pop">
        <div className="flex items-center gap-2.5">
          <Logo />
          <span className="font-display text-lg font-semibold tracking-tight">
            Agno<span className="antigravity-gradient-text">Guard</span>
          </span>
        </div>
        {title && <h1 className="font-display text-xl font-semibold tracking-tight">{title}</h1>}
        {children}
      </div>
    </div>
  );
}

function LoginForm({ ssoEnabled }: { ssoEnabled: boolean }) {
  const login = useLogin();
  const ssoError = new URLSearchParams(window.location.search).get('ssoError');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const submit = (e: FormEvent) => {
    e.preventDefault();
    login.mutate({ email, password });
  };
  return (
    <Screen title="Sign in">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email">
          {(id) => <Input id={id} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />}
        </Field>
        <Field label="Password">
          {(id) => (
            <Input id={id} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          )}
        </Field>
        {login.isError && <Notice tone="danger" title={describeError(login.error).message} />}
        <Button type="submit" className="w-full" disabled={login.isPending}>
          {login.isPending && <Loader2 className="animate-spin" />}
          Sign in
        </Button>
      </form>
      {ssoEnabled && (
        <>
          {ssoError && <Notice tone="danger" title={ssoError.slice(0, 200)} />}
          <a className="block text-center text-sm font-medium underline" href={`${env.apiBaseUrl}/auth/oidc/login`}>
            Sign in with your company account
          </a>
        </>
      )}
    </Screen>
  );
}

function SetupForm() {
  const setup = useSetup();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const short = password.length > 0 && password.length < 10;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!short) setup.mutate({ name, email, password });
  };
  return (
    <Screen title="Create the admin account">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Name">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} required autoFocus />}</Field>
        <Field label="Email">
          {(id) => <Input id={id} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />}
        </Field>
        <Field label="Password" hint="At least 10 characters." error={short ? 'At least 10 characters.' : null}>
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required aria-invalid={short} />
          )}
        </Field>
        {setup.isError && <Notice tone="danger" title={describeError(setup.error).message} />}
        <Button type="submit" className="w-full" disabled={setup.isPending || short}>
          {setup.isPending && <Loader2 className="animate-spin" />}
          Create and sign in
        </Button>
      </form>
    </Screen>
  );
}
