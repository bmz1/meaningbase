import { BookmarkPlus, CheckCircle2, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import {
  type DataSourceItem,
  type FeedbackItem,
  createGoldenQueryFn,
  listFeedbackFn,
  updateFeedbackStatusFn,
} from '~/server/api'

type Filter = 'open' | 'down' | 'up' | 'resolved'

export function FeedbackTriage({
  source,
  draftVersionId,
}: {
  source: DataSourceItem
  draftVersionId: string | null
}) {
  const [items, setItems] = useState<Array<FeedbackItem>>([])
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<Filter>('open')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await listFeedbackFn({ data: { sourceId: source.id } })
      setItems(data)
    } finally {
      setLoading(false)
    }
  }, [source.id])

  useEffect(() => {
    void load()
  }, [load])

  async function setStatus(item: FeedbackItem, status: 'open' | 'resolved') {
    setBusyId(item.id)
    setNotice('')
    try {
      const res = await updateFeedbackStatusFn({ data: { feedbackId: item.id, status } })
      if (res.ok) {
        setItems((prev) => prev.map((row) => (row.id === item.id ? res.item : row)))
      } else {
        setNotice(res.error)
      }
    } finally {
      setBusyId(null)
    }
  }

  async function promoteToExample(item: FeedbackItem) {
    if (!draftVersionId || !item.sql) return
    setBusyId(item.id)
    setNotice('')
    try {
      const created = await createGoldenQueryFn({
        data: {
          sourceId: source.id,
          versionId: draftVersionId,
          question: item.question,
          certifiedSql: item.sql,
          dialect: source.dialect,
          executionMode: item.execution_mode === 'b2b2b' ? 'b2b2b' : 'internal',
        },
      })
      if (!created.ok) {
        setNotice(created.error)
        return
      }
      const updated = await updateFeedbackStatusFn({
        data: { feedbackId: item.id, status: 'resolved' },
      })
      if (updated.ok) {
        setItems((prev) => prev.map((row) => (row.id === item.id ? updated.item : row)))
      }
      setNotice('Promoted to verified example on the active draft and marked resolved.')
    } finally {
      setBusyId(null)
    }
  }

  const filtered = items.filter((item) => {
    if (filter === 'open') return item.status === 'open'
    if (filter === 'resolved') return item.status === 'resolved'
    return item.status === 'open' && item.rating === filter
  })

  const openCount = items.filter((i) => i.status === 'open').length
  const downCount = items.filter((i) => i.status === 'open' && i.rating === 'down').length
  const upCount = items.filter((i) => i.status === 'open' && i.rating === 'up').length
  const resolvedCount = items.filter((i) => i.status === 'resolved').length

  const pills: Array<{ id: Filter; label: string; count: number }> = [
    { id: 'open', label: 'Open', count: openCount },
    { id: 'down', label: 'Needs fix', count: downCount },
    { id: 'up', label: 'Positive', count: upCount },
    { id: 'resolved', label: 'Resolved', count: resolvedCount },
  ]

  return (
    <section className="space-y-4 rounded-xl border border-border p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold">Steward feedback inbox</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Review thumbs-down and thumbs-up ratings from Ask and customer views. Promote verified
            answers into the draft or resolve items after updating definitions.
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {pills.map((pill) => (
            <button
              key={pill.id}
              type="button"
              onClick={() => setFilter(pill.id)}
              className={cn(
                'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
                filter === pill.id
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted/60 text-muted-foreground hover:bg-muted hover:text-foreground',
              )}
            >
              {pill.label} ({pill.count})
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <p role="status" className="text-xs text-muted-foreground">
          {notice}
        </p>
      )}

      {loading ? (
        <p className="text-xs text-muted-foreground">Loading feedback…</p>
      ) : filtered.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border py-8 text-center text-xs text-muted-foreground">
          No feedback items in this view yet.
        </p>
      ) : (
        <div className="space-y-3">
          {filtered.map((item) => (
            <article key={item.id} className="space-y-2 rounded-lg border border-border p-3.5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {item.rating === 'down' ? (
                      <Badge variant="danger" className="gap-1 text-[10px]">
                        <ThumbsDown className="h-3 w-3" aria-hidden="true" />
                        Needs review
                      </Badge>
                    ) : (
                      <Badge variant="success" className="gap-1 text-[10px]">
                        <ThumbsUp className="h-3 w-3" aria-hidden="true" />
                        Good answer
                      </Badge>
                    )}
                    <Badge variant="outline" className="text-[10px]">
                      {item.end_tenant_id ? `Customer: ${item.end_tenant_id}` : 'Team'}
                    </Badge>
                    <span className="text-[11px] text-muted-foreground">
                      {new Date(item.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p className="text-sm font-medium">{item.question}</p>
                  {item.comment && (
                    <p className="text-xs text-muted-foreground">Note: {item.comment}</p>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {item.sql && item.status === 'open' && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!draftVersionId || busyId === item.id}
                      title={
                        draftVersionId
                          ? 'Save as verified example on the active draft'
                          : 'Clone a draft in Business model to promote examples'
                      }
                      onClick={() => void promoteToExample(item)}
                    >
                      <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
                      Promote to example
                    </Button>
                  )}
                  {item.status === 'open' ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId === item.id}
                      onClick={() => void setStatus(item, 'resolved')}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Resolve
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId === item.id}
                      onClick={() => void setStatus(item, 'open')}
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      Reopen
                    </Button>
                  )}
                </div>
              </div>
              {item.sql && (
                <pre className="max-h-40 overflow-auto rounded-md bg-muted/60 p-2.5 font-mono text-[11px]">
                  {item.sql}
                </pre>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  )
}
