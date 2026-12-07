import { Link } from '@tanstack/react-router'
import { Eye } from 'lucide-react'
import { useEffect, useState } from 'react'
import { VercelChat } from '~/components/chat/vercel-chat'
import { CustomerSetup } from '~/components/sources/customer-setup'
import { EmbedConfigurator } from '~/components/sources/embed-configurator'
import { Button } from '~/components/ui/button'
import {
  type CustomerList,
  type CustomerQueryEvent,
  type DataSourceItem,
  listCustomersFn,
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
  // Bumped on every save so the customers list reloads against the new customer column.
  const [saves, setSaves] = useState(0)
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
          Choose which tables your customers can query and how their rows are separated, then check
          the result by viewing the model as one of them.
        </p>
      </div>
      {source.table_count > 0 && (
        <CustomerSetup
          sourceId={source.id}
          published={Boolean(source.published_version)}
          onSaved={() => {
            setSaves((count) => count + 1)
            void refresh()
          }}
        />
      )}
      {!version ? (
        <p className="rounded-lg border border-border p-4 text-sm">
          Publish a model to open customer preview and integration details.
        </p>
      ) : (
        <div className="space-y-4 rounded-lg border border-border p-4">
          <CustomerPreviewList key={`${source.b2b2b_enabled}:${saves}`} sourceId={source.id} />
          {preview ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">Testing a token for {preview.customer}</h3>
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
          ) : !source.b2b2b_enabled ? null : (
            <details className="border-t border-border pt-3">
              <summary className="cursor-pointer text-sm font-medium">
                Test a token from your app
              </summary>
              <p className="mt-1 mb-3 text-sm text-muted-foreground">
                Paste a token your backend minted to check exactly what it grants.
              </p>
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
                  {busy ? 'Checking access…' : 'Test token'}
                </Button>
                {error && (
                  <p role="alert" className="w-full text-sm text-destructive">
                    {error}
                  </p>
                )}
              </form>
            </details>
          )}
          {source.b2b2b_enabled && (
            <EmbedConfigurator
              sourceId={source.id}
              sourceName={source.name}
              versionId={version.id}
              refreshKey={saves}
            />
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

/** Customers from the customer column, each one click away from their view of Ask. */
function CustomerPreviewList({ sourceId }: { sourceId: string }) {
  const [list, setList] = useState<CustomerList | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true
    listCustomersFn({ data: { sourceId } })
      .then((result) => {
        if (!current) return
        if (result.ok) setList(result.data)
        else setError(result.error)
      })
      .catch(() => current && setError('Customers are unavailable.'))
    return () => {
      current = false
    }
  }, [sourceId])

  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-sm font-semibold">View as a customer</h3>
        <p className="mt-0.5 text-sm text-muted-foreground">
          Ask questions exactly as a customer would, with their rows only. You can also switch from
          the View as customer menu at the top.
        </p>
      </div>
      {error ? (
        <p className="rounded-lg bg-muted/60 px-3 py-2.5 text-sm">
          {error} Choose the customer column above and save customer access.
        </p>
      ) : !list ? (
        <p className="text-sm text-muted-foreground">Finding customers…</p>
      ) : list.customers.length === 0 ? (
        <p className="text-sm text-muted-foreground">No customers found in {list.column}.</p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {list.customers.slice(0, 12).map((customer) => (
            <li key={customer.id}>
              <Link
                to="/sources/$sourceId"
                params={{ sourceId }}
                search={{ view: 'ask', as: customer.id }}
                className="inline-flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-sm hover:border-highlight hover:bg-highlight/15"
              >
                <Eye className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                {customer.id}
                <span className="text-xs text-muted-foreground">
                  {customer.rows.toLocaleString()} rows
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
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
