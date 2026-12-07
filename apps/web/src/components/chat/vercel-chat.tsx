import { useChat } from '@ai-sdk/react'
import { DefaultChatTransport, type UIMessage, isTextUIPart } from 'ai'
import {
  AlertCircle,
  BarChart3,
  BookOpen,
  MessageSquareText,
  ShieldCheck,
  Sparkles,
  Table2,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AssistantMessage,
  type FeedbackRating,
  answerSqlOf,
} from '~/components/chat/assistant-message'
import { PromptForm } from '~/components/chat/prompt-form'
import { Badge } from '~/components/ui/badge'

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
    subtitle: 'Tour the business concepts in this model',
    prompt: 'What kinds of questions can I ask about this data?',
    badge: 'Explore',
    icon: MessageSquareText,
  },
  {
    title: 'Certified metrics',
    subtitle: 'List the metrics you can rely on',
    prompt: 'Which certified metrics does this model define?',
    badge: 'Explore',
    icon: BookOpen,
  },
]

function startersFor(
  versionId: string | undefined,
  starterQuestions: ReadonlyArray<string>,
): Array<SuggestedPrompt> {
  if (!versionId) return STARTER_PROMPTS
  const examples = starterQuestions.slice(0, 2).map((question) => ({
    title: question,
    subtitle: 'Verified example question',
    prompt: question,
    badge: 'Verified',
    icon: Sparkles,
  }))
  return [...examples, ...MODEL_EXPLORATION_PROMPTS]
}

function textOf(message: UIMessage): string {
  return message.parts
    .filter(isTextUIPart)
    .map((part) => part.text)
    .join('\n')
    .trim()
}

export function VercelChat({
  embedToken,
  tenant,
  versionId,
  sourceLabel,
  starterQuestions = [],
}: {
  embedToken?: string
  tenant?: string
  /** Published model version to bind the conversation to; omitted means the sample airline. */
  versionId?: string
  sourceLabel?: string
  starterQuestions?: ReadonlyArray<string>
}) {
  const mode = embedToken ? 'b2b2b' : 'internal'
  const activeTenant = tenant ?? 'Customer'
  const starters = startersFor(versionId, starterQuestions)
  const [input, setInput] = useState('')
  const decisionModel = 'gemini-decision-1'
  const scrollRef = useRef<HTMLDivElement>(null)

  // Dynamic headers ref so DefaultChatTransport always sends current tenant JWT + Decision model
  const headersRef = useRef<Record<string, string>>({})
  headersRef.current = {
    'X-Decision-Model': decisionModel,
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
  const chatId = `ontosql-${versionId ?? 'sample'}-${mode}-${mode === 'b2b2b' ? activeTenant : 'internal'}`

  const { messages, sendMessage, status, stop, error, setMessages, clearError } = useChat({
    id: chatId,
    transport,
  })

  const isStreaming = status === 'submitted' || status === 'streaming'

  useEffect(() => {
    const el = scrollRef.current
    if (el) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages, isStreaming])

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
    void sendMessage({ text })
    if (!overrideText) setInput('')
  }

  return (
    <div className="flex h-[calc(100vh-8.5rem)] min-h-[560px] flex-col overflow-hidden rounded-xl border border-border bg-background">
      {/* Scrollable Conversation Area */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-6 lg:px-8">
        <div className="mx-auto max-w-4xl space-y-6">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 text-center">
              <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-border bg-muted/50">
                <Sparkles className="h-6 w-6 text-foreground" />
              </div>
              <div className="flex items-center gap-2">
                <Badge variant={mode === 'b2b2b' ? 'warning' : 'info'}>
                  {mode === 'b2b2b'
                    ? `Viewing as customer: ${activeTenant}`
                    : 'Full workspace access'}
                </Badge>
              </div>
              <h2 className="mt-3 text-xl font-semibold tracking-tight">
                Ask a question about your data
              </h2>
              <p className="mt-1.5 max-w-xl text-sm text-muted-foreground">
                Answers use your reviewed business definitions and respect who can see what. If a
                question is ambiguous, you'll be asked to clarify. Follow-ups build on earlier
                answers.
              </p>

              {/* Starter Prompt Cards */}
              <div className="mt-8 grid w-full grid-cols-1 gap-3 text-left sm:grid-cols-2">
                {starters.map((item) => {
                  const Icon = item.icon
                  return (
                    <button
                      key={item.title}
                      type="button"
                      onClick={() => handleSubmit(item.prompt)}
                      className="group flex flex-col justify-between gap-2 rounded-xl border border-border bg-card p-4 text-left transition-all hover:border-ring hover:shadow-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-2 text-xs font-semibold">
                          <Icon className="h-3.5 w-3.5 text-muted-foreground group-hover:text-foreground" />
                          {item.title}
                        </span>
                        <Badge variant="outline" className="text-[10px]">
                          {item.badge}
                        </Badge>
                      </div>
                      <p className="text-xs text-muted-foreground">{item.subtitle}</p>
                    </button>
                  )
                })}
              </div>
            </div>
          ) : (
            messages.map((message, index) => (
              <div
                key={message.id}
                className={message.role === 'user' ? 'flex justify-end' : 'flex items-start gap-3'}
              >
                {message.role === 'assistant' && (
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-border bg-muted/60">
                    <Sparkles className="h-3.5 w-3.5 text-foreground" />
                  </div>
                )}

                {message.role === 'assistant' ? (
                  <AssistantMessage
                    message={message}
                    streaming={isStreaming && index === messages.length - 1}
                    showFollowUps={index === messages.length - 1}
                    onAsk={(question) => handleSubmit(question)}
                    onFeedback={(answer, rating) => sendFeedback(answer, rating, index)}
                  />
                ) : (
                  <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl bg-primary px-4 py-2.5 text-sm leading-relaxed text-primary-foreground shadow-xs">
                    {textOf(message)}
                  </div>
                )}
              </div>
            ))
          )}

          {error && (
            <div className="flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-900">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="space-y-1">
                <p className="font-semibold">Chat stream error</p>
                <p>{error.message}</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Bottom Sticky Prompt Composer (shadcn chatbot-template pattern) */}
      <div className="border-t border-border bg-background/95 px-4 py-3 backdrop-blur lg:px-8">
        <div className="mx-auto max-w-4xl">
          <PromptForm
            value={input}
            onChange={setInput}
            onSubmit={() => handleSubmit()}
            onStop={() => void stop()}
            onClear={() => {
              clearError()
              setMessages([])
            }}
            isStreaming={isStreaming}
            hasMessages={messages.length > 0}
            scope={sourceLabel ?? (mode === 'b2b2b' ? activeTenant : 'Sample airline data')}
          />
        </div>
      </div>
    </div>
  )
}
