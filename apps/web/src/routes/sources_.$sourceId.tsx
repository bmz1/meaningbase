import { Link, createFileRoute } from '@tanstack/react-router'
import { ArrowRight, Check, ChevronRight } from 'lucide-react'
import { useEffect, useState } from 'react'
import { OntologyChat } from '~/components/chat/chat'
import { VercelChat } from '~/components/chat/vercel-chat'
import { CustomerAccess } from '~/components/sources/customer-access'
import { ModelHealthBanner, useModelHealth } from '~/components/sources/model-health'
import { SourceModel } from '~/components/sources/source-model'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { useWorkspace } from '~/lib/workspace-context'
import { cn } from '~/lib/utils'
import {
  type AskResponse,
  type DataSourceItem,
  createGoldenQueryFn,
  listGoldenQueriesFn,
  profileSourceFn,
  publishVersionFn,
} from '~/server/api'

const views = ['overview', 'model', 'test', 'ask', 'customer'] as const
type View = (typeof views)[number]

export const Route = createFileRoute('/sources_/$sourceId')({
  validateSearch: (search: { view?: View }) => ({
    view: search.view && views.includes(search.view) ? search.view : undefined,
  }),
  component: SourcePage,
})

function SourcePage() {
  const { sourceId } = Route.useParams()
  const { view = 'overview' } = Route.useSearch()
  const { sources, isLoading, refreshSources } = useWorkspace()
  const source = sources.find((item) => item.id === sourceId)

  if (!source)
    return (
      <div className="mx-auto max-w-5xl space-y-3 px-5 py-8">
        <Link to="/sources" className="text-sm underline underline-offset-4">
          Data sources
        </Link>
        <h1 className="text-xl font-semibold">
          {isLoading ? 'Loading data source…' : 'Data source unavailable'}
        </h1>
        {!isLoading && (
          <Button variant="outline" onClick={() => void refreshSources()}>
            Retry
          </Button>
        )}
      </div>
    )

  return <SourceDashboard key={source.id} source={source} view={view} refresh={refreshSources} />
}

function SourceDashboard({
  source,
  view,
  refresh,
}: {
  source: DataSourceItem
  view: View
  refresh: () => Promise<DataSourceItem[]>
}) {
  const [profiling, setProfiling] = useState(false)
  const [profileError, setProfileError] = useState('')
  const published = source.published_version
  const draft = source.latest_version?.status === 'draft' ? source.latest_version : null
  const hasModel = Boolean(source.latest_version)
  const health = useModelHealth(view === 'overview' ? source.latest_version?.id : undefined)
  const currentStep = !source.table_count ? 0 : !hasModel ? 1 : draft ? 2 : 3
  const currentAction = ['Retry profiling', 'Build model', 'Test draft', 'Ask a question'][
    currentStep
  ]

  async function profile() {
    setProfiling(true)
    setProfileError('')
    try {
      const result = await profileSourceFn({ data: { sourceId: source.id } })
      if (!result.ok) setProfileError(result.error)
      else if (!result.data.tables_profiled)
        setProfileError('No tables were found. Check the schemas and read permissions.')
      await refresh()
    } catch {
      setProfileError('Profiling could not be completed. Try again.')
    } finally {
      setProfiling(false)
    }
  }

  useEffect(() => {
    if (view === 'ask' && published) localStorage.setItem('ontosql:last-source', source.id)
  }, [published, source.id, view])

  const tabs: { value: View; label: string }[] = [
    { value: 'overview', label: 'Overview' },
    { value: 'model', label: 'Business model' },
    { value: 'test', label: 'Test questions' },
    { value: 'customer', label: 'Customer access' },
  ]
  const workflow: { label: string; detail: string; done: boolean; to: View }[] = [
    {
      label: 'Connect',
      detail: source.table_count
        ? `${source.table_count} tables profiled`
        : 'Schema profiling needed',
      done: source.table_count > 0,
      to: 'overview',
    },
    {
      label: 'Build model',
      detail: hasModel ? `Model v${source.latest_version?.version_num}` : 'Generate a draft',
      done: hasModel,
      to: 'model',
    },
    {
      label: 'Test & publish',
      detail: draft
        ? `Draft v${draft.version_num} ready to test`
        : published
          ? `Published v${published.version_num}`
          : 'Validate with a question',
      done: Boolean(published && !draft),
      to: 'test',
    },
    {
      label: 'Ask questions',
      detail: published
        ? `Using published v${published.version_num}`
        : 'Available after publishing',
      done: false,
      to: 'ask',
    },
  ]

  return (
    <div
      className={cn(
        'mx-auto max-w-6xl px-5 py-8 lg:px-8',
        // The Ask view fills the window so only the conversation scrolls.
        view === 'ask' ? 'flex flex-col gap-6 md:h-full md:py-6' : 'space-y-6',
      )}
    >
      <header className="shrink-0 space-y-3">
        <nav
          aria-label="Breadcrumb"
          className="flex items-center gap-1 text-sm text-muted-foreground"
        >
          <Link to="/sources" className="hover:underline">
            Data sources
          </Link>
          <ChevronRight className="h-4 w-4" aria-hidden="true" />
          <span aria-current="page">{source.name}</span>
        </nav>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{source.name}</h1>
          <Badge variant="outline">
            {source.dialect === 'postgres' ? 'PostgreSQL' : 'ClickHouse'}
          </Badge>
          {published && <Badge variant="success">Published v{published.version_num}</Badge>}
          {draft && <Badge variant="warning">Draft v{draft.version_num}</Badge>}
        </div>
        {view !== 'ask' && (
          <nav aria-label="Data source" className="flex flex-wrap gap-1 border-b border-border">
            {tabs.map(({ value, label }) => (
              <Link
                key={value}
                to="/sources/$sourceId"
                params={{ sourceId: source.id }}
                search={{ view: value === 'overview' ? undefined : value }}
                aria-current={view === value ? 'page' : undefined}
                className={cn(
                  'border-b-2 px-2.5 py-2 text-sm',
                  view === value
                    ? 'border-primary font-semibold'
                    : 'border-transparent text-muted-foreground hover:text-foreground',
                )}
              >
                {label}
              </Link>
            ))}
          </nav>
        )}
      </header>

      {view === 'overview' && (
        <>
          <ModelHealthBanner
            report={health}
            published={source.latest_version?.status === 'published'}
            action={
              <Button asChild size="sm" variant="outline">
                <Link
                  to="/sources/$sourceId"
                  params={{ sourceId: source.id }}
                  search={{ view: 'model' }}
                >
                  Review model
                </Link>
              </Button>
            }
          />
          <section
            aria-label="Source setup"
            className="space-y-4 rounded-xl border border-border p-5"
          >
            <h2 className="text-base font-semibold">Setup progress</h2>
            <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {workflow.map(({ label, detail, done, to }, index) => (
                <li key={to} aria-current={index === currentStep ? 'step' : undefined}>
                  <Link
                    to="/sources/$sourceId"
                    params={{ sourceId: source.id }}
                    search={{ view: to === 'overview' ? undefined : to }}
                    className={cn(
                      'block h-full rounded-lg border p-3 hover:bg-muted/50',
                      index === currentStep ? 'border-primary' : 'border-border',
                    )}
                  >
                    <span className="flex items-center gap-2 text-sm font-medium">
                      {done ? (
                        <Check className="h-4 w-4 text-emerald-600" aria-label="Complete" />
                      ) : (
                        <span className="text-muted-foreground">{index + 1}</span>
                      )}
                      {label}
                    </span>
                    <span className="mt-1 block text-xs text-muted-foreground">{detail}</span>
                  </Link>
                </li>
              ))}
            </ol>
            {currentStep === 0 ? (
              <Button disabled={profiling} onClick={() => void profile()}>
                {profiling ? 'Reading schema…' : currentAction}
              </Button>
            ) : (
              <Button asChild>
                <Link
                  to="/sources/$sourceId"
                  params={{ sourceId: source.id }}
                  search={{ view: workflow[currentStep]?.to }}
                >
                  {currentAction}
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </Button>
            )}
            {profileError && (
              <p role="alert" className="text-sm text-destructive">
                {profileError}
              </p>
            )}
          </section>
          <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border p-5">
            <div>
              <h2 className="text-sm font-semibold">Database schema</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {source.last_profiled_at
                  ? `Last profiled ${new Date(source.last_profiled_at).toLocaleDateString()}`
                  : 'Waiting for first schema profile'}
              </p>
            </div>
            {source.table_count > 0 && (
              <Button variant="outline" disabled={profiling} onClick={() => void profile()}>
                {profiling ? 'Reading schema…' : 'Refresh schema'}
              </Button>
            )}
          </section>
        </>
      )}
      {view === 'model' && <SourceModel source={source} refresh={refresh} />}
      {view === 'test' && (
        <TestQuestions key={draft?.id ?? 'published'} source={source} refresh={refresh} />
      )}
      {view === 'customer' && (
        <CustomerAccess key={published?.id} source={source} refresh={refresh} />
      )}
      {view === 'ask' &&
        (published ? (
          <SourceAsk key={published.id} source={source} version={published} conversational />
        ) : (
          <p className="rounded-lg border p-5 text-sm">
            Publish a business model for {source.name} to start asking questions.
          </p>
        ))}
    </div>
  )
}

type Version = NonNullable<DataSourceItem['latest_version']>

function SourceAsk({
  source,
  version,
  onAnswered,
  conversational = false,
}: {
  source: DataSourceItem
  version: Version
  onAnswered?: (response: AskResponse) => void
  /** Multi-turn agent chat; single-question mode is kept for testing drafts and saving examples. */
  conversational?: boolean
}) {
  const [starters, setStarters] = useState<string[]>([])
  useEffect(() => {
    let current = true
    void listGoldenQueriesFn({ data: { sourceId: source.id } })
      .then((examples) => {
        if (current)
          setStarters(
            examples
              .filter(
                (example) =>
                  example.version_id === version.id && example.execution_mode === 'internal',
              )
              .map((example) => example.question)
              .slice(0, 3),
          )
      })
      .catch(() => undefined)
    return () => {
      current = false
    }
  }, [source.id, version.id])

  const sourceLabel = `${source.name} · ${version.status === 'published' ? 'Published' : 'Draft'} v${version.version_num}`

  if (conversational)
    return (
      <VercelChat
        versionId={version.id}
        sourceLabel={sourceLabel}
        starterQuestions={starters}
        className="h-[75dvh] min-h-[420px] md:h-auto md:min-h-0 md:flex-1"
      />
    )

  return (
    <OntologyChat
      mode="internal"
      versionId={version.id}
      starterQuestions={starters}
      sourceLabel={sourceLabel}
      onAnswered={onAnswered}
    />
  )
}

function TestQuestions({
  source,
  refresh,
}: {
  source: DataSourceItem
  refresh: () => Promise<DataSourceItem[]>
}) {
  const [tested, setTested] = useState<AskResponse | null>(null)
  const [savingExample, setSavingExample] = useState(false)
  const [savedExample, setSavedExample] = useState<string | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [error, setError] = useState('')
  const draft = source.latest_version?.status === 'draft' ? source.latest_version : null
  const health = useModelHealth(draft?.id)
  const blocked = health?.status === 'blocked'

  if (!draft)
    return (
      <section className="space-y-3 rounded-xl border border-border p-5">
        <h2 className="font-semibold">
          {source.published_version ? 'Model published' : 'Create a draft first'}
        </h2>
        <Button asChild variant="outline">
          <Link
            to="/sources/$sourceId"
            params={{ sourceId: source.id }}
            search={{ view: source.published_version ? 'ask' : 'model' }}
          >
            {source.published_version ? 'Ask questions' : 'Build model'}
          </Link>
        </Button>
      </section>
    )

  async function publish(versionId: string) {
    setPublishing(true)
    setError('')
    try {
      const result = await publishVersionFn({ data: { versionId } })
      if (result.ok) await refresh()
      else setError(result.error)
    } catch {
      setError('Could not publish the model. Try again.')
    } finally {
      setPublishing(false)
    }
  }

  async function saveExample(answer: AskResponse, versionId: string) {
    if (!answer.guarded_sql) return
    setSavingExample(true)
    setError('')
    try {
      const result = await createGoldenQueryFn({
        data: {
          sourceId: source.id,
          versionId,
          question: answer.question,
          certifiedSql: answer.guarded_sql,
          dialect: source.dialect,
          executionMode: 'internal',
        },
      })
      if (result.ok) setSavedExample(answer.question)
      else setError(result.error)
    } catch {
      setError('Could not save this example. Try again.')
    } finally {
      setSavingExample(false)
    }
  }

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Test draft v{draft.version_num}</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Run a question with a known answer and check the result before publishing.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {tested?.guarded_sql && (
            <Button
              variant="outline"
              disabled={savingExample || publishing || savedExample === tested.question}
              onClick={() => void saveExample(tested, draft.id)}
            >
              {savedExample === tested.question
                ? 'Example saved'
                : savingExample
                  ? 'Saving example…'
                  : 'Save as example'}
            </Button>
          )}
          <Button
            disabled={!tested || publishing || savingExample || blocked}
            title={blocked ? 'Fix the problems listed below before publishing.' : undefined}
            onClick={() => void publish(draft.id)}
          >
            {publishing ? 'Publishing…' : 'Publish model'}
          </Button>
        </div>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <ModelHealthBanner
        report={health}
        action={
          blocked ? (
            <Button asChild size="sm" variant="outline">
              <Link
                to="/sources/$sourceId"
                params={{ sourceId: source.id }}
                search={{ view: 'model' }}
              >
                Fix in model
              </Link>
            </Button>
          ) : undefined
        }
      />
      <SourceAsk source={source} version={draft} onAnswered={setTested} />
    </section>
  )
}
