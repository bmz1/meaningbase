import { ArrowUp, RotateCcw, Square } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'

interface PromptFormProps {
  value: string
  onChange: (value: string) => void
  onSubmit: () => void
  onStop: () => void
  onClear: () => void
  isStreaming: boolean
  hasMessages: boolean
  scope: string
  placeholder?: string
  compact?: boolean
  hideScope?: boolean
  hideClear?: boolean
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
  placeholder = 'Ask a question about this data…',
  compact = false,
  hideScope = false,
  hideClear = false,
}: PromptFormProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  // Auto-grow textarea up to 5 lines so drawers and popups stay sleek.
  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    const maxHeight = compact ? 112 : 148
    el.style.height = `${Math.min(el.scrollHeight, maxHeight)}px`
  }, [value, compact])

  // '/' keyboard shortcut to focus composer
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

  const canSend = value.trim().length >= 2

  return (
    <div
      className={cn(
        'rounded-2xl border border-input bg-card shadow-xs transition-all focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/20',
      )}
    >
      <textarea
        ref={textareaRef}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            if (!isStreaming && canSend) onSubmit()
          }
        }}
        rows={compact ? 1 : 2}
        maxLength={2000}
        aria-label="Question"
        placeholder={placeholder}
        className={cn(
          'w-full resize-none bg-transparent text-sm leading-relaxed text-foreground placeholder:text-muted-foreground focus:outline-none',
          compact ? 'px-3.5 pt-3 pb-1.5' : 'px-4 pt-3.5 pb-2',
        )}
      />

      {/* InputGroup Addon Footer */}
      <div
        className={cn(
          'flex flex-wrap items-center justify-between gap-2 pb-2',
          compact ? 'px-2.5' : 'px-3',
        )}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          {!hideScope && scope && (
            <span className="truncate text-xs text-muted-foreground">{scope}</span>
          )}
          {!hideClear && hasMessages && !isStreaming && (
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
              className={cn('rounded-full', compact ? 'h-7 w-7' : 'h-8 w-8')}
              onClick={onStop}
              aria-label="Stop streaming"
            >
              <Square className="h-3 w-3 fill-current" />
            </Button>
          ) : (
            <Button
              type="button"
              size="icon"
              className={cn('rounded-full', compact ? 'h-7 w-7' : 'h-8 w-8')}
              disabled={!canSend}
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
