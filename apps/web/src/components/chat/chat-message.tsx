import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import type { ChatMessage } from './types'

interface ChatMessageItemProps {
  message: ChatMessage
  showQueryDetails?: boolean
}

export function ChatMessageItem({ message, showQueryDetails = true }: ChatMessageItemProps) {
  const [showSteps, setShowSteps] = useState(false)
  const [showProvenance, setShowProvenance] = useState(false)
  const [copiedSql, setCopiedSql] = useState(false)

  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[82%] rounded-2xl bg-primary px-4 py-2.5 text-sm text-primary-foreground shadow-xs">
          {message.text}
        </div>
      </div>
    )
  }

  const resp = message.response
  const guardedSql = resp?.guarded_sql ?? message.steps.find((s) => s.guarded_sql)?.guarded_sql
  const isBlocked = resp?.status === 'blocked' || resp?.status === 'unanswerable'
  const executionFailed = message.steps.some((step) => step.id === 'exec' && step.state === 'error')

  function handleCopySql(sql: string) {
    void navigator.clipboard.writeText(sql)
    setCopiedSql(true)
    setTimeout(() => setCopiedSql(false), 1500)
  }

  return (
    <div className="flex items-start gap-3">
      <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-border bg-card shadow-xs">
        <Sparkles className="h-3.5 w-3.5 text-sky-600" />
      </div>

      <div className="min-w-0 flex-1 space-y-3">
        {/* Progressive Tool Invocation Trace (shadcn chatbot-template pattern) */}
        {showQueryDetails && message.steps.length > 0 && (
          <div className="rounded-xl border border-border bg-muted/35 text-xs">
            <button
              type="button"
              onClick={() => setShowSteps((v) => !v)}
              className="flex w-full items-center justify-between px-3 py-2 text-left font-medium text-muted-foreground hover:text-foreground"
            >
              <span className="flex items-center gap-2">
                {message.status === 'streaming' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600" />
                ) : isBlocked || executionFailed ? (
                  <ShieldAlert className="h-3.5 w-3.5 text-red-600" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                )}
                <span>
                  {message.status === 'streaming'
                    ? 'Reasoning over governed ontology…'
                    : executionFailed
                      ? 'Query execution failed'
                      : 'Query details'}
                </span>
              </span>
              {showSteps ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </button>

            {showSteps && (
              <div className="space-y-1.5 border-t border-border px-3 py-2.5">
                {message.steps.map((step) => (
                  <div key={step.id} className="flex items-start gap-2">
                    {step.state === 'running' ? (
                      <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-sky-600" />
                    ) : step.state === 'error' ? (
                      <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600" />
                    ) : (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    )}
                    <div className="min-w-0 flex-1">
                      <span className="font-medium text-foreground">{step.title}</span>
                      <span className="ml-1.5 text-muted-foreground">{step.detail}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {resp?.status === 'answered' && resp.rows.length > 0 ? (
          <p className="text-sm font-medium">
            {resp.rows.length === 1 && resp.columns.length === 1
              ? `${resp.columns[0]?.replaceAll('_', ' ')}: ${String(resp.rows[0]?.[resp.columns[0] ?? ''] ?? '—')}`
              : `${resp.rows.length} ${resp.rows.length === 1 ? 'row' : 'rows'} returned`}
          </p>
        ) : (
          (message.text || message.status === 'streaming') && (
            <div
              className={cn(
                'text-sm leading-relaxed text-foreground',
                isBlocked &&
                  'rounded-xl border border-red-200 bg-red-50/70 px-3.5 py-2.5 text-red-900',
              )}
            >
              {message.text || 'Working on your question…'}
            </div>
          )
        )}

        {message.error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800">
            {message.error}
          </div>
        )}

        {resp?.status === 'answered' && resp.rows.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No rows matched. Try changing the filters in your question.
          </p>
        )}
        {resp?.status === 'sql_preview_only' && (
          <p className="text-sm text-muted-foreground">
            The database returned no results because the query could not run. You can retry the
            question.
          </p>
        )}

        {/* Live Data Rows Table */}
        {resp && resp.rows.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border bg-muted/50 text-muted-foreground">
                <tr>
                  {resp.columns.map((col) => (
                    <th key={col} className="px-3 py-2 font-mono font-medium">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {resp.rows.map((row, idx) => (
                  <tr key={idx} className="hover:bg-muted/20">
                    {resp.columns.map((col) => (
                      <td key={col} className="px-3 py-2 font-mono">
                        {String(row[col] ?? '—')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Guarded SQL Code Block */}
        {showQueryDetails && showProvenance && guardedSql && (
          <div className="overflow-hidden rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between border-b border-border bg-muted/40 px-3 py-1.5 text-xs">
              <div className="flex items-center gap-2">
                <span className="font-mono font-medium text-muted-foreground">
                  {resp
                    ? `${resp.provenance.target_dialect.toUpperCase()} · CTE-Shadowed SQL`
                    : 'CTE-Shadowed SQL'}
                </span>
                {resp && (
                  <Badge variant={resp.status === 'answered' ? 'success' : 'info'}>
                    {resp.status}
                  </Badge>
                )}
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="h-6 px-2 text-xs"
                onClick={() => handleCopySql(guardedSql)}
              >
                {copiedSql ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                {copiedSql ? 'Copied' : 'Copy'}
              </Button>
            </div>
            <pre className="max-h-64 overflow-auto p-3 font-mono text-xs leading-relaxed">
              {guardedSql}
            </pre>
          </div>
        )}

        {/* Provenance ("What Was Considered") Footer */}
        {showQueryDetails && resp && (
          <div className="rounded-xl border border-border bg-card text-xs">
            <button
              type="button"
              onClick={() => setShowProvenance((v) => !v)}
              className="flex w-full items-center justify-between px-3 py-2 text-left hover:bg-muted/30"
            >
              <span className="flex flex-wrap items-center gap-1.5 font-medium">
                <Cpu className="h-3.5 w-3.5 text-sky-600" />
                <span>How this was calculated</span>
                <Badge variant={resp.provenance.execution_mode === 'b2b2b' ? 'warning' : 'info'}>
                  {resp.provenance.execution_mode}
                  {resp.provenance.end_tenant_id ? ` (${resp.provenance.end_tenant_id})` : ''}
                </Badge>
                <Badge variant="outline">cache: {resp.provenance.cache_tier}</Badge>
                <Badge variant="secondary">{resp.provenance.execution_ms} ms</Badge>
              </span>
              {showProvenance ? (
                <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
              )}
            </button>

            {showProvenance && resp.status === 'answered' && (
              <p className="border-t border-border p-3">{resp.explanation}</p>
            )}
            {showProvenance && (
              <div className="grid gap-3 border-t border-border p-3 sm:grid-cols-3">
                <div className="space-y-1">
                  <div className="text-[11px] font-medium text-muted-foreground">
                    Decision Gate &amp; Answerability
                  </div>
                  <div className="font-mono text-[11px]">{resp.provenance.decision_model}</div>
                  <Badge variant="outline">{resp.provenance.answerability}</Badge>
                  {resp.provenance.rerank_model && (
                    <div className="mt-2 text-muted-foreground">
                      Reranker · {resp.provenance.rerank_model}
                    </div>
                  )}
                </div>

                <div className="space-y-1">
                  <div className="text-[11px] font-medium text-muted-foreground">
                    Concepts &amp; Rules Applied
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {resp.provenance.concepts_considered.map((c) => (
                      <Badge key={c} variant="secondary">
                        {c}
                      </Badge>
                    ))}
                    {resp.provenance.rules_applied.map((r) => (
                      <Badge key={r} variant="success">
                        {r}
                      </Badge>
                    ))}
                  </div>
                </div>

                <div className="space-y-1">
                  <div className="text-[11px] font-medium text-muted-foreground">
                    Bound RLS Claims
                  </div>
                  <pre className="overflow-x-auto rounded bg-muted px-2 py-1 font-mono text-[11px]">
                    {JSON.stringify(resp.provenance.bound_params)}
                  </pre>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
