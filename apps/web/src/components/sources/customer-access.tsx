import { useState } from 'react'
import { VercelChat } from '~/components/chat/vercel-chat'
import { SourceAnnotations } from '~/components/sources/source-annotations'
import { Button } from '~/components/ui/button'
import {
  type CustomerQueryEvent,
  type DataSourceItem,
  listCustomerQueryEventsFn,
  getOntologyVersionFn,
  previewSqlGuardFn,
  verifyCustomerTokenFn,
} from '~/server/api'

export function CustomerAccess({
  source,
  refresh,
}: {
  source: DataSourceItem
  refresh: () => Promise<DataSourceItem[]>
}) {
  const [tokenInput, setTokenInput] = useState('')
  const [preview, setPreview] = useState<{ token: string; customer: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sql, setSql] = useState('')
  const [guardResult, setGuardResult] = useState<{ ok: boolean; message: string } | null>(null)
  const version = source.published_version

  async function connectPreview(event: React.FormEvent) {
    event.preventDefault()
    if (!version) return
    const token = tokenInput.trim()
    if (!token) return
    setBusy(true)
    setError('')
    try {
      const [identity, model] = await Promise.all([
        verifyCustomerTokenFn({ data: { token } }),
        getOntologyVersionFn({ data: { versionId: version.id, embedToken: token } }),
      ])
      if (!identity || model?.data_source_id !== source.id) {
        setError('This customer token does not have access to the selected model.')
        return
      }
      setPreview({ token, customer: identity })
      setTokenInput('')
    } catch {
      setError('Customer preview is unavailable. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="space-y-5">
      <div>
        <h2 className="font-semibold">Customer access</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Review table visibility and test the published model as a customer.
        </p>
      </div>
      {source.table_count > 0 && (
        <details className="rounded-lg border border-border p-4">
          <summary className="cursor-pointer text-sm font-medium">
            Table visibility and tenant policy
          </summary>
          <SourceAnnotations
            activeSource={source}
            initialTab="tables"
            accessOnly
            onChange={() => {
              void refresh()
            }}
          />
        </details>
      )}
      {!version ? (
        <p className="rounded-lg border border-border p-4 text-sm">
          Publish a model to open customer preview and integration details.
        </p>
      ) : (
        <div className="space-y-4 rounded-lg border border-border p-4">
          {preview ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">Preview as {preview.customer}</h3>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setPreview(null)
                    setGuardResult(null)
                    setSql('')
                  }}
                >
                  End preview
                </Button>
              </div>
              <VercelChat
                embedToken={preview.token}
                tenant={preview.customer}
                versionId={version.id}
                sourceLabel={`${source.name} · ${preview.customer} · Published v${version.version_num}`}
              />
              <details className="space-y-3 rounded-lg border border-border p-3">
                <summary className="cursor-pointer text-sm font-medium">SQL Guard</summary>
                <form
                  className="space-y-3"
                  onSubmit={async (event) => {
                    event.preventDefault()
                    setBusy(true)
                    setGuardResult(null)
                    try {
                      const result = await previewSqlGuardFn({
                        data: {
                          sql,
                          dialect: source.dialect,
                          executionMode: 'b2b2b',
                          embedToken: preview.token,
                          versionId: version.id,
                        },
                      })
                      setGuardResult({
                        ok: result.ok,
                        message: result.ok ? result.data.guarded_sql : result.error,
                      })
                    } catch {
                      setGuardResult({ ok: false, message: 'SQL Guard is unavailable.' })
                    } finally {
                      setBusy(false)
                    }
                  }}
                >
                  <textarea
                    aria-label="Read-only SQL to validate"
                    value={sql}
                    onChange={(event) => setSql(event.target.value)}
                    className="w-full rounded-md border border-input p-2 text-sm"
                    rows={3}
                  />
                  <Button size="sm" type="submit" disabled={busy || !sql.trim()}>
                    Check SQL
                  </Button>
                </form>
                {guardResult && (
                  <pre
                    role="status"
                    className={`whitespace-pre-wrap break-words text-xs ${guardResult.ok ? '' : 'text-destructive'}`}
                  >
                    {guardResult.message}
                  </pre>
                )}
              </details>
            </>
          ) : !source.b2b2b_enabled ? (
            <p className="text-sm">
              Configure a tenant policy for this source to open customer preview.
            </p>
          ) : (
            <form onSubmit={connectPreview} className="flex flex-wrap items-end gap-3">
              <label className="min-w-52 flex-1 space-y-1.5 text-sm font-medium">
                <span>Customer embed token</span>
                <input
                  type="password"
                  autoComplete="off"
                  className="w-full rounded-md border border-input bg-background px-3 py-2"
                  value={tokenInput}
                  onChange={(event) => setTokenInput(event.target.value)}
                />
              </label>
              <Button type="submit" disabled={busy || !tokenInput.trim()}>
                {busy ? 'Checking access…' : 'Start customer preview'}
              </Button>
              {error && (
                <p role="alert" className="w-full text-sm text-destructive">
                  {error}
                </p>
              )}
            </form>
          )}
          {source.b2b2b_enabled && (
            <details className="space-y-2 border-t border-border pt-3">
              <summary className="cursor-pointer text-sm font-medium">
                API & MCP integration
              </summary>
              <p className="text-sm text-muted-foreground">
                Send your customer’s signed embed token with each request.
              </p>
              <dl className="space-y-2 text-sm">
                <div>
                  <dt className="font-medium">Ask API</dt>
                  <dd>
                    <code>POST /v1/ask</code>
                  </dd>
                </div>
                <div>
                  <dt className="font-medium">MCP tool</dt>
                  <dd>
                    <code>ask_governed_sql</code>
                  </dd>
                </div>
                <div>
                  <dt className="font-medium">Published version ID</dt>
                  <dd>
                    <code className="break-all">{version.id}</code>
                  </dd>
                </div>
              </dl>
            </details>
          )}
        </div>
      )}
      <CustomerQueryActivity sourceId={source.id} />
    </section>
  )
}

function CustomerQueryActivity({ sourceId }: { sourceId: string }) {
  const [events, setEvents] = useState<CustomerQueryEvent[] | null>(null)
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle')
  async function load() {
    setState('loading')
    try {
      const result = await listCustomerQueryEventsFn({ data: { sourceId } })
      setEvents(result)
      setState(result ? 'idle' : 'error')
    } catch {
      setState('error')
    }
  }

  return (
    <details
      className="space-y-3 rounded-lg border border-border p-4"
      onToggle={(event) => {
        if (event.currentTarget.open && !events && state === 'idle') void load()
      }}
    >
      <summary className="cursor-pointer text-sm font-medium">Customer query activity</summary>
      <Button
        size="sm"
        variant="outline"
        disabled={state === 'loading'}
        onClick={() => void load()}
      >
        Refresh activity
      </Button>
      {state === 'loading' && (
        <p role="status" className="text-sm text-muted-foreground">
          Loading activity…
        </p>
      )}
      {state === 'error' && (
        <p role="alert" className="text-sm text-destructive">
          Activity is unavailable.
        </p>
      )}
      {events?.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No customer queries have been recorded for this source.
        </p>
      )}
      {events && events.length > 0 && (
        <ul className="divide-y divide-border">
          {events.map((event) => (
            <li key={event.id} className="space-y-1 py-2 text-sm">
              <p>{event.question}</p>
              <p className="text-xs text-muted-foreground">
                {event.end_tenant_id} · {event.status.replaceAll('_', ' ')} ·{' '}
                {new Date(event.created_at).toLocaleString()}
              </p>
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}
