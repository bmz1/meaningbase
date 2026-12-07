import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { useEffect } from 'react'
import { OntologyChat } from '~/components/chat/chat'
import { Button } from '~/components/ui/button'
import { useWorkspace } from '~/lib/workspace-context'

export const Route = createFileRoute('/chat')({
  validateSearch: (search: Record<string, unknown>) => ({
    sample: search.sample === true ? true : undefined,
  }),
  component: ChatPage,
})

function ChatPage() {
  const { sources, isLoading, sourceError } = useWorkspace()
  const { sample } = Route.useSearch()
  const navigate = useNavigate()
  const ready = sources.filter((source) => source.published_version)
  const inferred = ready.length === 1 ? ready[0]?.id : undefined

  useEffect(() => {
    if (sample || isLoading) return
    const saved = localStorage.getItem('ontosql:last-source')
    const sourceId =
      sources.find((source) => source.id === saved && source.published_version)?.id ?? inferred
    if (sourceId)
      void navigate({
        to: '/sources/$sourceId',
        params: { sourceId },
        search: { view: 'ask' },
        replace: true,
      })
  }, [inferred, isLoading, navigate, sample, sources])

  return (
    <div className="mx-auto max-w-5xl space-y-5 px-5 py-8 lg:px-8">
      <h1 className="text-2xl font-semibold">{sample ? 'Sample airline data' : 'Ask'}</h1>
      {sample ? (
        <OntologyChat mode="internal" sourceLabel="Sample airline data" />
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            {isLoading
              ? 'Loading sources…'
              : sourceError
                ? 'Data sources could not be loaded.'
                : ready.length
                  ? 'Choose a published source to ask a question.'
                  : 'Publish a business model for a data source to start asking questions.'}
          </p>
          <div className="flex flex-wrap gap-2">
            {ready.length ? (
              ready.map((source) => (
                <Button key={source.id} asChild variant="outline">
                  <Link
                    to="/sources/$sourceId"
                    params={{ sourceId: source.id }}
                    search={{ view: 'ask' }}
                  >
                    {source.name}
                  </Link>
                </Button>
              ))
            ) : (
              <Button asChild>
                <Link to="/sources">Data sources</Link>
              </Button>
            )}
            <Button asChild variant="outline">
              <Link to="/chat" search={{ sample: true }}>
                Try sample data
              </Link>
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
