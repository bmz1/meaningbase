import { ArrowUp, RotateCcw, Square } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Button } from '~/components/ui/button'

interface PromptFormProps {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  onStop: () => void
  onClear: () => void
  isStreaming: boolean
  hasMessages: boolean
  scope: string
}

export function PromptForm({
  value,
  onChange,
  onSubmit,
  onStop,
  onClear,
  isStreaming,
  hasMessages,
  scope,
}: PromptFormProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // shadcn chatbot-template '/' keyboard shortcut to focus composer
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (
        e.key === '/' &&
        document.activeElement?.tagName !== 'TEXTAREA' &&
        document.activeElement?.tagName !== 'INPUT'
      ) {
        e.preventDefault()
        textareaRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  return (
    <div className="rounded-2xl border border-input bg-card shadow-sm transition-colors focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/20">
      <textarea
        ref={textareaRef}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            if (!isStreaming && value.trim()) onSubmit()
          }
        }}
        rows={2}
        maxLength={2000}
        aria-label="Question"
        placeholder="Ask a question about this data…"
        className="w-full resize-none bg-transparent px-4 pt-3.5 pb-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
      />

      {/* InputGroup Addon Footer */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-muted-foreground">{scope}</span>
          {hasMessages && !isStreaming && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-6 px-2 text-xs text-muted-foreground"
              onClick={onClear}
            >
              <RotateCcw className="h-3 w-3" />
              New chat
            </Button>
          )}
        </div>

        <div className="flex items-center gap-2">
          {isStreaming ? (
            <Button
              type="button"
              size="icon"
              variant="destructive"
              className="h-8 w-8 rounded-full"
              onClick={onStop}
              aria-label="Stop streaming"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
            </Button>
          ) : (
            <Button
              type="button"
              size="icon"
              className="h-8 w-8 rounded-full"
              disabled={value.trim().length < 3}
              onClick={onSubmit}
              aria-label="Send message"
            >
              <ArrowUp className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
