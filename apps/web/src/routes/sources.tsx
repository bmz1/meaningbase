import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { ArrowRight, Database, Plus } from 'lucide-react'
import { useState } from 'react'
import { cn } from '~/lib/utils'
import { AddSourceWizard } from '~/components/sources/add-source-wizard'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { useWorkspace } from '~/lib/workspace-context'

export const Route = createFileRoute('/sources')({ component: SourcesPage })

function SourcesPage() {
  const { sources, refreshSources, isLoading, sourceError } = useWorkspace()
  const [adding, setAdding] = useState(false)
  const navigate = useNavigate()

  return (
    <div
      className={cn(
        'mx-auto space-y-6 px-5 py-8 lg:px-8',
        adding ? 'max-w-2xl lg:box-content' : 'max-w-5xl',
      )}
    >
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            {adding ? 'Add data source' : 'Data sources'}
          </h1>
          {!adding && (
            <p className="mt-1 text-sm text-muted-foreground">
              Connect a database, review its business model, and make it available in Ask.
            </p>
          )}
        </div>
        {!adding && !sourceError && (
          <Button onClick={() => setAdding(true)}>
            <Plus className="h-4 w-4" /> Add data source
          </Button>
        )}
      </header>
      {adding ? (
        <AddSourceWizard
          onCancel={() => setAdding(false)}
          onSaved={async (sourceId) => {
            await refreshSources()
            await navigate({
              to: '/sources/$sourceId',
              params: { sourceId },
              search: { view: undefined },
            })
          }}
        />
      ) : isLoading ? (
        <p role="status" className="text-sm text-muted-foreground">
          Loading data sources…
        </p>
      ) : sourceError ? (
        <div className="space-y-3 rounded-xl border border-border p-5">
          <p role="alert" className="text-sm">
            Data sources could not be loaded.
          </p>
          <Button variant="outline" onClick={() => void refreshSources()}>
            Retry
          </Button>
          <Button asChild variant="ghost">
            <Link to="/chat" search={{ sample: true }}>
              Try sample data
            </Link>
          </Button>
        </div>
      ) : sources.length ? (
        <ul className="divide-y divide-border rounded-xl border border-border">
          {sources.map((source) => (
            <li key={source.id}>
              <Link
                to="/sources/$sourceId"
                params={{ sourceId: source.id }}
                search={{ view: undefined }}
                className="flex min-w-0 items-center gap-3 p-4 hover:bg-muted/50"
              >
                <Database className="h-5 w-5 shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold">{source.name}</span>
                  <span className="text-xs text-muted-foreground">
                    {source.dialect === 'postgres' ? 'PostgreSQL' : 'ClickHouse'} ·{' '}
                    {source.table_count} tables
                  </span>
                </span>
                <span className="flex flex-wrap justify-end gap-2">
                  {source.published_version && (
                    <Badge variant="success">
                      Published v{source.published_version.version_num}
                    </Badge>
                  )}
                  {source.latest_version?.status === 'draft' ? (
                    <Badge variant="warning">Draft v{source.latest_version.version_num}</Badge>
                  ) : null}
                  {!source.latest_version && (
                    <Badge variant="secondary">
                      {source.table_count ? 'Ready to build' : 'Needs profiling'}
                    </Badge>
                  )}
                </span>
                <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <div className="space-y-3 rounded-xl border border-dashed border-border px-6 py-10 text-center">
          <h2 className="font-semibold">Ask questions about your data</h2>
          <p className="text-sm text-muted-foreground">
            Connect your first database or see an example using the sample airline data.
          </p>
          <Button asChild variant="outline">
            <Link to="/chat" search={{ sample: true }}>
              Try sample data
            </Link>
          </Button>
        </div>
      )}
    </div>
  )
}
