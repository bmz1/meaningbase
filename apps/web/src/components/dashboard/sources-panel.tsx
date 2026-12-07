import { CheckCircle2, Database, FileCode2, RefreshCw, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '~/components/ui/card'
import {
  type AutoDraftResponse,
  type DataSourceItem,
  autoDraftSourceFn,
  createSourceFn,
  exportOssieYamlFn,
  listSourcesFn,
  profileSourceFn,
  publishVersionFn,
} from '~/server/api'

interface SourcesPanelProps {
  initialSources: Array<DataSourceItem>
}

export function SourcesPanel({ initialSources }: SourcesPanelProps) {
  const [sources, setSources] = useState<Array<DataSourceItem>>(initialSources)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [statusMessage, setStatusMessage] = useState<string | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [lastDraft, setLastDraft] = useState<AutoDraftResponse | null>(null)
  const [ossieYaml, setOssieYaml] = useState<string | null>(null)

  async function refreshSources() {
    const fresh = await listSourcesFn()
    if (fresh) setSources(fresh)
  }

  async function handleConnectSample(dialect: 'postgres' | 'clickhouse') {
    setBusyId(`connect-${dialect}`)
    setErrorMessage(null)
    setStatusMessage(null)
    try {
      const name =
        dialect === 'postgres' ? 'Sample Airline (PostgreSQL)' : 'Sample Delays (ClickHouse)'
      const res = await createSourceFn({
        data: { name, dialect, useLocalSample: true },
      })
      if (!res.ok) {
        setErrorMessage(res.error)
      } else {
        setStatusMessage(`Connected ${res.data.name} (${res.data.dialect}).`)
        await refreshSources()
      }
    } finally {
      setBusyId(null)
    }
  }

  async function handleProfile(sourceId: string) {
    setBusyId(`profile-${sourceId}`)
    setErrorMessage(null)
    setStatusMessage(null)
    try {
      const res = await profileSourceFn({ data: { sourceId } })
      if (!res.ok) {
        setErrorMessage(res.error)
      } else {
        setStatusMessage(
          `Profiled ${res.data.tables_profiled} tables (hash ${res.data.schema_hash.slice(0, 8)}…) and proposed fail-closed B2B2B tenant policy.`,
        )
        await refreshSources()
      }
    } finally {
      setBusyId(null)
    }
  }

  async function handleAutoDraft(sourceId: string) {
    setBusyId(`draft-${sourceId}`)
    setErrorMessage(null)
    setStatusMessage(null)
    try {
      const res = await autoDraftSourceFn({ data: { sourceId } })
      if (!res.ok) {
        setErrorMessage(res.error)
      } else {
        setLastDraft(res.data)
        setStatusMessage(
          `Drafted v${res.data.version_num} via ${res.data.model_used} (${res.data.counts.concepts} concepts, ${res.data.counts.relationships} joins, ${res.data.counts.business_rules} rules).`,
        )
        const yaml = await exportOssieYamlFn({ data: { versionId: res.data.version_id } })
        setOssieYaml(yaml)
        await refreshSources()
      }
    } finally {
      setBusyId(null)
    }
  }

  async function handlePublish(versionId: string) {
    setBusyId(`publish-${versionId}`)
    setErrorMessage(null)
    try {
      const res = await publishVersionFn({ data: { versionId } })
      if (!res.ok) {
        setErrorMessage(res.error)
      } else {
        setStatusMessage(
          `Certified & published ontology v${res.data.version_num} (pg_notify sent for Valkey cache invalidation).`,
        )
        await refreshSources()
      }
    } finally {
      setBusyId(null)
    }
  }

  async function handleViewOssie(versionId: string) {
    setBusyId(`yaml-${versionId}`)
    try {
      const yaml = await exportOssieYamlFn({ data: { versionId } })
      setOssieYaml(yaml)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Database className="h-4 w-4 text-sky-600" />
              Connected Data Sources (PostgreSQL &amp; ClickHouse)
            </CardTitle>
            <CardDescription>
              Connect your databases, run the PII-safe schema profiler, auto-draft a governed
              ontology via PydanticAI, and export portable Apache Ossie YAML.
            </CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={busyId !== null}
              onClick={() => void handleConnectSample('postgres')}
            >
              + Connect Sample Postgres
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={busyId !== null}
              onClick={() => void handleConnectSample('clickhouse')}
            >
              + Connect Sample ClickHouse
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void refreshSources()}>
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {statusMessage && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
              {statusMessage}
            </div>
          )}
          {errorMessage && (
            <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
              {errorMessage}
            </div>
          )}

          {sources.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
              No live data sources registered in Postgres yet. Run{' '}
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                just infra &amp;&amp; just migrate &amp;&amp; just api
              </code>{' '}
              and click <strong>+ Connect Sample Postgres</strong> or{' '}
              <strong>+ Connect Sample ClickHouse</strong>.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-muted/50 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Source</th>
                    <th className="px-4 py-2.5 font-medium">Dialect</th>
                    <th className="px-4 py-2.5 font-medium">Tables</th>
                    <th className="px-4 py-2.5 font-medium">Ontology</th>
                    <th className="px-4 py-2.5 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {sources.map((src) => (
                    <tr key={src.id} className="hover:bg-muted/30">
                      <td className="px-4 py-2.5 font-medium">
                        <div>{src.name}</div>
                        {src.schema_hash && (
                          <div className="font-mono text-[11px] text-muted-foreground">
                            hash: {src.schema_hash.slice(0, 10)}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <Badge variant="outline">{src.dialect}</Badge>
                      </td>
                      <td className="px-4 py-2.5 tabular-nums">{src.table_count}</td>
                      <td className="px-4 py-2.5">
                        {src.latest_version ? (
                          <Badge
                            variant={
                              src.latest_version.status === 'published' ? 'success' : 'warning'
                            }
                          >
                            v{src.latest_version.version_num} ({src.latest_version.status})
                          </Badge>
                        ) : (
                          <span className="text-xs text-muted-foreground">Not drafted</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex justify-end gap-1.5">
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyId !== null}
                            onClick={() => void handleProfile(src.id)}
                          >
                            Profile
                          </Button>
                          <Button
                            size="sm"
                            disabled={busyId !== null}
                            onClick={() => void handleAutoDraft(src.id)}
                          >
                            <Sparkles className="h-3.5 w-3.5" />
                            Auto-Draft
                          </Button>
                          {src.latest_version && src.latest_version.status !== 'published' && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={busyId !== null}
                              onClick={() => void handlePublish(src.latest_version!.id)}
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Certify &amp; Publish
                            </Button>
                          )}
                          {src.latest_version && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busyId !== null}
                              onClick={() => void handleViewOssie(src.latest_version!.id)}
                            >
                              <FileCode2 className="h-3.5 w-3.5" />
                              YAML
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {ossieYaml && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileCode2 className="h-4 w-4 text-sky-600" />
              Apache Ossie YAML Snapshot
              {lastDraft && <Badge variant="info">{lastDraft.draft_mode}</Badge>}
            </CardTitle>
            <CardDescription>
              Portable semantic ontology + B2B2B tenant isolation policy (NVIDIA Auto-Ontology
              compatible).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="max-h-96 overflow-auto rounded-lg border border-border bg-muted p-4 font-mono text-xs">
              {ossieYaml}
            </pre>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
