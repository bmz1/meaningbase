import { Link } from '@tanstack/react-router'
import { Copy, Loader2, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { OntologyGraph } from '~/components/dashboard/ontology-graph'
import { GlossaryEditor } from '~/components/sources/glossary-editor'
import { ModelHealthBanner, useModelHealth } from '~/components/sources/model-health'
import { SourceAnnotations } from '~/components/sources/source-annotations'
import { Button } from '~/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import {
  type DataSourceItem,
  type DemoOntologyResponse,
  type OntologyVersionDetail,
  type SourceTableItem,
  autoDraftSourceFn,
  cloneVersionFn,
  exportOssieYamlFn,
  getOntologyVersionFn,
  importOssieYamlFn,
  listSourceTablesFn,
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
  const [cloning, setCloning] = useState(false)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')
  const [draftError, setDraftError] = useState(false)
  const [draftNote, setDraftNote] = useState('')
  const [yaml, setYaml] = useState('')
  const [importText, setImportText] = useState('')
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

  async function cloneToDraft() {
    if (!version) return
    setCloning(true)
    setError('')
    setDraftError(false)
    setDraftNote('')
    try {
      const result = await cloneVersionFn({ data: { versionId: version.id } })
      if (result.ok) {
        setDraftNote(
          `Cloned v${version.version_num} into editable Draft v${result.versionNum} (preserving edits, rules, and verified examples).`,
        )
        await refresh()
      } else {
        setError(result.error)
      }
    } catch {
      setError('Could not clone this version into a new draft.')
    } finally {
      setCloning(false)
    }
  }

  async function importYaml() {
    if (!importText.trim()) return
    setImporting(true)
    setError('')
    setDraftNote('')
    try {
      const result = await importOssieYamlFn({
        data: { sourceId: source.id, yamlContent: importText },
      })
      if (result.ok) {
        setImportText('')
        setDraftNote(`Imported Ossie YAML as Draft v${result.versionNum}.`)
        await refresh()
      } else {
        setError(result.error)
      }
    } catch {
      setError('Could not import Ossie YAML.')
    } finally {
      setImporting(false)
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
            Curate business concepts, metrics, terms, and joins mapped to {source.name}.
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
          ) : version ? (
            <>
              <Button disabled={cloning || busy} onClick={() => void cloneToDraft()}>
                {cloning ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Copy className="h-4 w-4" aria-hidden="true" />
                )}
                {cloning ? 'Cloning…' : `New draft from v${version.version_num}`}
              </Button>
              <Button
                variant="outline"
                disabled={busy || cloning}
                onClick={() => void draft()}
                title="Re-run auto-draft from scratch using the schema"
              >
                {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {busy ? 'Building model…' : 'Re-draft from schema'}
              </Button>
            </>
          ) : (
            <Button disabled={busy} onClick={() => void draft()}>
              {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              {busy ? 'Building model…' : 'Generate draft'}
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
              <TabsTrigger value="catalog">Glossary & curation</TabsTrigger>
              <TabsTrigger value="graph">Graph</TabsTrigger>
              <TabsTrigger value="rules">Rules & examples</TabsTrigger>
              <TabsTrigger value="yaml">Ossie YAML</TabsTrigger>
            </TabsList>
            <TabsContent value="catalog">
              <GlossaryEditor
                model={model}
                tables={tables}
                editable={model.status === 'draft'}
                onMutated={() => setRevision((value) => value + 1)}
              />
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
                  setRevision((value) => value + 1)
                  void refresh()
                }}
              />
            </TabsContent>
            <TabsContent value="yaml" className="grid gap-4 lg:grid-cols-2">
              <div className="space-y-3 rounded-xl border border-border p-4">
                <div>
                  <h3 className="text-sm font-semibold">Export Ossie YAML</h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    Export this version as portable Ossie YAML for Git or backups.
                  </p>
                </div>
                <Button
                  size="sm"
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
              </div>
              <div className="space-y-3 rounded-xl border border-border p-4">
                <div>
                  <h3 className="text-sm font-semibold">Import Ossie YAML</h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    Paste an Ossie YAML model to create a new editable draft for {source.name}.
                  </p>
                </div>
                <textarea
                  rows={8}
                  value={importText}
                  onChange={(event) => setImportText(event.target.value)}
                  placeholder="Paste Ossie YAML here…"
                  className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs"
                />
                <Button
                  size="sm"
                  disabled={importing || !importText.trim()}
                  onClick={() => void importYaml()}
                >
                  {importing ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {importing ? 'Importing…' : 'Import as new draft'}
                </Button>
              </div>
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
