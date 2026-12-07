import { AlertTriangle, Search, Trash2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import {
  type OntologyVersionDetail,
  type SourceTableItem,
  deleteDraftConceptFn,
  deleteDraftMetricFn,
  deleteDraftRelationshipFn,
  deleteDraftTermFn,
  updateDraftConceptFn,
  updateDraftMetricFn,
  updateDraftRelationshipFn,
  updateDraftTermFn,
} from '~/server/api'

type ItemKind = 'concept' | 'metric' | 'join' | 'term'
type FilterKind = 'all' | ItemKind

interface SelectedItem {
  kind: ItemKind
  id: string
}

const AUDIENCE_LABELS: Record<'internal_only' | 'b2b2b_exposed', string> = {
  b2b2b_exposed: 'Customers & team',
  internal_only: 'Team only',
}

export function GlossaryEditor({
  model,
  tables,
  editable,
  onMutated,
}: {
  model: OntologyVersionDetail
  tables: ReadonlyArray<SourceTableItem>
  editable: boolean
  onMutated: () => void
}) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<FilterKind>('all')
  const [selected, setSelected] = useState<SelectedItem | null>(() => {
    if (model.concepts[0]) return { kind: 'concept', id: model.concepts[0].id }
    if (model.sql_attributes[0]) return { kind: 'metric', id: model.sql_attributes[0].id }
    if (model.relationships[0]) return { kind: 'join', id: model.relationships[0].id }
    if (model.terms[0]) return { kind: 'term', id: model.terms[0].id }
    return null
  })

  const tableById = useMemo(
    () => new Map(tables.map((t) => [t.id, `${t.schema_name}.${t.table_name}`])),
    [tables],
  )
  const conceptById = useMemo(
    () => new Map(model.concepts.map((c) => [c.id, c.name])),
    [model.concepts],
  )

  const items = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list: Array<{
      kind: ItemKind
      id: string
      label: string
      subtitle: string
      audience: 'internal_only' | 'b2b2b_exposed'
      needsAttention?: boolean
    }> = []

    if (filter === 'all' || filter === 'concept') {
      for (const c of model.concepts) {
        const tableName = c.primary_table_id ? tableById.get(c.primary_table_id) : null
        if (
          q &&
          !c.name.toLowerCase().includes(q) &&
          !c.description.toLowerCase().includes(q) &&
          !(tableName ?? '').toLowerCase().includes(q)
        )
          continue
        list.push({
          kind: 'concept',
          id: c.id,
          label: c.name,
          subtitle: tableName ?? 'No table linked',
          audience: c.audience,
          needsAttention: !c.primary_table_id,
        })
      }
    }
    if (filter === 'all' || filter === 'metric') {
      for (const m of model.sql_attributes) {
        if (
          q &&
          !m.name.toLowerCase().includes(q) &&
          !m.sql_expression.toLowerCase().includes(q) &&
          !(m.description ?? '').toLowerCase().includes(q)
        )
          continue
        list.push({
          kind: 'metric',
          id: m.id,
          label: m.name,
          subtitle: m.sql_expression,
          audience: m.audience,
        })
      }
    }
    if (filter === 'all' || filter === 'join') {
      for (const rel of model.relationships) {
        const left = conceptById.get(rel.from_concept_id) ?? '?'
        const right = conceptById.get(rel.to_concept_id) ?? '?'
        if (
          q &&
          !rel.relation_name.toLowerCase().includes(q) &&
          !rel.join_sql.toLowerCase().includes(q) &&
          !`${left} ${right}`.toLowerCase().includes(q)
        )
          continue
        list.push({
          kind: 'join',
          id: rel.id,
          label: rel.relation_name,
          subtitle: `${left} → ${right} (${rel.cardinality})`,
          audience: rel.audience ?? 'b2b2b_exposed',
        })
      }
    }
    if (filter === 'all' || filter === 'term') {
      for (const t of model.terms) {
        if (
          q &&
          !t.term.toLowerCase().includes(q) &&
          !t.synonyms.some((s) => s.toLowerCase().includes(q))
        )
          continue
        list.push({
          kind: 'term',
          id: t.id,
          label: t.term,
          subtitle: t.synonyms.length ? t.synonyms.join(', ') : 'No synonyms',
          audience: t.audience ?? 'b2b2b_exposed',
        })
      }
    }
    return list
  }, [conceptById, filter, model, query, tableById])

  const activeConcept =
    selected?.kind === 'concept' ? model.concepts.find((c) => c.id === selected.id) : undefined
  const activeMetric =
    selected?.kind === 'metric' ? model.sql_attributes.find((m) => m.id === selected.id) : undefined
  const activeJoin =
    selected?.kind === 'join' ? model.relationships.find((r) => r.id === selected.id) : undefined
  const activeTerm =
    selected?.kind === 'term' ? model.terms.find((t) => t.id === selected.id) : undefined

  const filterButtons: Array<{ id: FilterKind; label: string; count: number }> = [
    {
      id: 'all',
      label: 'All',
      count:
        model.concepts.length +
        model.sql_attributes.length +
        model.relationships.length +
        model.terms.length,
    },
    { id: 'concept', label: 'Concepts', count: model.concepts.length },
    { id: 'metric', label: 'Metrics', count: model.sql_attributes.length },
    { id: 'join', label: 'Joins', count: model.relationships.length },
    { id: 'term', label: 'Terms', count: model.terms.length },
  ]

  return (
    <div className="grid gap-4 lg:grid-cols-12">
      {/* Left: Searchable Glossary Tree */}
      <div className="flex flex-col gap-3 rounded-xl border border-border p-3 lg:col-span-5">
        <div className="relative">
          <Search
            className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-muted-foreground"
            aria-hidden="true"
          />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search concepts, metrics, joins, terms…"
            className="h-8 w-full rounded-md border border-input bg-background pr-3 pl-8 text-xs"
          />
        </div>
        <div className="flex flex-wrap gap-1">
          {filterButtons.map((btn) => (
            <button
              key={btn.id}
              type="button"
              onClick={() => setFilter(btn.id)}
              className={cn(
                'rounded-md px-2 py-1 text-[11px] font-medium transition-colors',
                filter === btn.id
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted/60 text-muted-foreground hover:bg-muted hover:text-foreground',
              )}
            >
              {btn.label} ({btn.count})
            </button>
          ))}
        </div>
        <div className="max-h-[540px] space-y-1 overflow-y-auto pr-1">
          {items.length === 0 ? (
            <p className="py-8 text-center text-xs text-muted-foreground">
              No definitions match your filter.
            </p>
          ) : (
            items.map((item) => {
              const isSelected = selected?.kind === item.kind && selected.id === item.id
              return (
                <button
                  key={`${item.kind}-${item.id}`}
                  type="button"
                  onClick={() => setSelected({ kind: item.kind, id: item.id })}
                  className={cn(
                    'flex w-full items-start justify-between gap-2 rounded-lg border px-3 py-2 text-left transition-colors',
                    isSelected
                      ? 'border-primary bg-muted/70'
                      : 'border-transparent hover:bg-muted/40',
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      {item.needsAttention && (
                        <AlertTriangle
                          className="h-3.5 w-3.5 shrink-0 text-amber-600"
                          aria-label="Needs table link"
                        />
                      )}
                      <span className="truncate text-xs font-semibold">{item.label}</span>
                    </div>
                    <p className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">
                      {item.subtitle}
                    </p>
                  </div>
                  <Badge variant="outline" className="shrink-0 text-[10px] capitalize">
                    {item.kind}
                  </Badge>
                </button>
              )
            })
          )}
        </div>
      </div>

      {/* Right: Full Inspector */}
      <div className="rounded-xl border border-border p-5 lg:col-span-7">
        {activeConcept && (
          <ConceptInspector
            key={activeConcept.id}
            concept={activeConcept}
            tables={tables}
            editable={editable}
            onSaved={onMutated}
            onDeleted={() => {
              setSelected(null)
              onMutated()
            }}
          />
        )}
        {activeMetric && (
          <MetricInspector
            key={activeMetric.id}
            metric={activeMetric}
            editable={editable}
            onSaved={onMutated}
            onDeleted={() => {
              setSelected(null)
              onMutated()
            }}
          />
        )}
        {activeJoin && (
          <JoinInspector
            key={activeJoin.id}
            join={activeJoin}
            fromName={conceptById.get(activeJoin.from_concept_id) ?? '?'}
            toName={conceptById.get(activeJoin.to_concept_id) ?? '?'}
            editable={editable}
            onSaved={onMutated}
            onDeleted={() => {
              setSelected(null)
              onMutated()
            }}
          />
        )}
        {activeTerm && (
          <TermInspector
            key={activeTerm.id}
            term={activeTerm}
            editable={editable}
            onSaved={onMutated}
            onDeleted={() => {
              setSelected(null)
              onMutated()
            }}
          />
        )}
        {!activeConcept && !activeMetric && !activeJoin && !activeTerm && (
          <div className="flex h-full min-h-[240px] items-center justify-center text-center text-sm text-muted-foreground">
            Select a concept, metric, join, or term on the left to inspect or edit it.
          </div>
        )}
      </div>
    </div>
  )
}

function ConceptInspector({
  concept,
  tables,
  editable,
  onSaved,
  onDeleted,
}: {
  concept: OntologyVersionDetail['concepts'][number]
  tables: ReadonlyArray<SourceTableItem>
  editable: boolean
  onSaved: () => void
  onDeleted: () => void
}) {
  const [name, setName] = useState(concept.name)
  const [description, setDescription] = useState(concept.description)
  const [primaryTableId, setPrimaryTableId] = useState<string>(concept.primary_table_id ?? '')
  const [subtypeFilterSql, setSubtypeFilterSql] = useState(concept.subtype_filter_sql ?? '')
  const [audience, setAudience] = useState<'internal_only' | 'b2b2b_exposed'>(concept.audience)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setFeedback(null)
    try {
      const res = await updateDraftConceptFn({
        data: {
          conceptId: concept.id,
          name: name.trim(),
          description: description.trim(),
          primaryTableId: primaryTableId || null,
          subtypeFilterSql: subtypeFilterSql.trim() || null,
          audience,
        },
      })
      if (res.ok) {
        setFeedback({ kind: 'ok', text: 'Concept saved.' })
        onSaved()
      } else {
        setFeedback({ kind: 'err', text: res.error })
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      const res = await deleteDraftConceptFn({ data: { conceptId: concept.id } })
      if (res.ok) onDeleted()
      else setFeedback({ kind: 'err', text: res.error })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-base font-semibold">{concept.name}</h3>
          <Badge variant={concept.status === 'certified' ? 'success' : 'secondary'}>
            {concept.status}
          </Badge>
        </div>
        {editable && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => void remove()}
            className="text-muted-foreground hover:text-destructive"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Delete
          </Button>
        )}
      </div>

      {!primaryTableId && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          This concept is not linked to a physical table yet. Pick one below to clear the publish
          health check.
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-xs">
          <span className="font-medium">Concept name</span>
          <input
            type="text"
            disabled={!editable}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          />
        </label>
        <label className="space-y-1 text-xs">
          <span className="font-medium">Audience</span>
          <select
            disabled={!editable}
            value={audience}
            onChange={(e) =>
              setAudience(e.target.value === 'b2b2b_exposed' ? 'b2b2b_exposed' : 'internal_only')
            }
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          >
            <option value="b2b2b_exposed">{AUDIENCE_LABELS.b2b2b_exposed}</option>
            <option value="internal_only">{AUDIENCE_LABELS.internal_only}</option>
          </select>
        </label>
      </div>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Primary physical table</span>
        <select
          disabled={!editable}
          value={primaryTableId}
          onChange={(e) => setPrimaryTableId(e.target.value)}
          className="w-full rounded-md border border-input bg-background px-3 py-1.5 font-mono text-xs disabled:opacity-60"
        >
          <option value="">— Unlinked —</option>
          {tables.map((t) => (
            <option key={t.id} value={t.id}>
              {t.schema_name}.{t.table_name}
            </option>
          ))}
        </select>
      </label>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Business definition</span>
        <textarea
          rows={3}
          disabled={!editable}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-md border border-input bg-background p-2.5 text-sm disabled:opacity-60"
        />
      </label>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Subtype filter SQL (optional)</span>
        <input
          type="text"
          disabled={!editable}
          value={subtypeFilterSql}
          onChange={(e) => setSubtypeFilterSql(e.target.value)}
          placeholder="e.g., cabin_class = 'first'"
          className="w-full rounded-md border border-input bg-background px-3 py-1.5 font-mono text-xs disabled:opacity-60"
        />
      </label>

      {editable && (
        <div className="flex items-center gap-3">
          <Button type="submit" size="sm" disabled={busy || !name.trim() || !description.trim()}>
            {busy ? 'Saving…' : 'Save concept'}
          </Button>
          {feedback && (
            <span
              role="status"
              className={cn(
                'text-xs',
                feedback.kind === 'err' ? 'text-destructive' : 'text-emerald-700',
              )}
            >
              {feedback.text}
            </span>
          )}
        </div>
      )}
    </form>
  )
}

function MetricInspector({
  metric,
  editable,
  onSaved,
  onDeleted,
}: {
  metric: OntologyVersionDetail['sql_attributes'][number]
  editable: boolean
  onSaved: () => void
  onDeleted: () => void
}) {
  const [name, setName] = useState(metric.name)
  const [description, setDescription] = useState(metric.description ?? '')
  const [sqlExpression, setSqlExpression] = useState(metric.sql_expression)
  const [audience, setAudience] = useState<'internal_only' | 'b2b2b_exposed'>(metric.audience)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setFeedback(null)
    try {
      const res = await updateDraftMetricFn({
        data: {
          metricId: metric.id,
          name: name.trim(),
          description: description.trim() || undefined,
          sqlExpression: sqlExpression.trim(),
          audience,
        },
      })
      if (res.ok) {
        setFeedback({ kind: 'ok', text: 'Metric saved.' })
        onSaved()
      } else {
        setFeedback({ kind: 'err', text: res.error })
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      const res = await deleteDraftMetricFn({ data: { metricId: metric.id } })
      if (res.ok) onDeleted()
      else setFeedback({ kind: 'err', text: res.error })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-base font-semibold">{metric.name}</h3>
          <Badge variant="outline" className="font-mono text-[11px]">
            {metric.dialect}
          </Badge>
        </div>
        {editable && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => void remove()}
            className="text-muted-foreground hover:text-destructive"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Delete
          </Button>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-xs">
          <span className="font-medium">Metric name</span>
          <input
            type="text"
            disabled={!editable}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          />
        </label>
        <label className="space-y-1 text-xs">
          <span className="font-medium">Audience</span>
          <select
            disabled={!editable}
            value={audience}
            onChange={(e) =>
              setAudience(e.target.value === 'b2b2b_exposed' ? 'b2b2b_exposed' : 'internal_only')
            }
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          >
            <option value="b2b2b_exposed">{AUDIENCE_LABELS.b2b2b_exposed}</option>
            <option value="internal_only">{AUDIENCE_LABELS.internal_only}</option>
          </select>
        </label>
      </div>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Description</span>
        <textarea
          rows={2}
          disabled={!editable}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-md border border-input bg-background p-2.5 text-sm disabled:opacity-60"
        />
      </label>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">SQL expression</span>
        <textarea
          rows={4}
          disabled={!editable}
          value={sqlExpression}
          onChange={(e) => setSqlExpression(e.target.value)}
          className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs disabled:opacity-60"
        />
      </label>

      {editable && (
        <div className="flex items-center gap-3">
          <Button type="submit" size="sm" disabled={busy || !name.trim() || !sqlExpression.trim()}>
            {busy ? 'Saving…' : 'Save metric'}
          </Button>
          {feedback && (
            <span
              role="status"
              className={cn(
                'text-xs',
                feedback.kind === 'err' ? 'text-destructive' : 'text-emerald-700',
              )}
            >
              {feedback.text}
            </span>
          )}
        </div>
      )}
    </form>
  )
}

function JoinInspector({
  join,
  fromName,
  toName,
  editable,
  onSaved,
  onDeleted,
}: {
  join: OntologyVersionDetail['relationships'][number]
  fromName: string
  toName: string
  editable: boolean
  onSaved: () => void
  onDeleted: () => void
}) {
  const [joinSql, setJoinSql] = useState(join.join_sql)
  const [audience, setAudience] = useState<'internal_only' | 'b2b2b_exposed'>(
    join.audience ?? 'b2b2b_exposed',
  )
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setFeedback(null)
    try {
      const res = await updateDraftRelationshipFn({
        data: { relationshipId: join.id, joinSql: joinSql.trim(), audience },
      })
      if (res.ok) {
        setFeedback({ kind: 'ok', text: 'Join saved.' })
        onSaved()
      } else {
        setFeedback({ kind: 'err', text: res.error })
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      const res = await deleteDraftRelationshipFn({ data: { relationshipId: join.id } })
      if (res.ok) onDeleted()
      else setFeedback({ kind: 'err', text: res.error })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold">{join.relation_name}</h3>
          <p className="text-xs text-muted-foreground">
            {fromName} → {toName} · {join.cardinality}
          </p>
        </div>
        {editable && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => void remove()}
            className="text-muted-foreground hover:text-destructive"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Delete
          </Button>
        )}
      </div>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Audience</span>
        <select
          disabled={!editable}
          value={audience}
          onChange={(e) =>
            setAudience(e.target.value === 'b2b2b_exposed' ? 'b2b2b_exposed' : 'internal_only')
          }
          className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
        >
          <option value="b2b2b_exposed">{AUDIENCE_LABELS.b2b2b_exposed}</option>
          <option value="internal_only">{AUDIENCE_LABELS.internal_only}</option>
        </select>
      </label>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Join predicate SQL</span>
        <textarea
          rows={3}
          disabled={!editable}
          value={joinSql}
          onChange={(e) => setJoinSql(e.target.value)}
          className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs disabled:opacity-60"
        />
      </label>

      {editable && (
        <div className="flex items-center gap-3">
          <Button type="submit" size="sm" disabled={busy || !joinSql.trim()}>
            {busy ? 'Saving…' : 'Save join'}
          </Button>
          {feedback && (
            <span
              role="status"
              className={cn(
                'text-xs',
                feedback.kind === 'err' ? 'text-destructive' : 'text-emerald-700',
              )}
            >
              {feedback.text}
            </span>
          )}
        </div>
      )}
    </form>
  )
}

function TermInspector({
  term,
  editable,
  onSaved,
  onDeleted,
}: {
  term: OntologyVersionDetail['terms'][number]
  editable: boolean
  onSaved: () => void
  onDeleted: () => void
}) {
  const [name, setName] = useState(term.term)
  const [synonymsText, setSynonymsText] = useState(term.synonyms.join(', '))
  const [audience, setAudience] = useState<'internal_only' | 'b2b2b_exposed'>(
    term.audience ?? 'b2b2b_exposed',
  )
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setFeedback(null)
    try {
      const synonyms = synonymsText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
      const res = await updateDraftTermFn({
        data: { termId: term.id, term: name.trim(), synonyms, audience },
      })
      if (res.ok) {
        setFeedback({ kind: 'ok', text: 'Term saved.' })
        onSaved()
      } else {
        setFeedback({ kind: 'err', text: res.error })
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      const res = await deleteDraftTermFn({ data: { termId: term.id } })
      if (res.ok) onDeleted()
      else setFeedback({ kind: 'err', text: res.error })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{term.term}</h3>
        {editable && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => void remove()}
            className="text-muted-foreground hover:text-destructive"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            Delete
          </Button>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-xs">
          <span className="font-medium">Term</span>
          <input
            type="text"
            disabled={!editable}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          />
        </label>
        <label className="space-y-1 text-xs">
          <span className="font-medium">Audience</span>
          <select
            disabled={!editable}
            value={audience}
            onChange={(e) =>
              setAudience(e.target.value === 'b2b2b_exposed' ? 'b2b2b_exposed' : 'internal_only')
            }
            className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
          >
            <option value="b2b2b_exposed">{AUDIENCE_LABELS.b2b2b_exposed}</option>
            <option value="internal_only">{AUDIENCE_LABELS.internal_only}</option>
          </select>
        </label>
      </div>

      <label className="block space-y-1 text-xs">
        <span className="font-medium">Synonyms (comma-separated)</span>
        <input
          type="text"
          disabled={!editable}
          value={synonymsText}
          onChange={(e) => setSynonymsText(e.target.value)}
          placeholder="e.g., revenue, ARR, recurring revenue"
          className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm disabled:opacity-60"
        />
      </label>

      {editable && (
        <div className="flex items-center gap-3">
          <Button type="submit" size="sm" disabled={busy || !name.trim()}>
            {busy ? 'Saving…' : 'Save term'}
          </Button>
          {feedback && (
            <span
              role="status"
              className={cn(
                'text-xs',
                feedback.kind === 'err' ? 'text-destructive' : 'text-emerald-700',
              )}
            >
              {feedback.text}
            </span>
          )}
        </div>
      )}
    </form>
  )
}
