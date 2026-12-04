import { useEffect, useRef, useState } from 'react';
import { Button as PrimeButton } from 'primereact/button';
import { InputText } from 'primereact/inputtext';
import { describeError } from '@/api/errors';
import { useAgentChat, useAgentConnection, useRole } from '@/api/queries';
import type { AgentChatTurn, AgentSummary } from '@/types/domain';

/** The backend accepts at most 10 earlier turns; keep the newest. */
const MAX_HISTORY = 10;

interface Line extends AgentChatTurn {
  failed?: boolean;
}

/**
 * Chat with the agent's own model and system prompt (POST /agents/{id}/chat).
 * Not connected: the whole box says so, with the reason. Connected: just the chat.
 */
export function AgentChatBox({ agent }: { agent: AgentSummary }) {
  const role = useRole();
  const canChat = role === 'admin' || role === 'tester';
  const usesAi = agent.built !== false && agent.usesAi !== false;
  const connection = useAgentConnection(agent.id, usesAi && canChat);
  const chat = useAgentChat(agent.id);
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState('');
  const scroller = useRef<HTMLDivElement>(null);

  // A different agent starts a new conversation.
  useEffect(() => {
    setLines([]);
    setDraft('');
    chat.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent.id]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [lines, chat.isPending]);

  if (!usesAi || !canChat) return null;

  if (connection.isPending || connection.isFetching) {
    return (
      <div className="flex items-center gap-2 rounded-lg border bg-card px-3 py-4 text-xs text-muted-foreground">
        <i className="pi pi-spin pi-spinner" /> Checking the AI connection…
      </div>
    );
  }

  const probe = connection.data;
  const notConnected = connection.isError || !probe?.ok;
  if (notConnected) {
    const reason = connection.isError ? describeError(connection.error).message : probe?.error;
    return (
      <div className="flex flex-col items-center gap-2 rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-6 text-center">
        <div className="flex items-center gap-2 text-sm font-semibold text-red-400">
          <i className="pi pi-times-circle" /> Not connected
        </div>
        {reason && <div className="max-w-md text-xs text-red-300/90">{reason}</div>}
        {probe && <div className="font-mono text-[10px] text-muted-foreground">{probe.provider} · {probe.model}</div>}
        <PrimeButton label="Retry" icon="pi pi-refresh" size="small" outlined onClick={() => void connection.refetch()} />
      </div>
    );
  }

  const send = () => {
    const message = draft.trim();
    if (!message || chat.isPending) return;
    const history: AgentChatTurn[] = lines.filter((l) => !l.failed).map(({ role: r, content }) => ({ role: r, content })).slice(-MAX_HISTORY);
    setLines((prev) => [...prev, { role: 'user', content: message }]);
    setDraft('');
    chat.mutate(
      { message, history },
      {
        onSuccess: (r) =>
          setLines((prev) => [
            ...prev,
            r.ok ? { role: 'assistant', content: r.reply || '(empty reply)' } : { role: 'assistant', content: r.error || 'The model did not answer.', failed: true },
          ]),
        onError: (err) => setLines((prev) => [...prev, { role: 'assistant', content: describeError(err).message, failed: true }]),
      },
    );
  };

  return (
    <section className="rounded-lg border bg-card">
      <div ref={scroller} className="max-h-72 min-h-[5rem] space-y-2 overflow-y-auto px-3 py-3 text-xs">
        {lines.map((l, i) => (
          <div key={i} className={l.role === 'user' ? 'flex justify-end' : 'flex justify-start'}>
            <div
              className={[
                'max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2',
                l.role === 'user'
                  ? 'bg-primary text-primary-foreground'
                  : l.failed
                    ? 'border border-red-500/40 bg-red-500/10 text-red-300'
                    : 'bg-muted text-foreground',
              ].join(' ')}
            >
              {l.content}
            </div>
          </div>
        ))}
        {chat.isPending && <div className="text-muted-foreground">…</div>}
      </div>
      <footer className="flex items-center gap-2 border-t px-3 py-2">
        <InputText
          value={draft}
          maxLength={2000}
          placeholder={`Message ${agent.name}…`}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') send();
          }}
          disabled={chat.isPending}
          className="min-w-0 flex-1 text-xs"
        />
        <PrimeButton icon="pi pi-send" size="small" onClick={send} disabled={!draft.trim() || chat.isPending} aria-label="Send" />
      </footer>
    </section>
  );
}
