import { ArrowDown, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button } from '~/components/ui/button'
import type { AskResponse } from '~/server/api'
import { ChatMessageItem } from './chat-message'
import { PromptForm } from './prompt-form'
import type { ChatMessage, ToolStepPart } from './types'

interface OntologyChatProps {
  mode: 'internal' | 'b2b2b'
  activeTenant?: string
  sourceLabel?: string
  versionId?: string
  starterQuestions?: ReadonlyArray<string>
  onAnswered?: (response: AskResponse) => void
  embedToken?: string
}

const sampleQuestions = [
  'What first class bookings have at-risk connections?',
  'Show platform gross margin and MRR by airline',
]

export function OntologyChat({
  mode,
  activeTenant,
  embedToken,
  sourceLabel,
  versionId,
  starterQuestions,
  onAnswered,
}: OntologyChatProps) {
  const [messages, setMessages] = useState<Array<ChatMessage>>([])
  const [input, setInput] = useState('')
  const [isStreaming, setIsStreaming] = useState(false)
  const [showScrollBtn, setShowScrollBtn] = useState(false)

  const scrollerRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  useEffect(() => {
    const el = scrollerRef.current
    if (!el) return
    const isNearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120
    if (isNearBottom) {
      el.scrollTop = el.scrollHeight
    }
  }, [messages])

  function handleScroll() {
    const el = scrollerRef.current
    if (!el) return
    setShowScrollBtn(el.scrollHeight - el.scrollTop - el.clientHeight > 120)
  }

  function scrollToBottom() {
    const el = scrollerRef.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }

  function handleStop() {
    abortRef.current?.abort()
    abortRef.current = null
    setIsStreaming(false)
    setMessages((prev) =>
      prev.map((m) => (m.status === 'streaming' ? { ...m, status: 'done' } : m)),
    )
  }

  async function sendQuestion(questionText: string) {
    const trimmed = questionText.trim()
    if (trimmed.length < 3 || abortRef.current) return

    const userMsgId = `u_${Date.now()}`
    const assistantMsgId = `a_${Date.now() + 1}`

    setInput('')
    setIsStreaming(true)
    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: 'user', text: trimmed, steps: [], status: 'done' },
      { id: assistantMsgId, role: 'assistant', text: '', steps: [], status: 'streaming' },
    ])

    const controller = new AbortController()
    abortRef.current = controller

    try {
      const headers: Record<string, string> = { 'Content-Type': 'application/json' }
      if (embedToken) {
        headers['X-Embed-Token'] = embedToken
      }

      const res = await fetch('/api/ask-stream', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          question: trimmed,
          version_id: versionId,
          sample: !versionId,
          execute_query: true,
          channel: 'studio_chat',
        }),
        signal: controller.signal,
      })

      if (!res.ok || !res.body) {
        if (res.status === 404)
          throw new Error(
            'This model is unavailable. Reopen the data source and select a current model.',
          )
        if (res.status === 401 || res.status === 403)
          throw new Error('This session does not have access to the selected model.')
        throw new Error('The question could not be run. Try again.')
      }

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let completed = false

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })

        const frames = buffer.split('\n\n')
        buffer = frames.pop() ?? ''

        for (const frame of frames) {
          let eventName = 'message'
          const dataLines: Array<string> = []
          for (const line of frame.split('\n')) {
            if (line.startsWith('event:')) eventName = line.slice(6).trim()
            else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
          }
          if (dataLines.length === 0) continue

          const payload = JSON.parse(dataLines.join('\n')) as Record<string, unknown>

          if (eventName === 'part' && payload.kind === 'tool') {
            const step = payload as unknown as ToolStepPart
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantMsgId) return m
                const idx = m.steps.findIndex((s) => s.id === step.id)
                const nextSteps =
                  idx >= 0 ? m.steps.map((s, i) => (i === idx ? step : s)) : [...m.steps, step]
                return { ...m, steps: nextSteps }
              }),
            )
          } else if (eventName === 'text_delta' && typeof payload.delta === 'string') {
            const delta = payload.delta
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, text: m.text + delta } : m)),
            )
          } else if (eventName === 'complete') {
            const fullResp = payload as unknown as AskResponse
            completed = true
            if (fullResp.status === 'answered') onAnswered?.(fullResp)
            if (fullResp.status === 'sql_preview_only') setInput(trimmed)
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      text: m.text || fullResp.explanation,
                      response: fullResp,
                      status: 'done',
                    }
                  : m,
              ),
            )
          }
        }
      }

      if (!completed) throw new Error('The response was interrupted. Try again.')
    } catch (err) {
      if (controller.signal.aborted) return
      setInput(trimmed)
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId
            ? {
                ...m,
                status: 'error',
                error:
                  err instanceof Error ? err.message : 'The question could not be run. Try again.',
              }
            : m,
        ),
      )
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        setIsStreaming(false)
      }
    }
  }

  return (
    <div className="relative flex h-[640px] flex-col overflow-hidden rounded-xl border border-border bg-background shadow-xs">
      {/* Message Scroller */}
      <div
        ref={scrollerRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto px-4 py-6 sm:px-6"
      >
        <div className="mx-auto max-w-3xl space-y-6">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 text-center">
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl border border-border bg-card shadow-xs">
                <Sparkles className="h-5 w-5 text-sky-600" />
              </div>
              <h2 className="text-lg font-semibold">Ask a question</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {versionId
                  ? sourceLabel
                  : 'Pick a sample question to see how meaningbase explains an answer.'}
              </p>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {(starterQuestions ?? (versionId ? [] : sampleQuestions)).map((question) => (
                  <Button
                    key={question}
                    variant="outline"
                    type="button"
                    onClick={() => void sendQuestion(question)}
                  >
                    {question}
                  </Button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <ChatMessageItem key={msg.id} message={msg} showQueryDetails={mode === 'internal'} />
            ))
          )}
        </div>
      </div>

      {/* Floating Jump-to-Bottom Button */}
      {showScrollBtn && (
        <Button
          type="button"
          size="icon"
          variant="outline"
          onClick={scrollToBottom}
          className="absolute right-6 bottom-32 h-8 w-8 rounded-full shadow-md"
          aria-label="Scroll to bottom"
        >
          <ArrowDown className="h-4 w-4" />
        </Button>
      )}

      {/* Sticky Prompt Composer */}
      <div className="border-t border-border bg-background/95 p-3 sm:p-4">
        <div className="mx-auto max-w-3xl">
          <PromptForm
            value={input}
            onChange={setInput}
            onSubmit={() => void sendQuestion(input)}
            onStop={handleStop}
            onClear={() => setMessages([])}
            isStreaming={isStreaming}
            hasMessages={messages.length > 0}
            scope={
              sourceLabel ??
              (activeTenant ? `Sample airline · ${activeTenant}` : 'Sample airline data')
            }
          />
        </div>
      </div>
    </div>
  )
}
