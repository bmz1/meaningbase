import { Link } from '@tanstack/react-router'
import { Loader2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { OntologyGraph } from '~/components/dashboard/ontology-graph'
import { ModelHealthBanner, useModelHealth } from '~/components/sources/model-health'
import { SourceAnnotations } from '~/components/sources/source-annotations'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import {
  type DataSourceItem,
  type DemoOntologyResponse,
  type OntologyVersionDetail,
  type SourceTableItem,
  autoDraftSourceFn,
  exportOssieYamlFn,
  getOntologyVersionFn,
  listSourceTablesFn,
  updateDraftConceptFn,
  updateDraftRelationshipFn,
} from '~/server/api'

export function SourceModel({
  source,
  refresh,
}: {
  source: DataSourceItem
  refresh: () => Promise<DataSourceItem[]>
}) {
  const version = source.latest_version
  const [detail, setDetail] = useState<OntologyVersionDetail | null>(null)
  const [tables, setTables] = useState<SourceTableItem[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [draftError, setDraftError] = useState(false)
  const [draftNote, setDraftNote] = useState('')
  const [yaml, setYaml] = useState('')
  const [revision, setRevision] = useState(0)
  const versionId = version?.id
  const health = useModelHealth(versionId, revision)

  useEffect(() => {
    if (!versionId) return
    let current = true
    void Promise.all([
      getOntologyVersionFn({ data: { versionId } }),
      listSourceTablesFn({ data: { sourceId: source.id } }),
    ])
      .then(([model, sourceTables]) => {
        if (!current) return
        setDetail(model?.data_source_id === source.id ? model : null)
        setTables(sourceTables)
      })
      .catch(() => {
        if (current) setDetail(null)
      })
    return () => {
      current = false
    }
  }, [revision, source.id, versionId])

  async function draft(forceHeuristic = false) {
    setBusy(true)
    setError('')
    setDraftError(false)
    setDraftNote('')
    setYaml('')
    try {
      const result = await autoDraftSourceFn({ data: { sourceId: source.id, forceHeuristic } })
      if (result.ok) {
        setDraftNote(
          result.data.draft_mode === 'llm'
            ? `Draft generated with ${result.data.model_used}.`
            : 'Draft built from the profiled schema.',
        )
        await refresh()
      } else {
        await showDraftError(result.error)
      }
    } catch {
      await showDraftError('Could not generate the draft. Try again.')
    } finally {
      setBusy(false)
    }
  }

  async function showDraftError(message: string) {
    const current = (await refresh()).find((item) => item.id === source.id)?.latest_version
    if (current?.status === 'draft' && current.id !== versionId) {
      setDraftNote('A new draft is ready to review.')
      return
    }
    setError(message)
    setDraftError(true)
  }

  if (!source.table_count)
    return (
      <p className="rounded-lg border p-5 text-sm">
        Profile {source.name} to build its business model.
      </p>
    )

  const model = detail?.id === versionId ? detail : null

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Business model</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Review how business terms and joins map to {source.name}.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {version?.status === 'draft' ? (
            <Button asChild>
              <Link
                to="/sources/$sourceId"
                params={{ sourceId: source.id }}
                search={{ view: 'test' }}
              >
                Test draft
              </Link>
            </Button>
          ) : (
            <Button disabled={busy} onClick={() => void draft()}>
              {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              {busy ? 'Building model…' : version ? 'Create new draft' : 'Generate draft'}
            </Button>
          )}
        </div>
      </div>
      {error && (
        <div className="space-y-3 rounded-lg border border-border p-4">
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
          {draftError && (
            <div className="flex flex-wrap gap-2">
              <Button asChild size="sm" variant="outline">
                <Link to="/settings" hash="generation">
                  Change generation model
                </Link>
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void draft(true)}>
                Draft from schema
              </Button>
            </div>
          )}
        </div>
      )}
      <ModelHealthBanner report={health} published={version?.status === 'published'} />
      {busy && <DraftProgress sourceName={source.name} />}
      {draftNote && (
        <p role="status" className="text-sm text-muted-foreground">
          {draftNote}
        </p>
      )}
      {version &&
        (model ? (
          <Tabs defaultValue="catalog" className="space-y-4">
            <TabsList>
              <TabsTrigger value="catalog">Definitions & joins</TabsTrigger>
              <TabsTrigger value="graph">Graph</TabsTrigger>
              <TabsTrigger value="rules">Rules & examples</TabsTrigger>
              <TabsTrigger value="export">Export</TabsTrigger>
            </TabsList>
            <TabsContent value="catalog" className="grid gap-3 sm:grid-cols-2">
              {model.concepts.map((concept) => (
                <ConceptCard
                  key={concept.id}
                  concept={concept}
                  editable={model.status === 'draft'}
                  onSaved={() => setRevision((value) => value + 1)}
                />
              ))}
              {model.relationships.map((join) => (
                <details key={join.id} className="rounded-lg border border-border p-4 text-sm">
                  <summary className="cursor-pointer font-medium">{join.relation_name}</summary>
                  <p className="mt-2 text-muted-foreground">{join.cardinality}</p>
                  {model.status === 'draft' ? (
                    <ModelTextEditor
                      label={`Join for ${join.relation_name}`}
                      action="Save join"
                      value={join.join_sql}
                      save={(joinSql) =>
                        updateDraftRelationshipFn({ data: { relationshipId: join.id, joinSql } })
                      }
                      onSaved={() => setRevision((value) => value + 1)}
                    />
                  ) : (
                    <pre className="mt-2 whitespace-pre-wrap break-words text-xs">
                      {join.join_sql}
                    </pre>
                  )}
                </details>
              ))}
              {model.sql_attributes.map((metric) => (
                <details key={metric.id} className="rounded-lg border border-border p-4 text-sm">
                  <summary className="cursor-pointer font-medium">{metric.name}</summary>
                  <pre className="mt-2 whitespace-pre-wrap break-words text-xs">
                    {metric.sql_expression}
                  </pre>
                </details>
              ))}
              {model.concepts.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  This model contains no concepts yet.
                </p>
              )}
            </TabsContent>
            <TabsContent value="graph">
              <OntologyGraph
                key={model.id}
                ontology={sourceGraph(model, source.dialect, tables)}
                relationships={model.relationships}
              />
            </TabsContent>
            <TabsContent value="rules">
              <SourceAnnotations
                activeSource={source}
                versionId={model.id}
                editable={model.status === 'draft'}
                onChange={() => {
                  void refresh()
                }}
              />
            </TabsContent>
            <TabsContent value="export" className="space-y-3">
              <Button
                variant="outline"
                onClick={async () => {
                  const result = await exportOssieYamlFn({ data: { versionId: model.id } })
                  if (result) setYaml(result)
                  else setError('The YAML export is unavailable. Try again.')
                }}
              >
                Load Ossie YAML
              </Button>
              {yaml && (
                <pre className="max-h-96 overflow-auto rounded-md border bg-muted p-3 text-xs">
                  {yaml}
                </pre>
              )}
            </TabsContent>
          </Tabs>
        ) : (
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <p>Model details are loading or unavailable.</p>
            <Button size="sm" variant="outline" onClick={() => setRevision((value) => value + 1)}>
              Reload model
            </Button>
          </div>
        ))}
    </section>
  )
}

function ConceptCard({
  concept,
  editable,
  onSaved,
}: {
  concept: OntologyVersionDetail['concepts'][number]
  editable: boolean
  onSaved: () => void
}) {
  return (
    <article className="space-y-2 rounded-lg border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{concept.name}</h3>
        <Badge variant={concept.status === 'certified' ? 'success' : 'secondary'}>
          {concept.status === 'certified' ? 'Certified' : 'Draft'}
        </Badge>
      </div>
      {editable ? (
        <ModelTextEditor
          label={`Definition of ${concept.name}`}
          action="Save definition"
          value={concept.description}
          save={(description) =>
            updateDraftConceptFn({ data: { conceptId: concept.id, description } })
          }
          onSaved={onSaved}
        />
      ) : (
        <p className="text-sm text-muted-foreground">{concept.description}</p>
      )}
      {concept.subtype_filter_sql && (
        <code className="break-words text-xs">{concept.subtype_filter_sql}</code>
      )}
    </article>
  )
}

function ModelTextEditor({
  label,
  action,
  value,
  save,
  onSaved,
}: {
  label: string
  action: string
  value: string
  save: (value: string) => Promise<boolean>
  onSaved: () => void
}) {
  const [text, setText] = useState(value)
  const [saving, setSaving] = useState(false)
  const [status, setStatus] = useState('')

  return (
    <form
      className="mt-2 space-y-2"
      onSubmit={async (event) => {
        event.preventDefault()
        setSaving(true)
        setStatus('')
        try {
          if (await save(text.trim())) {
            setStatus('Saved.')
            onSaved()
          } else setStatus('Could not save your edit.')
        } catch {
          setStatus('Could not save your edit.')
        } finally {
          setSaving(false)
        }
      }}
    >
      <textarea
        aria-label={label}
        rows={3}
        value={text}
        onChange={(event) => setText(event.target.value)}
        className="w-full rounded-md border border-input bg-background p-2 text-sm"
      />
      <Button
        size="sm"
        variant="outline"
        disabled={saving || !text.trim() || text.trim() === value}
      >
        {saving ? 'Saving…' : action}
      </Button>
      {status && (
        <p role="status" className="text-xs text-muted-foreground">
          {status}
        </p>
      )}
    </form>
  )
}

function sourceGraph(
  model: OntologyVersionDetail,
  dialect: DataSourceItem['dialect'],
  tables: SourceTableItem[],
): DemoOntologyResponse {
  const nameById = new Map(model.concepts.map((concept) => [concept.id, concept.name]))
  const tableById = new Map(
    tables.map((table) => [table.id, `${table.schema_name}.${table.table_name}`]),
  )
  return {
    execution_mode: 'internal',
    end_tenant_id: null,
    sample_question: '',
    tables: tables.map((table) => ({
      name: tableById.get(table.id) ?? table.table_name,
      dialect,
      audience: table.audience,
      isolation_mode: table.isolation_rule.mode,
      tenant_field: table.isolation_rule.filters?.[0]?.column ?? null,
    })),
    concepts: model.concepts.map((concept) => ({
      ...concept,
      parent: concept.parent_concept_id ? (nameById.get(concept.parent_concept_id) ?? null) : null,
      table: concept.primary_table_id ? (tableById.get(concept.primary_table_id) ?? '') : '',
      subtype_filter: concept.subtype_filter_sql ?? undefined,
    })),
    business_rules: model.business_rules.map((rule) => ({
      ...rule,
      applies_to: rule.applies_to_concept_ids.flatMap((id) => {
        const name = nameById.get(id)
        return name ? [name] : []
      }),
    })),
  }
}

const DRAFT_STEPS = [
  'Reads the profiled tables and columns',
  'Drafts business concepts, terms, metrics and rules',
  'Links each concept to its table and joins',
  'Indexes the model for search',
] as const

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return minutes ? `${minutes}m ${String(rest).padStart(2, '0')}s` : `${rest}s`
}

/** Shown while the model draft is generated. */
function DraftProgress({ sourceName }: { sourceName: string }) {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    const started = Date.now()
    const timer = window.setInterval(
      () => setElapsed(Math.floor((Date.now() - started) / 1000)),
      1000,
    )
    return () => window.clearInterval(timer)
  }, [])

  return (
    <section
      role="status"
      aria-live="polite"
      className="space-y-4 rounded-xl border border-border bg-card p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <Loader2
            className="mt-0.5 h-5 w-5 animate-spin text-muted-foreground"
            aria-hidden="true"
          />
          <div>
            <p className="text-sm font-medium">Building the business model for {sourceName}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">
              This usually takes one to a few minutes. Keep this page open.
            </p>
          </div>
        </div>
        <span className="text-xs tabular-nums text-muted-foreground" aria-label="Elapsed time">
          {formatElapsed(elapsed)}
        </span>
      </div>
      <ul className="space-y-1.5 pl-8 text-xs text-muted-foreground">
        {DRAFT_STEPS.map((label) => (
          <li key={label} className="list-disc">
            {label}
          </li>
        ))}
      </ul>
      <div className="grid gap-3 sm:grid-cols-2" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-2 rounded-lg border border-border p-4">
            <div className="h-3 w-1/3 animate-pulse rounded bg-muted" />
            <div className="h-2.5 w-5/6 animate-pulse rounded bg-muted" />
            <div className="h-2.5 w-2/3 animate-pulse rounded bg-muted" />
          </div>
        ))}
      </div>
    </section>
  )
}
