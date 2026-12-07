import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { useLocation } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  Check,
  Copy,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { apiRequest } from '@/api/client';
import { endpoints } from '@/api/endpoints';
import { ApiError } from '@/api/errors';
import { cn } from '@/lib/utils';

interface AssistantContextSummary {
  ai?: {
    provider: string;
    model: string;
    configured: boolean;
    connected?: boolean;
    statusReason?: string | null;
  };
  product?: {
    id: string;
    name: string;
    sourceType: string;
    status: string;
    statusDetail?: string | null;
    sourceIssues?: Array<{ code: string; title: string; detail: string; severity: string }>;
  } | null;
  latestRun?: {
    workflowRunId: string;
    assessmentId?: string | null;
    status: string;
    currentStage?: string | null;
    verdict?: string | null;
    verdictReason?: string | null;
    blockedOrFailedChecks: number;
    errorEventsCount: number;
  } | null;
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  provider?: string;
  model?: string;
  llmConnected?: boolean;
  llmError?: string | null;
  suggestions?: string[];
  timestamp: string;
}

interface AssistantChatResponse {
  reply: string;
  provider: string;
  model: string;
  llmConnected: boolean;
  llmError?: string | null;
  suggestions?: string[];
  context: AssistantContextSummary;
}

const QUICK_PROMPTS = [
  'Why did my latest workflow fail or block?',
  'Explain the last error in simple English',
  'What happened step-by-step in this run?',
  'Check AI provider & source readiness',
];

function formatMessageBlocks(text: string) {
  const parts = text.split(/(```[\s\S]*?```)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('```') && part.endsWith('```')) {
      const inner = part.slice(3, -3).replace(/^[a-zA-Z0-9_-]+\n/, '');
      return (
        <pre
          key={idx}
          className="my-2 overflow-x-auto rounded-lg border border-slate-700/80 bg-slate-950/90 p-3 font-mono text-[11.5px] leading-relaxed text-emerald-300"
        >
          <code>{inner}</code>
        </pre>
      );
    }

    const lines = part.split('\n');
    return (
      <div key={idx} className="space-y-1.5">
        {lines.map((line, lIdx) => {
          const trimmed = line.trim();
          if (!trimmed) return <div key={lIdx} className="h-1" />;

          const renderInline = (raw: string) =>
            raw.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((tok, tIdx) => {
              if (tok.startsWith('`') && tok.endsWith('`')) {
                return (
                  <code
                    key={tIdx}
                    className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[11.5px] text-sky-300 border border-slate-700/60"
                  >
                    {tok.slice(1, -1)}
                  </code>
                );
              }
              if (tok.startsWith('**') && tok.endsWith('**')) {
                return (
                  <strong key={tIdx} className="font-semibold text-white">
                    {tok.slice(2, -2)}
                  </strong>
                );
              }
              return <span key={tIdx}>{tok}</span>;
            });

          if (/^[-*•]\s+/.test(trimmed)) {
            return (
              <div key={lIdx} className="flex items-start gap-2 pl-1">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-sky-400" />
                <span className="leading-relaxed">{renderInline(trimmed.replace(/^[-*•]\s+/, ''))}</span>
              </div>
            );
          }

          if (/^\d+\.\s+/.test(trimmed)) {
            const num = trimmed.match(/^(\d+)\./)?.[1];
            return (
              <div key={lIdx} className="flex items-start gap-2 pl-1">
                <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-sky-500/20 text-[10px] font-semibold text-sky-300">
                  {num}
                </span>
                <span className="leading-relaxed">{renderInline(trimmed.replace(/^\d+\.\s+/, ''))}</span>
              </div>
            );
          }

          return (
            <p key={lIdx} className="leading-relaxed">
              {renderInline(line)}
            </p>
          );
        })}
      </div>
    );
  });
}

export function AgnoAssistant() {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [ctx, setCtx] = useState<AssistantContextSummary | null>(null);
  const [chatsByProduct, setChatsByProduct] = useState<Record<string, ChatMessage[]>>(() => {
    try {
      const raw = window.localStorage.getItem('agnoguard.assistant.chats');
      return raw ? (JSON.parse(raw) as Record<string, ChatMessage[]>) : {};
    } catch {
      return {};
    }
  });
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const activeProductId = useMemo(() => {
    const match = location.pathname.match(/^\/products\/([^/]+)/);
    return match?.[1] ?? null;
  }, [location.pathname]);

  const messages = useMemo(
    () => (activeProductId ? chatsByProduct[activeProductId] ?? [] : []),
    [activeProductId, chatsByProduct],
  );

  const setMessages = useCallback(
    (updater: ChatMessage[] | ((prev: ChatMessage[]) => ChatMessage[])) => {
      if (!activeProductId) return;
      setChatsByProduct((prev) => {
        const current = prev[activeProductId] ?? [];
        const nextList = typeof updater === 'function' ? updater(current) : updater;
        const next = { ...prev, [activeProductId]: nextList };
        try {
          window.localStorage.setItem('agnoguard.assistant.chats', JSON.stringify(next));
        } catch {
          // Ignore storage quota errors
        }
        return next;
      });
    },
    [activeProductId],
  );

  const loadContext = useCallback(async (manual = false) => {
    if (!activeProductId) return;
    if (manual) setRefreshing(true);
    try {
      const data = await apiRequest<AssistantContextSummary>(
        `${endpoints.assistantContext}?product_id=${encodeURIComponent(activeProductId)}`,
      );
      setCtx(data);
    } catch {
      // Silent background telemetry poll
    } finally {
      if (manual) setRefreshing(false);
    }
  }, [activeProductId]);

  useEffect(() => {
    setCtx(null);
    if (!activeProductId) return;
    void loadContext();
    const timer = window.setInterval(() => void loadContext(), 15000);
    return () => window.clearInterval(timer);
  }, [activeProductId, loadContext]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, sending, open]);

  const [seenByProduct, setSeenByProduct] = useState<Record<string, number>>({});
  const [listening, setListening] = useState(false);
  const [voiceReply, setVoiceReply] = useState(false);
  const recognitionRef = useRef<{ stop: () => void } | null>(null);

  const uniqueIssueCount =
    Math.max(ctx?.latestRun?.blockedOrFailedChecks ?? 0, ctx?.latestRun?.errorEventsCount ?? 0) +
    (ctx?.product?.sourceIssues?.filter((i) => i.severity === 'error').length ?? 0);

  const seenCount = activeProductId ? seenByProduct[activeProductId] ?? 0 : 0;
  const unreadIssueCount = Math.max(0, uniqueIssueCount - seenCount);

  useEffect(() => {
    if (open && activeProductId && uniqueIssueCount > seenCount) {
      setSeenByProduct((prev) => ({ ...prev, [activeProductId]: uniqueIssueCount }));
    }
  }, [open, activeProductId, uniqueIssueCount, seenCount]);

  const speakText = useCallback(
    (raw: string) => {
      if (!voiceReply || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
      try {
        window.speechSynthesis.cancel();
        const plain = raw.replace(/[*`#>_]/g, '').slice(0, 500);
        const utter = new SpeechSynthesisUtterance(plain);
        window.speechSynthesis.speak(utter);
      } catch {
        // Ignore TTS errors
      }
    },
    [voiceReply],
  );

  const toggleVoiceInput = () => {
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const w = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
        stop: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        interimResults: boolean;
        onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
        stop: () => void;
      };
    };
    const SR = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!SR) return;
    const rec = new SR();
    rec.lang = 'en-US';
    rec.interimResults = false;
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript?.trim();
      if (transcript) {
        void sendMessage(transcript);
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  };

  const sendMessage = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim();
    if (!text || sending) return;

    const userMsg: ChatMessage = {
      id: `u_${Date.now()}`,
      role: 'user',
      content: text,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    setMessages((prev) => [...prev, userMsg]);
    if (!textOverride) setInput('');
    setSending(true);

    try {
      const res = await apiRequest<AssistantChatResponse>(endpoints.assistantChat, {
        method: 'POST',
        body: {
          message: text,
          history: messages.slice(-8).map((m) => ({ role: m.role, content: m.content })),
          productId: activeProductId ?? ctx?.product?.id ?? null,
          assessmentId: ctx?.latestRun?.assessmentId ?? null,
          workflowRunId: ctx?.latestRun?.workflowRunId ?? null,
        },
      });
      setCtx(res.context);
      speakText(res.reply);
      setMessages((prev) => [
        ...prev,
        {
          id: `a_${Date.now()}`,
          role: 'assistant',
          content: res.reply,
          provider: res.provider,
          model: res.model,
          llmConnected: res.llmConnected,
          llmError: res.llmError,
          suggestions: res.suggestions ?? [],
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);
    } catch (err) {
      const isRouteMissing = err instanceof ApiError && err.status === 404;
      const msg = err instanceof Error ? err.message : 'Unable to reach AgnoGuard AI.';
      setMessages((prev) => [
        ...prev,
        {
          id: `e_${Date.now()}`,
          role: 'assistant',
          content: isRouteMissing
            ? '⚠️ **Backend Restart Required** — The running backend on port `8000` has not loaded `/api/v1/assistant/chat` yet (`404 Not Found`). Run `stop-agnoguard.cmd` then `start-agnoguard.cmd` and refresh.'
            : `⚠️ **LLM Not Connected** (${msg})`,
          llmConnected: false,
          llmError: msg,
          suggestions: QUICK_PROMPTS.slice(0, 3),
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void sendMessage();
    }
  };

  const copyMessage = async (id: string, content: string) => {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // Ignore clipboard permission errors
    }
  };

  if (!activeProductId) {
    return null;
  }

  return (
    <>
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          title="AgnoGuard AI Assistant"
          aria-label="Open AgnoGuard AI Assistant"
          className={cn(
            'group fixed bottom-5 right-5 z-50 flex h-[54px] w-[54px] items-center justify-center rounded-2xl',
            'border border-sky-400/35 bg-slate-950/95 text-white shadow-[0_14px_38px_-8px_rgba(14,165,233,0.6)]',
            'backdrop-blur-xl transition-all duration-200 hover:-translate-y-0.5 hover:scale-105 hover:border-sky-400/70 hover:shadow-[0_18px_46px_-8px_rgba(14,165,233,0.75)]',
          )}
        >
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-sky-500 via-indigo-500 to-emerald-400 shadow-inner">
            <svg viewBox="0 0 24 24" className="h-5 w-5 text-white" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2.5 4.5 5.8v5.5c0 4.9 3.2 9.4 7.5 10.7 4.3-1.3 7.5-5.8 7.5-10.7V5.8L12 2.5Z" />
              <path d="M9.5 11.5h.01M14.5 11.5h.01" strokeWidth="2.4" />
              <path d="M9.5 15c.8.8 1.6 1.1 2.5 1.1s1.7-.3 2.5-1.1" />
            </svg>
          </span>
          <span
            className={cn(
              'absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full ring-2 ring-slate-950',
              ctx?.ai?.connected === false ? 'bg-rose-500' : 'bg-emerald-400',
            )}
          />
          {unreadIssueCount > 0 && (
            <span className="absolute -right-1.5 -top-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-slate-950 ring-2 ring-slate-950">
              {unreadIssueCount > 9 ? '9+' : unreadIssueCount}
            </span>
          )}
        </button>
      )}

      {open && (
        <aside
          aria-label="AgnoGuard AI Assistant"
          className={cn(
            'fixed bottom-5 right-5 z-50 flex flex-col overflow-hidden rounded-2xl border border-slate-700/80',
            'bg-slate-950/95 text-slate-100 shadow-[0_28px_80px_-15px_rgba(0,0,0,0.85)] backdrop-blur-2xl transition-all duration-200',
            expanded ? 'h-[min(86vh,760px)] w-[min(92vw,640px)]' : 'h-[min(80vh,620px)] w-[min(92vw,440px)]',
          )}
        >
          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-800/90 bg-gradient-to-r from-slate-900 via-slate-900 to-sky-950/40 px-4 py-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-sky-500 via-indigo-500 to-emerald-400 shadow-lg shadow-sky-500/20">
                <Bot className="h-5 w-5 text-white" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold tracking-tight text-white">AgnoGuard</h2>
                  {ctx?.ai && (
                    <span
                      className={cn(
                        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium',
                        ctx.ai.connected === false
                          ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                          : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300',
                      )}
                    >
                      <span
                        className={cn(
                          'h-1.5 w-1.5 rounded-full',
                          ctx.ai.connected === false ? 'bg-rose-400' : 'bg-emerald-400',
                        )}
                      />
                      {ctx.ai.connected === false
                        ? 'LLM Not Connected'
                        : `${ctx.ai.provider} · ${ctx.ai.model}`}
                    </span>
                  )}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                title={voiceReply ? 'Mute voice replies' : 'Speak replies aloud'}
                onClick={() => setVoiceReply((v) => !v)}
                className={cn(
                  'rounded-lg p-1.5 transition hover:bg-slate-800 hover:text-white',
                  voiceReply ? 'text-sky-400' : 'text-slate-400',
                )}
              >
                {voiceReply ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                title="Refresh live telemetry"
                disabled={refreshing}
                onClick={() => void loadContext(true)}
                className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white disabled:opacity-50"
              >
                <RefreshCw className={cn('h-3.5 w-3.5', refreshing && 'animate-spin text-sky-400')} />
              </button>
              <button
                type="button"
                title={expanded ? 'Compact view' : 'Expand view'}
                onClick={() => setExpanded((e) => !e)}
                className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
              >
                {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
              </button>
              {messages.length > 0 && (
                <button
                  type="button"
                  title="Clear chat"
                  onClick={() => setMessages([])}
                  className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-rose-300"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                type="button"
                title="Close"
                onClick={() => setOpen(false)}
                className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Conversation Body */}
          <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
            {messages.length === 0 ? (
              <div className="space-y-4 py-2">
                <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                  <div className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-sky-300">
                    <Sparkles className="h-3.5 w-3.5" />
                    Ask anything about your workflow
                  </div>
                  <p className="text-xs leading-relaxed text-slate-300">
                    I automatically inspect your active product, uploaded source vs. repository status, agent timeline
                    events, blocked checks, and backend logs — and explain what happened in plain English.
                  </p>
                </div>

                <div className="space-y-2">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">
                    Quick Diagnostics
                  </div>
                  <div className="grid grid-cols-1 gap-2">
                    {QUICK_PROMPTS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => void sendMessage(q)}
                        className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/50 px-3 py-2.5 text-left text-xs text-slate-200 transition hover:border-sky-500/40 hover:bg-slate-800/80"
                      >
                        <span>{q}</span>
                        <Send className="h-3 w-3 shrink-0 text-sky-400" />
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              messages.map((m, idx) => {
                const isLastAssistant = m.role === 'assistant' && idx === messages.length - 1;
                const chips = m.suggestions && m.suggestions.length > 0 ? m.suggestions : [];
                return (
                  <div
                    key={m.id}
                    className={cn('flex flex-col gap-1', m.role === 'user' ? 'items-end' : 'items-start')}
                  >
                    {m.role === 'assistant' && m.llmConnected === false && (
                      <div className="mb-0.5 inline-flex items-center gap-1.5 rounded-md border border-rose-500/35 bg-rose-500/10 px-2 py-0.5 text-[10px] font-medium text-rose-300">
                        <AlertTriangle className="h-3 w-3" />
                        <span>LLM Not Connected · Showing direct telemetry summary</span>
                      </div>
                    )}
                    <div
                      className={cn(
                        'max-w-[90%] rounded-2xl px-3.5 py-2.5 text-xs',
                        m.role === 'user'
                          ? 'bg-gradient-to-br from-sky-600 to-indigo-600 text-white shadow-md'
                          : 'border border-slate-800 bg-slate-900/90 text-slate-200 shadow-sm',
                      )}
                    >
                      {m.role === 'user' ? (
                        <p className="whitespace-pre-wrap leading-relaxed">{m.content}</p>
                      ) : (
                        formatMessageBlocks(m.content)
                      )}
                    </div>
                    <div className="flex items-center gap-2 px-1 text-[10px] text-slate-500">
                      <span>{m.timestamp}</span>
                      {m.role === 'assistant' && (
                        <button
                          type="button"
                          onClick={() => void copyMessage(m.id, m.content)}
                          className="inline-flex items-center gap-1 text-slate-400 hover:text-white"
                        >
                          {copiedId === m.id ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                          <span>{copiedId === m.id ? 'Copied' : 'Copy'}</span>
                        </button>
                      )}
                    </div>
                    {isLastAssistant && chips.length > 0 && !sending && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {chips.map((s) => (
                          <button
                            key={s}
                            type="button"
                            onClick={() => void sendMessage(s)}
                            className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-[11px] text-sky-200 transition hover:border-sky-400/60 hover:bg-sky-500/20"
                          >
                            {s}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}

            {sending && (
              <div className="flex items-start gap-2">
                <div className="rounded-2xl border border-slate-800 bg-slate-900/90 px-4 py-3 text-xs text-slate-300">
                  <div className="flex items-center gap-2">
                    <span className="flex gap-1">
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-400 [animation-delay:-0.2s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-400 [animation-delay:-0.1s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-400" />
                    </span>
                    <span>Analyzing live workflow telemetry...</span>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Composer */}
          <div className="border-t border-slate-800/90 bg-slate-900/80 p-3">
            <div className="flex items-end gap-2 rounded-xl border border-slate-700/80 bg-slate-950/90 p-2 focus-within:border-sky-500/60">
              <textarea
                rows={2}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                className="max-h-28 min-h-[38px] flex-1 resize-none bg-transparent px-1.5 py-1 text-xs text-slate-100 focus:outline-none"
              />
              <button
                type="button"
                onClick={toggleVoiceInput}
                title={listening ? 'Stop listening' : 'Voice command'}
                className={cn(
                  'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border transition',
                  listening
                    ? 'border-rose-500/60 bg-rose-500/20 text-rose-300 animate-pulse'
                    : 'border-slate-700/80 bg-slate-900 text-slate-300 hover:border-sky-500/50 hover:text-white',
                )}
              >
                {listening ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                disabled={!input.trim() || sending}
                onClick={() => void sendMessage()}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-500 text-white transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-40"
                title="Send"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </aside>
      )}
    </>
  );
}
