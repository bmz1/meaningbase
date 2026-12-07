import { useChat } from '@ai-sdk/react'
import { DefaultChatTransport, type UIMessage, isTextUIPart } from 'ai'
import {
  AlertCircle,
  ArrowDown,
  BarChart3,
  BookOpen,
  Maximize2,
  MessageSquareText,
  Minimize2,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Table2,
  X,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AssistantMessage,
  type FeedbackRating,
  answerSqlOf,
} from '~/components/chat/assistant-message'
import { PromptForm } from '~/components/chat/prompt-form'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import { createGoldenQueryFn } from '~/server/api'

interface SuggestedPrompt {
  title: string
  subtitle: string
  prompt: string
  badge: string
  icon: typeof BarChart3
}

const STARTER_PROMPTS: Array<SuggestedPrompt> = [
  {
    title: 'Delay Analysis Chart',
    subtitle: 'Bar chart of average delay minutes by reason',
    prompt: 'What are the average flight delay minutes by delay reason?',
    badge: 'ClickHouse · Bar Chart',
    icon: BarChart3,
  },
  {
    title: 'First Class At-Risk Connections',
    subtitle: 'Multi-hop booking + segment + airport rule join',
    prompt: 'What first class bookings have at-risk connections?',
    badge: 'Postgres · Rule Table',
    icon: Table2,
  },
  {
    title: 'Platform Gross Margin & MRR',
    subtitle: 'Visible to your team, hidden from customers',
    prompt: 'Show platform gross margin and MRR by airline',
    badge: 'Access rules',
    icon: ShieldCheck,
  },
  {
    title: 'Bookings Count Summary',
    subtitle: 'Quick KPI metric of total bookings by cabin class',
    prompt: 'Compare total bookings count and average fare by cabin class',
    badge: 'Postgres · Bar Chart',
    icon: Sparkles,
  },
]

const MODEL_EXPLORATION_PROMPTS: Array<SuggestedPrompt> = [
  {
    title: 'What can I ask?',
    subtitle: 'Explore the metrics and topics available to you',
    prompt: 'What kinds of questions can I ask about this data?',
    badge: 'Explore',
    icon: MessageSquareText,
  },
  {
    title: 'Certified metrics',
    subtitle: 'List the definitions and KPIs available here',
    prompt: 'Which certified metrics does this model define?',
    badge: 'Explore',
    icon: BookOpen,
  },
]

function startersFor(
  versionId: string | undefined,
  starterQuestions: ReadonlyArray<string>,
  mode: 'internal' | 'b2b2b',
): Array<SuggestedPrompt> {
  if (!versionId && starterQuestions.length === 0) {
    return mode === 'b2b2b'
      ? STARTER_PROMPTS.filter((item) => item.badge !== 'Access rules')
      : STARTER_PROMPTS
  }
  const examples = starterQuestions.slice(0, 4).map((question) => ({
    title: question,
    subtitle: 'Verified question',
    prompt: question,
    badge: 'Verified',
    icon: Sparkles,
  }))
  if (examples.length >= 4) return examples
  return [...examples, ...MODEL_EXPLORATION_PROMPTS].slice(0, 4)
}

function textOf(message: UIMessage): string {
  return message.parts
    .filter(isTextUIPart)
    .map((part) => part.text)
    .join('\n')
    .trim()
}

export interface EmbedHeaderConfig {
  title: string
  subtitle?: string
  tenantBadge?: string
  logoUrl?: string
  expanded?: boolean
  onToggleExpand?: () => void
  onClose?: () => void
}

export function VercelChat({
  embedToken,
  tenant,
  sourceId,
  dialect,
  versionId,
  sourceLabel,
  starterQuestions = [],
  allowSaveExample = false,
  onAnswered,
  onAuthError,
  hideSql = false,
  hideTrace = false,
  compact = false,
  welcomeTitle,
  welcomeMessage,
  placeholder,
  showBranding = false,
  embedHeader,
  className,
}: {
  embedToken?: string
  tenant?: string
  /** Bound source id & dialect, required to save verified examples from chat. */
  sourceId?: string
  dialect?: 'postgres' | 'clickhouse'
  /** Published or draft model version to bind the conversation to; omitted means the sample airline. */
  versionId?: string
  sourceLabel?: string
  starterQuestions?: ReadonlyArray<string>
  allowSaveExample?: boolean
  onAnswered?: (summary: { question: string; sql: string }) => void
  onAuthError?: () => void
  /** White-label controls for customer-facing embeds. */
  hideSql?: boolean
  hideTrace?: boolean
  compact?: boolean
  welcomeTitle?: string
  welcomeMessage?: string
  placeholder?: string
  showBranding?: boolean
  embedHeader?: EmbedHeaderConfig
  /** Sizing for the chat panel; defaults to a viewport-based height. */
  className?: string
}) {
  const mode = embedToken ? 'b2b2b' : 'internal'
  const activeTenant = tenant ?? 'Customer'
  const starters = startersFor(versionId, starterQuestions, mode)
  const [input, setInput] = useState('')
  const [isAtBottom, setIsAtBottom] = useState(true)
  const scrollRef = useRef<HTMLDivElement>(null)
  const lastReportedIdRef = useRef<string | null>(null)
  const lastUserPromptRef = useRef<string>('')

  // Dynamic headers ref so DefaultChatTransport sends tenant JWT + bound version without overriding workspace Settings decision model
  const headersRef = useRef<Record<string, string>>({})
  headersRef.current = {
    ...(embedToken ? { 'X-Embed-Token': embedToken } : {}),
    ...(versionId ? { 'X-Ontology-Version': versionId } : {}),
  }

  const transport = useMemo(
    () =>
      new DefaultChatTransport<UIMessage>({
        api: '/api/chat',
        headers: () => headersRef.current,
      }),
    [],
  )

  // Isolate chat thread per model version, mode & tenant so B2B2B contexts never mix
  const chatId = `meaningbase-${versionId ?? 'sample'}-${mode}-${mode === 'b2b2b' ? activeTenant : 'internal'}`

  const { messages, sendMessage, status, stop, error, setMessages, clearError } = useChat({
    id: chatId,
    transport,
  })

  const isStreaming = status === 'submitted' || status === 'streaming'

  useEffect(() => {
    if (!error || !onAuthError) return
    if (/\b401\b|expired|unauthorized|invalid.*token/i.test(error.message)) {
      onAuthError()
    }
  }, [error, onAuthError])

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'smooth') => {
    const el = scrollRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior })
    setIsAtBottom(true)
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el && isAtBottom) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages, isStreaming, isAtBottom])

  useEffect(() => {
    if (!onAnswered || isStreaming || messages.length === 0) return
    const last = messages[messages.length - 1]
    if (!last || last.role !== 'assistant' || lastReportedIdRef.current === last.id) return
    const sql = answerSqlOf(last)
    if (!sql) return
    const userMsg = [...messages]
      .slice(0, messages.length - 1)
      .reverse()
      .find((m) => m.role === 'user')
    lastReportedIdRef.current = last.id
    onAnswered({ question: userMsg ? textOf(userMsg) : '', sql })
  }, [isStreaming, messages, onAnswered])

  async function saveVerifiedExample(
    message: UIMessage,
    executionMode: 'internal' | 'b2b2b',
    index: number,
  ): Promise<boolean> {
    if (!sourceId || !versionId) return false
    const sql = answerSqlOf(message)
    if (!sql) return false
    const question = messages
      .slice(0, index)
      .reverse()
      .find((m) => m.role === 'user')
    const questionText = (question ? textOf(question) : '').trim()
    if (!questionText) return false
    try {
      const result = await createGoldenQueryFn({
        data: {
          sourceId,
          versionId,
          question: questionText.slice(0, 2000),
          certifiedSql: sql,
          dialect: dialect ?? 'postgres',
          executionMode,
        },
      })
      return result.ok
    } catch {
      return false
    }
  }

  async function sendFeedback(
    message: UIMessage,
    rating: FeedbackRating,
    index: number,
  ): Promise<boolean> {
    const question = messages
      .slice(0, index)
      .reverse()
      .find((m) => m.role === 'user')
    try {
      const res = await fetch('/api/chat-feedback', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(embedToken ? { 'X-Embed-Token': embedToken } : {}),
        },
        body: JSON.stringify({
          message_id: message.id,
          rating,
          question: (question ? textOf(question) : '').slice(0, 4000) || '(no question)',
          sql: answerSqlOf(message),
          version_id: versionId ?? null,
        }),
      })
      return res.ok
    } catch {
      return false
    }
  }

  function handleSubmit(overrideText?: string) {
    const text = (overrideText ?? input).trim()
    if (!text || isStreaming) return
    clearError()
    lastUserPromptRef.current = text
    setIsAtBottom(true)
    void sendMessage({ text })
    if (!overrideText) setInput('')
  }

  function handleClear() {
    clearError()
    setMessages([])
    setIsAtBottom(true)
  }

  function handleScroll() {
    const el = scrollRef.current
    if (!el) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    setIsAtBottom(distanceFromBottom < 80)
  }

  const isEmbeddedSurface = Boolean(embedHeader)

  return (
    <div
      className={cn(
        'relative flex flex-col overflow-hidden bg-background text-foreground',
        // Embedded uses (e.g. the customer preview) get a frame; full-page chat stays frameless.
        className ?? 'h-[calc(100vh-8.5rem)] min-h-[560px] rounded-xl border border-border',
      )}
    >
      {/* Optional Embedded Surface Header (Drawer / Popup / Branded Inline) */}
      {embedHeader && (
        <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border bg-card/90 px-4 py-3 backdrop-blur-xs">
          <div className="flex min-w-0 items-center gap-2.5">
            {embedHeader.logoUrl ? (
              <img
                src={embedHeader.logoUrl}
                alt=""
                className="h-7 w-7 shrink-0 rounded-lg border border-border object-cover"
              />
            ) : (
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-xs">
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              </div>
            )}
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="truncate text-sm font-semibold tracking-tight">
                  {embedHeader.title}
                </h2>
                {embedHeader.tenantBadge && (
                  <span className="hidden max-w-28 truncate rounded-full border border-border bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground sm:inline-block">
                    {embedHeader.tenantBadge}
                  </span>
                )}
              </div>
              {embedHeader.subtitle && (
                <p className="truncate text-[11px] text-muted-foreground">{embedHeader.subtitle}</p>
              )}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            {messages.length > 0 && !isStreaming && (
              <button
                type="button"
                onClick={handleClear}
                title="New conversation"
                aria-label="New conversation"
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            )}
            {embedHeader.onToggleExpand && (
              <button
                type="button"
                onClick={embedHeader.onToggleExpand}
                title={embedHeader.expanded ? 'Compact view' : 'Expand view'}
                aria-label={embedHeader.expanded ? 'Compact view' : 'Expand view'}
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                {embedHeader.expanded ? (
                  <Minimize2 className="h-3.5 w-3.5" />
                ) : (
                  <Maximize2 className="h-3.5 w-3.5" />
                )}
              </button>
            )}
            {embedHeader.onClose && (
              <button
                type="button"
                onClick={embedHeader.onClose}
                title="Close"
                aria-label="Close"
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </header>
      )}

      {/* Scrollable Conversation Area */}
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className={cn('relative flex-1 overflow-y-auto', compact ? 'px-3.5 py-4' : 'px-4 py-6')}
      >
        <div
          className={cn(
            'mx-auto flex min-h-full flex-col',
            compact ? 'max-w-2xl gap-4' : 'max-w-4xl gap-6',
          )}
        >
          {messages.length === 0 ? (
            <div
              className={cn(
                'flex flex-1 flex-col items-center justify-center text-center',
                compact ? 'py-5' : 'py-10',
              )}
            >
              <div
                className={cn(
                  'mb-3 flex items-center justify-center rounded-2xl bg-primary/10 text-primary',
                  compact ? 'h-10 w-10' : 'h-11 w-11',
                )}
              >
                <Sparkles className="h-5 w-5" />
              </div>
              <h2 className={cn('font-semibold tracking-tight', compact ? 'text-base' : 'text-xl')}>
                {welcomeTitle || 'Ask a question about your data'}
              </h2>
              <p
                className={cn(
                  'mt-1.5 text-muted-foreground',
                  compact ? 'max-w-sm text-xs leading-relaxed' : 'max-w-xl text-sm',
                )}
              >
                {welcomeMessage ||
                  (isEmbeddedSurface
                    ? 'Ask in plain English for instant charts, KPIs, and tables—strictly scoped to your account.'
                    : "Answers use your reviewed business definitions and respect who can see what. If a question is ambiguous, you'll be asked to clarify. Follow-ups build on earlier answers.")}
              </p>
              {!isEmbeddedSurface && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {mode === 'b2b2b'
                    ? `Viewing as customer: ${activeTenant}`
                    : 'Full workspace access'}
                </p>
              )}

              {/* Starter Prompt Cards */}
              <div
                className={cn(
                  'grid w-full text-left',
                  compact
                    ? 'mt-5 max-w-md grid-cols-1 gap-2'
                    : 'mt-8 max-w-2xl grid-cols-1 gap-2 sm:grid-cols-2',
                )}
              >
                {starters.map((item) => {
                  const Icon = item.icon
                  return (
                    <button
                      key={item.title}
                      type="button"
                      onClick={() => handleSubmit(item.prompt)}
                      className={cn(
                        'group flex items-start gap-3 rounded-xl border border-border/70 bg-card/70 text-left transition-all hover:border-ring/50 hover:bg-muted/60',
                        compact ? 'px-3 py-2.5' : 'px-4 py-3',
                      )}
                    >
                      <Icon className="mt-0.5 h-4 w-4 shrink-0 text-primary/80 group-hover:text-primary" />
                      <span className="min-w-0">
                        <span
                          className={cn(
                            'block font-medium',
                            compact ? 'text-xs leading-snug' : 'text-sm',
                          )}
                        >
                          {item.title}
                        </span>
                        <span className="mt-0.5 block text-[11px] text-muted-foreground">
                          {item.subtitle}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
            </div>
          ) : (
            messages.map((message, index) => (
              <div
                key={message.id}
                className={
                  message.role === 'user'
                    ? 'flex justify-end'
                    : cn('flex items-start', compact ? 'gap-2.5' : 'gap-3')
                }
              >
                {message.role === 'assistant' && (
                  <div
                    className={cn(
                      'mt-0.5 flex shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary',
                      compact ? 'h-6 w-6' : 'h-7 w-7',
                    )}
                  >
                    <Sparkles className={compact ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
                  </div>
                )}

                {message.role === 'assistant' ? (
                  <AssistantMessage
                    message={message}
                    streaming={isStreaming && index === messages.length - 1}
                    showFollowUps={index === messages.length - 1}
                    onAsk={(question) => handleSubmit(question)}
                    onFeedback={(answer, rating) => sendFeedback(answer, rating, index)}
                    onSaveExample={
                      allowSaveExample && mode === 'internal' && sourceId && versionId
                        ? (answer, executionMode) =>
                            saveVerifiedExample(answer, executionMode, index)
                        : undefined
                    }
                    hideSql={hideSql}
                    hideTrace={hideTrace}
                    compact={compact}
                  />
                ) : (
                  <div
                    className={cn(
                      'max-w-[85%] whitespace-pre-wrap rounded-2xl bg-primary text-primary-foreground shadow-xs',
                      compact
                        ? 'px-3.5 py-2 text-xs leading-relaxed'
                        : 'px-4 py-2.5 text-sm leading-relaxed',
                    )}
                  >
                    {textOf(message)}
                  </div>
                )}
              </div>
            ))
          )}

          {error && (
            <div className="flex items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-xs text-red-900 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200">
              <div className="flex items-start gap-2.5">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="space-y-1">
                  <p className="font-semibold">Couldn't complete that answer</p>
                  <p className="opacity-90">{error.message}</p>
                </div>
              </div>
              {lastUserPromptRef.current && !isStreaming && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-7 shrink-0 text-xs"
                  onClick={() => handleSubmit(lastUserPromptRef.current)}
                >
                  <RefreshCw className="h-3 w-3" />
                  Retry
                </Button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Floating Jump-to-Latest Pill when user scrolls up */}
      {!isAtBottom && messages.length > 0 && (
        <div className="pointer-events-none absolute inset-x-0 bottom-24 z-10 flex justify-center">
          <button
            type="button"
            onClick={() => scrollToBottom('smooth')}
            className="pointer-events-auto inline-flex items-center gap-1.5 rounded-full border border-border bg-card/95 px-3 py-1 text-xs font-medium text-foreground shadow-md backdrop-blur-xs transition-transform hover:scale-105"
          >
            <ArrowDown className="h-3 w-3" />
            Jump to latest
          </button>
        </div>
      )}

      {/* Bottom Sticky Prompt Composer */}
      <div className={cn('shrink-0', compact ? 'px-3 pt-1.5 pb-2.5' : 'px-4 pt-2 pb-2')}>
        <div className={cn('mx-auto', compact ? 'max-w-2xl' : 'max-w-4xl')}>
          <PromptForm
            value={input}
            onChange={setInput}
            onSubmit={() => handleSubmit()}
            onStop={() => void stop()}
            onClear={handleClear}
            isStreaming={isStreaming}
            hasMessages={messages.length > 0}
            scope={sourceLabel ?? (mode === 'b2b2b' ? activeTenant : 'Sample airline data')}
            placeholder={placeholder}
            compact={compact}
            hideScope={isEmbeddedSurface}
            hideClear={isEmbeddedSurface}
          />
          {showBranding && (
            <p className="mt-1.5 text-center text-[10px] text-muted-foreground/80">
              Governed analytics by{' '}
              <span className="font-medium text-muted-foreground">meaningbase</span>
            </p>
          )}
        </div>
      </div>
    </div>
  )
}
