import { type UIMessage, getToolName, isTextUIPart, isToolUIPart } from 'ai'
import {
  BookmarkCheck,
  BookmarkPlus,
  Check,
  ChevronRight,
  Copy,
  Loader2,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { ChatMarkdown } from '~/components/chat/chat-markdown'
import {
  type ExecuteGovernedSqlOutput,
  type GoldenExampleItem,
  GoldenExamplesCard,
  GovernedSqlResultCard,
  InspectOntologyCard,
  type InspectOntologyOutput,
} from '~/components/chat/generative-ui'
import { OntologyToolStep, isOntologyExplorationTool } from '~/components/chat/ontology-tool-step'
import { cn } from '~/lib/utils'

type Part = UIMessage['parts'][number]

interface ToolPartView {
  state: string
  input?: Record<string, unknown>
  output?: unknown
  errorText?: string
}

const ANSWER_TOOL = 'execute_governed_sql'
const FOLLOW_UP_TOOL = 'suggest_follow_ups'

export type FeedbackRating = 'up' | 'down'

function toolName(part: Part): string | null {
  return isToolUIPart(part) ? getToolName(part) : null
}

function renderTool(
  part: Part,
  key: number,
  options: { hideSql: boolean; compact: boolean },
): ReactNode {
  const name = toolName(part)
  if (!name) return null
  const view = part as unknown as ToolPartView
  if (isOntologyExplorationTool(name)) {
    return (
      <OntologyToolStep
        key={key}
        tool={name}
        state={view.state}
        input={view.input}
        output={view.output}
        errorText={view.errorText}
      />
    )
  }
  if (name === 'inspect_ontology') {
    return (
      <InspectOntologyCard
        key={key}
        state={view.state}
        output={view.output as InspectOntologyOutput | undefined}
        errorText={view.errorText}
      />
    )
  }
  if (name === ANSWER_TOOL) {
    return (
      <GovernedSqlResultCard
        key={key}
        state={view.state}
        input={view.input}
        output={view.output as ExecuteGovernedSqlOutput | undefined}
        errorText={view.errorText}
        hideSql={options.hideSql}
        compact={options.compact}
      />
    )
  }
  if (name === 'list_golden_examples') {
    return (
      <GoldenExamplesCard
        key={key}
        state={view.state}
        output={view.output as Array<GoldenExampleItem> | undefined}
      />
    )
  }
  return null
}

function followUpsOf(parts: ReadonlyArray<Part>): Array<string> {
  for (let i = parts.length - 1; i >= 0; i -= 1) {
    const part = parts[i]
    if (toolName(part) !== FOLLOW_UP_TOOL) continue
    const output = (part as unknown as ToolPartView).output as { questions?: unknown } | undefined
    if (Array.isArray(output?.questions)) {
      return output.questions.filter((q): q is string => typeof q === 'string' && q.trim() !== '')
    }
  }
  return []
}

/** The SQL of the last answer in a message, for feedback. */
export function answerSqlOf(message: UIMessage): string | null {
  for (let i = message.parts.length - 1; i >= 0; i -= 1) {
    const part = message.parts[i]
    if (toolName(part) !== ANSWER_TOOL) continue
    const output = (part as unknown as ToolPartView).output as ExecuteGovernedSqlOutput | undefined
    return output?.guarded_sql ?? output?.generated_sql ?? null
  }
  return null
}

function isAnsweredQuery(part: Part): boolean {
  const output = (part as unknown as ToolPartView).output as ExecuteGovernedSqlOutput | undefined
  return output?.status === 'answered'
}

/**
 * Splits a reply into the answer (result cards and the text after them) and the trace
 * (exploration steps and the narration between them), which is collapsed by default.
 */
function splitParts(parts: ReadonlyArray<Part>) {
  let boundary = -1
  parts.forEach((part, index) => {
    if (toolName(part) === ANSWER_TOOL) boundary = index
  })
  if (boundary === -1) {
    parts.forEach((part, index) => {
      const name = toolName(part)
      if (name && name !== FOLLOW_UP_TOOL) boundary = index
    })
  }

  const trace: Array<[number, Part]> = []
  const answer: Array<[number, Part]> = []
  const answerTexts = new Set<string>()
  parts.forEach((part, index) => {
    const name = toolName(part)
    if (name === FOLLOW_UP_TOOL) return
    // A failed query the agent then corrected is part of how it got there, not the answer.
    if (name === ANSWER_TOOL && index < boundary && !isAnsweredQuery(part))
      trace.push([index, part])
    else if (name === ANSWER_TOOL) answer.push([index, part])
    else if (name) trace.push([index, part])
    else if (isTextUIPart(part) && part.text.trim()) {
      if (index <= boundary) trace.push([index, part])
      else {
        // Models sometimes restate their summary after a final tool call; show it once.
        const key = part.text.trim()
        if (!answerTexts.has(key)) answer.push([index, part])
        answerTexts.add(key)
      }
    }
  })
  return { trace, answer }
}

export function AssistantMessage({
  message,
  streaming,
  showFollowUps,
  onAsk,
  onFeedback,
  onSaveExample,
  hideSql = false,
  hideTrace = false,
  compact = false,
}: {
  message: UIMessage
  streaming: boolean
  showFollowUps: boolean
  onAsk: (question: string) => void
  onFeedback: (message: UIMessage, rating: FeedbackRating) => Promise<boolean>
  onSaveExample?: (message: UIMessage, executionMode: 'internal' | 'b2b2b') => Promise<boolean>
  hideSql?: boolean
  hideTrace?: boolean
  compact?: boolean
}) {
  const [traceOpen, setTraceOpen] = useState(false)
  const [rating, setRating] = useState<FeedbackRating | null>(null)
  const [feedbackError, setFeedbackError] = useState(false)
  const [copiedAnswer, setCopiedAnswer] = useState(false)
  const [savingExample, setSavingExample] = useState(false)
  const [savedExampleMode, setSavedExampleMode] = useState<'internal' | 'b2b2b' | null>(null)
  const [saveExampleError, setSaveExampleError] = useState(false)
  const [exampleMode, setExampleMode] = useState<'internal' | 'b2b2b'>('internal')
  const { trace, answer } = splitParts(message.parts)
  const followUps = showFollowUps && !streaming ? followUpsOf(message.parts) : []
  const working = streaming && answer.length === 0
  const steps = trace.filter(([, part]) => isToolUIPart(part)).length
  const answerSql = answerSqlOf(message)
  const answerMarkdownText = answer
    .filter(([, part]) => isTextUIPart(part))
    .map(([, part]) => (isTextUIPart(part) ? part.text : ''))
    .join('\n\n')
    .trim()
  const toolOptions = { hideSql, compact }

  async function copyAnswer() {
    if (!answerMarkdownText) return
    try {
      await navigator.clipboard.writeText(answerMarkdownText)
      setCopiedAnswer(true)
      setTimeout(() => setCopiedAnswer(false), 1600)
    } catch {
      // Clipboard may be blocked in restricted iframe permissions.
    }
  }

  async function rate(next: FeedbackRating) {
    setFeedbackError(false)
    setRating(next)
    if (!(await onFeedback(message, next))) {
      setRating(null)
      setFeedbackError(true)
    }
  }

  async function saveExample() {
    if (!onSaveExample || savingExample) return
    setSavingExample(true)
    setSaveExampleError(false)
    const ok = await onSaveExample(message, exampleMode)
    setSavingExample(false)
    if (ok) setSavedExampleMode(exampleMode)
    else setSaveExampleError(true)
  }

  return (
    <div className="min-w-0 flex-1 space-y-3">
      {working && hideTrace && (
        <div className="inline-flex items-center gap-2 rounded-full border border-border bg-muted/40 px-3 py-1.5 text-xs text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" aria-hidden="true" />
          <span>{steps > 0 ? 'Analyzing your data…' : 'Working on your question…'}</span>
        </div>
      )}

      {!hideTrace && trace.length > 0 && (
        <details
          open={traceOpen || working}
          onToggle={(event) => {
            // While working the trace is forced open; only the user's own toggles are kept.
            if (!working) setTraceOpen(event.currentTarget.open)
          }}
          className="group text-xs"
        >
          <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 py-1 text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
            {working ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <ChevronRight
                className="h-3.5 w-3.5 transition-transform group-open:rotate-90"
                aria-hidden="true"
              />
            )}
            <span className="font-medium">{working ? 'Working on it…' : 'How I got this'}</span>
            {steps > 0 && (
              <span>
                · {steps} step{steps === 1 ? '' : 's'}
              </span>
            )}
          </summary>
          <div className="mt-2 space-y-2 border-l-2 border-border pl-4">
            {trace.map(([index, part]) =>
              isTextUIPart(part) ? (
                <div key={index} className="text-muted-foreground">
                  <ChatMarkdown text={part.text} />
                </div>
              ) : (
                renderTool(part, index, toolOptions)
              ),
            )}
          </div>
        </details>
      )}

      {answer.map(([index, part]) =>
        isTextUIPart(part) ? (
          <ChatMarkdown key={index} text={part.text} />
        ) : (
          renderTool(part, index, toolOptions)
        ),
      )}

      {!streaming && answer.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-muted-foreground">
          {answerMarkdownText && (
            <button
              type="button"
              aria-label="Copy answer"
              title="Copy answer"
              onClick={() => void copyAnswer()}
              className="rounded-md p-1.5 hover:bg-muted hover:text-foreground"
            >
              {copiedAnswer ? (
                <Check className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
            </button>
          )}
          {(['up', 'down'] as const).map((value) => {
            const Icon = value === 'up' ? ThumbsUp : ThumbsDown
            return (
              <button
                key={value}
                type="button"
                aria-label={value === 'up' ? 'Good answer' : 'Bad answer'}
                aria-pressed={rating === value}
                disabled={rating !== null}
                onClick={() => void rate(value)}
                className={cn(
                  'rounded-md p-1.5 hover:bg-muted hover:text-foreground disabled:cursor-default disabled:hover:bg-transparent',
                  rating === value && 'text-foreground',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
              </button>
            )
          })}
          {onSaveExample && answerSql && (
            <div className="ml-1 inline-flex items-center gap-1 border-l border-border pl-2">
              {savedExampleMode ? (
                <span
                  role="status"
                  className="inline-flex items-center gap-1 text-xs text-emerald-700"
                >
                  <BookmarkCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Saved ({savedExampleMode === 'b2b2b' ? 'Customers' : 'Team'})
                </span>
              ) : (
                <>
                  <select
                    aria-label="Verified example audience"
                    value={exampleMode}
                    onChange={(event) =>
                      setExampleMode(event.target.value === 'b2b2b' ? 'b2b2b' : 'internal')
                    }
                    disabled={savingExample}
                    className="h-6 rounded border border-border bg-background px-1.5 text-[11px] text-foreground"
                  >
                    <option value="internal">Team</option>
                    <option value="b2b2b">Customers</option>
                  </select>
                  <button
                    type="button"
                    disabled={savingExample}
                    onClick={() => void saveExample()}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs hover:bg-muted hover:text-foreground disabled:opacity-50"
                  >
                    <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
                    {savingExample ? 'Saving…' : 'Save as verified example'}
                  </button>
                </>
              )}
              {saveExampleError && (
                <span role="alert" className="text-xs text-destructive">
                  Could not save example.
                </span>
              )}
            </div>
          )}
          {rating && (
            <span role="status" className="text-xs">
              {rating === 'up' ? 'Thanks!' : 'Thanks — flagged for steward review.'}
            </span>
          )}
          {feedbackError && (
            <span role="alert" className="text-xs text-destructive">
              Feedback could not be saved.
            </span>
          )}
        </div>
      )}

      {followUps.length > 0 && (
        <div className="flex flex-wrap gap-2" aria-label="Suggested follow-up questions">
          {followUps.map((question) => (
            <button
              key={question}
              type="button"
              onClick={() => onAsk(question)}
              className="rounded-full border border-border bg-background px-3 py-1 text-xs hover:border-ring hover:bg-muted/50"
            >
              {question}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
