import { ChevronRight, GitBranch, Loader2, Search, SquareStack } from 'lucide-react'
import { useState } from 'react'

export const ONTOLOGY_EXPLORATION_TOOLS = [
  'search_ontology',
  'describe_concept',
  'find_join_path',
] as const

export type OntologyExplorationTool = (typeof ONTOLOGY_EXPLORATION_TOOLS)[number]

export function isOntologyExplorationTool(name: string): name is OntologyExplorationTool {
  return (ONTOLOGY_EXPLORATION_TOOLS as ReadonlyArray<string>).includes(name)
}

interface SearchItem {
  kind: string
  name: string
  summary?: string
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {}
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function describe(
  tool: OntologyExplorationTool,
  input: Record<string, unknown>,
  output: Record<string, unknown>,
): { running: string; done: string; lines: Array<string> } {
  if (tool === 'search_ontology') {
    const items = Array.isArray(output.items) ? (output.items as Array<SearchItem>) : []
    return {
      running: `Searching the model for “${text(input.query)}”…`,
      done: `Searched the model for “${text(input.query)}” · ${items.length} match${items.length === 1 ? '' : 'es'}`,
      lines: items.map((item) => `${item.kind.replace('_', ' ')} · ${item.name}`),
    }
  }
  if (tool === 'describe_concept') {
    const concept = asRecord(output.concept)
    const columns = Object.keys(asRecord(output.columns))
    const name = text(concept.name) || text(input.name)
    return {
      running: `Reading concept “${text(input.name)}”…`,
      done: output.error
        ? `No concept named “${text(input.name)}”`
        : `Read concept “${name}” · ${columns.length} columns`,
      lines: [
        text(concept.table) && `table · ${text(concept.table)}`,
        columns.length ? `columns · ${columns.join(', ')}` : '',
      ].filter(Boolean),
    }
  }
  const path = Array.isArray(output.path) ? (output.path as Array<string>) : []
  const joins = Array.isArray(output.joins) ? (output.joins as Array<Record<string, unknown>>) : []
  return {
    running: `Finding a join path from “${text(input.from_concept)}” to “${text(input.to_concept)}”…`,
    done: path.length
      ? `Join path · ${path.join(' → ')}`
      : `No verified join path from “${text(input.from_concept)}” to “${text(input.to_concept)}”`,
    lines: joins.map((join) => text(join.join_sql)),
  }
}

const ICONS = {
  search_ontology: Search,
  describe_concept: SquareStack,
  find_join_path: GitBranch,
} as const

/** Compact, expandable trace line for the agent's ontology exploration tools. */
export function OntologyToolStep({
  tool,
  state,
  input,
  output,
  errorText,
}: {
  tool: OntologyExplorationTool
  state: string
  input?: Record<string, unknown>
  output?: unknown
  errorText?: string
}) {
  const [open, setOpen] = useState(false)
  const Icon = ICONS[tool]
  const summary = describe(tool, input ?? {}, asRecord(output))
  const running = state === 'input-streaming' || state === 'input-available'

  if (running)
    return (
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
        <span>{summary.running}</span>
      </div>
    )

  if (state === 'output-error')
    return <p className="text-xs text-destructive">{errorText ?? 'The model lookup failed.'}</p>

  return (
    <div className="text-xs text-muted-foreground">
      <button
        type="button"
        className="flex items-center gap-2 hover:text-foreground disabled:hover:text-muted-foreground"
        onClick={() => setOpen((value) => !value)}
        disabled={!summary.lines.length}
        aria-expanded={open}
      >
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
        <span>{summary.done}</span>
        {summary.lines.length > 0 && (
          <ChevronRight
            className={`h-3 w-3 transition-transform ${open ? 'rotate-90' : ''}`}
            aria-hidden="true"
          />
        )}
      </button>
      {open && (
        <ul className="mt-1.5 ml-5.5 space-y-0.5 font-mono text-[11px]">
          {summary.lines.map((line, index) => (
            <li key={index} className="break-all">
              {line}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
