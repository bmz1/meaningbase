import {
  Markdown,
  type MarkdownComponentProps,
  type MarkdownComponents,
} from '@tanstack/markdown/react'
import { streamingMarkdownExtension } from '@tanstack/markdown/extensions/streaming'
import { memo } from 'react'
import { cn } from '~/lib/utils'

// Raw HTML stays disabled: assistant text is model output and must never be rendered as markup.
const extensions = [streamingMarkdownExtension()]

const components: MarkdownComponents = {
  p: ({ className, ...props }: MarkdownComponentProps<'p'>) => (
    <p className={cn('leading-relaxed [&:not(:first-child)]:mt-2', className)} {...props} />
  ),
  h1: ({ className, ...props }: MarkdownComponentProps<'h1'>) => (
    <h3 className={cn('mt-4 text-base font-semibold first:mt-0', className)} {...props} />
  ),
  h2: ({ className, ...props }: MarkdownComponentProps<'h2'>) => (
    <h3 className={cn('mt-4 text-sm font-semibold first:mt-0', className)} {...props} />
  ),
  h3: ({ className, ...props }: MarkdownComponentProps<'h3'>) => (
    <h4 className={cn('mt-3 text-sm font-semibold first:mt-0', className)} {...props} />
  ),
  ul: ({ className, ...props }: MarkdownComponentProps<'ul'>) => (
    <ul className={cn('mt-2 list-disc space-y-1 pl-5 first:mt-0', className)} {...props} />
  ),
  ol: ({ className, ...props }: MarkdownComponentProps<'ol'>) => (
    <ol className={cn('mt-2 list-decimal space-y-1 pl-5 first:mt-0', className)} {...props} />
  ),
  li: ({ className, ...props }: MarkdownComponentProps<'li'>) => (
    <li className={cn('leading-relaxed', className)} {...props} />
  ),
  strong: ({ className, ...props }: MarkdownComponentProps<'strong'>) => (
    <strong className={cn('font-semibold', className)} {...props} />
  ),
  a: ({ className, ...props }: MarkdownComponentProps<'a'>) => (
    <a
      className={cn('font-medium underline underline-offset-2', className)}
      target="_blank"
      rel="noopener noreferrer nofollow"
      {...props}
    />
  ),
  blockquote: ({ className, ...props }: MarkdownComponentProps<'blockquote'>) => (
    <blockquote
      className={cn('mt-2 border-l-2 border-border pl-3 text-muted-foreground', className)}
      {...props}
    />
  ),
  code: ({ className, ...props }: MarkdownComponentProps<'code'>) => (
    <code
      className={cn('rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]', className)}
      {...props}
    />
  ),
  pre: ({ className, ...props }: MarkdownComponentProps<'pre'>) => (
    <pre
      className={cn(
        'mt-2 overflow-x-auto rounded-lg border border-border bg-muted/50 p-3 text-xs [&_code]:bg-transparent [&_code]:p-0',
        className,
      )}
      {...props}
    />
  ),
  table: ({ className, ...props }: MarkdownComponentProps<'table'>) => (
    <div className="mt-2 overflow-x-auto rounded-lg border border-border">
      <table className={cn('w-full text-xs', className)} {...props} />
    </div>
  ),
  th: ({ className, ...props }: MarkdownComponentProps<'th'>) => (
    <th
      className={cn(
        'bg-muted/50 px-3 py-1.5 text-left font-medium text-muted-foreground',
        className,
      )}
      {...props}
    />
  ),
  td: ({ className, ...props }: MarkdownComponentProps<'td'>) => (
    <td className={cn('border-t border-border px-3 py-1.5 tabular-nums', className)} {...props} />
  ),
}

/** Renders assistant prose as safe, styled markdown; tolerant of half-streamed input. */
export const ChatMarkdown = memo(function ChatMarkdown({ text }: { text: string }) {
  return (
    <div className="text-sm text-foreground">
      <Markdown components={components} extensions={extensions}>
        {text}
      </Markdown>
    </div>
  )
})
