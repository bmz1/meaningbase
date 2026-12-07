import { Check, Circle, Loader2, Sparkles } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import {
  type CustomerSetup as Setup,
  type TableAccessChoice,
  type TableAccessMode,
  getCustomerSetupFn,
  saveCustomerSetupFn,
  shareDefinitionsFn,
} from '~/server/api'

const MODES: Array<{ value: TableAccessMode; label: string; hint: string }> = [
  { value: 'direct', label: 'Filtered by customer', hint: 'Rows are limited to the customer.' },
  {
    value: 'inherited',
    label: 'Filtered through parent',
    hint: 'Rows follow a parent table that is filtered.',
  },
  {
    value: 'shared_reference',
    label: 'Same for everyone',
    hint: 'Lookup data every customer sees.',
  },
  { value: 'blocked', label: 'Hidden', hint: 'Customers can never query it.' },
]

type Choices = Record<string, TableAccessChoice>

function choicesFrom(setup: Setup, useSuggestions: boolean): Choices {
  const source = useSuggestions
    ? setup.suggestions.map((s) => ({ ...s }))
    : setup.tables.map((t) => ({
        table: t.name,
        mode: t.mode,
        parent_table: t.parent_table,
        join_on: t.join_on,
      }))
  return Object.fromEntries(source.map((choice) => [choice.table, choice]))
}

/**
 * Customer access in one place: the column that identifies a customer, what customers see of
 * each table, and which business definitions are shared with them.
 */
export function CustomerSetup({
  sourceId,
  published,
  onSaved,
}: {
  sourceId: string
  published: boolean
  onSaved: () => void
}) {
  const [setup, setSetup] = useState<Setup | null>(null)
  const [column, setColumn] = useState('')
  const [choices, setChoices] = useState<Choices>({})
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState<'load' | 'save' | 'share' | null>('load')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')

  async function load(nextColumn?: string) {
    setBusy('load')
    setError('')
    try {
      const result = await getCustomerSetupFn({ data: { sourceId, column: nextColumn } })
      if (!result.ok) {
        setError(result.error)
        return
      }
      const data = result.data
      setSetup(data)
      const chosen = nextColumn ?? data.customer_column ?? data.candidates[0] ?? ''
      setColumn(chosen)
      // A saved setup is shown as saved; a new or changed column starts from suggestions.
      const fresh =
        !data.enabled || (nextColumn !== undefined && nextColumn !== data.customer_column)
      setChoices(choicesFrom(data, fresh))
      setDirty(fresh)
    } catch {
      setError('Customer access setup is unavailable.')
    } finally {
      setBusy(null)
    }
  }

  useEffect(() => {
    void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once per source
  }, [sourceId])

  const allColumns = useMemo(() => {
    const names = new Set(setup?.tables.flatMap((t) => t.columns.map((c) => c.toLowerCase())))
    for (const candidate of setup?.candidates ?? []) names.delete(candidate)
    return [...names].sort()
  }, [setup])

  const suggestionFor = useMemo(
    () => Object.fromEntries((setup?.suggestions ?? []).map((s) => [s.table, s])),
    [setup],
  )

  function setChoice(table: string, patch: Partial<TableAccessChoice>) {
    setChoices((prev) => {
      const next = { ...prev[table], table, ...patch } as TableAccessChoice
      if (patch.mode === 'inherited' && !next.parent_table) {
        const suggestion = suggestionFor[table]
        if (suggestion?.mode === 'inherited') {
          next.parent_table = suggestion.parent_table
          next.join_on = suggestion.join_on
        }
      }
      return { ...prev, [table]: next }
    })
    setDirty(true)
    setSaved('')
  }

  async function save() {
    setBusy('save')
    setError('')
    try {
      const result = await saveCustomerSetupFn({
        data: { sourceId, customerColumn: column, tables: Object.values(choices) },
      })
      if (!result.ok) {
        setError(result.error)
        return
      }
      setSetup(result.data)
      setChoices(choicesFrom(result.data, false))
      setDirty(false)
      setSaved('Customer access saved.')
      onSaved()
    } catch {
      setError('Customer access could not be saved.')
    } finally {
      setBusy(null)
    }
  }

  if (!setup)
    return (
      <div className="rounded-xl border border-border p-5 text-sm text-muted-foreground">
        {error || 'Loading customer access…'}
      </div>
    )

  const modeCounts = Object.values(choices).reduce<Record<string, number>>((acc, c) => {
    acc[c.mode] = (acc[c.mode] ?? 0) + 1
    return acc
  }, {})
  const steps = [
    { done: setup.enabled && Boolean(setup.customer_column), label: 'Customer column chosen' },
    {
      done: setup.enabled && !dirty,
      label: setup.enabled
        ? `${setup.tables.length} tables classified`
        : 'Tables classified and saved',
    },
    {
      done: setup.definitions.shared > 0,
      label: `${setup.definitions.shared} business definitions shared`,
    },
    { done: published, label: 'Model published' },
  ]

  return (
    <section className="space-y-5 rounded-xl border border-border p-5">
      <ol className="flex flex-wrap gap-x-5 gap-y-2" aria-label="Customer access readiness">
        {steps.map((step) => (
          <li key={step.label} className="flex items-center gap-1.5 text-sm">
            {step.done ? (
              <Check className="h-4 w-4 text-emerald-600" aria-label="Done" />
            ) : (
              <Circle className="h-4 w-4 text-muted-foreground" aria-label="To do" />
            )}
            <span className={cn(!step.done && 'text-muted-foreground')}>{step.label}</span>
          </li>
        ))}
      </ol>

      <div className="space-y-1.5">
        <label htmlFor="customer-column" className="text-sm font-semibold">
          Which column identifies a customer?
        </label>
        <p className="text-sm text-muted-foreground">
          The value your app signs into each customer&apos;s token, such as an account or
          organization id.
        </p>
        <select
          id="customer-column"
          value={column}
          disabled={busy !== null}
          onChange={(event) => void load(event.target.value)}
          className="mt-1 w-full max-w-sm rounded-md border border-input bg-background px-3 py-2 font-mono text-sm"
        >
          {!column && <option value="">Choose a column…</option>}
          {setup.candidates.length > 0 && (
            <optgroup label="Suggested">
              {setup.candidates.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </optgroup>
          )}
          <optgroup label="All columns">
            {allColumns.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </optgroup>
        </select>
      </div>

      <div className="space-y-2">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold">What customers see of each table</h3>
            <p className="text-sm text-muted-foreground">
              {modeCounts.direct ?? 0} filtered · {modeCounts.inherited ?? 0} through a parent ·{' '}
              {modeCounts.shared_reference ?? 0} shared · {modeCounts.blocked ?? 0} hidden
            </p>
          </div>
          {setup.suggestions.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setChoices(choicesFrom(setup, true))
                setDirty(true)
              }}
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Use suggestions
            </Button>
          )}
        </div>
        <div className="overflow-hidden rounded-lg border border-border">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">Table</th>
                <th className="px-3 py-2 font-medium">Customers see</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {setup.tables.map((table) => {
                const choice = choices[table.name] ?? { table: table.name, mode: 'blocked' }
                const suggestion = suggestionFor[table.name]
                return (
                  <tr key={table.name} className="align-top">
                    <td className="w-[38%] px-3 py-2.5">
                      <p className="font-mono text-[13px]">{table.name}</p>
                      <p className="text-xs text-muted-foreground">
                        {table.rows != null ? `~${table.rows.toLocaleString()} rows · ` : ''}
                        {table.columns.length} columns
                      </p>
                    </td>
                    <td className="space-y-2 px-3 py-2.5">
                      <div
                        role="radiogroup"
                        aria-label={`What customers see of ${table.name}`}
                        className="inline-flex flex-wrap gap-1 rounded-lg bg-muted/60 p-1"
                      >
                        {MODES.map((mode) => (
                          <button
                            key={mode.value}
                            type="button"
                            role="radio"
                            aria-checked={choice.mode === mode.value}
                            title={mode.hint}
                            onClick={() => setChoice(table.name, { mode: mode.value })}
                            className={cn(
                              'rounded-md px-2.5 py-1 text-xs',
                              choice.mode === mode.value
                                ? 'bg-card font-medium shadow-xs'
                                : 'text-muted-foreground hover:text-foreground',
                            )}
                          >
                            {mode.label}
                          </button>
                        ))}
                      </div>
                      {choice.mode === 'direct' && (
                        <p className="text-xs text-muted-foreground">
                          Rows where <code className="font-mono">{column || '…'}</code> matches the
                          customer.
                        </p>
                      )}
                      {choice.mode === 'inherited' && (
                        <div className="flex flex-wrap gap-2">
                          <select
                            aria-label={`Parent table of ${table.name}`}
                            value={choice.parent_table ?? ''}
                            onChange={(event) =>
                              setChoice(table.name, { parent_table: event.target.value })
                            }
                            className="rounded-md border border-input bg-background px-2 py-1 font-mono text-xs"
                          >
                            <option value="">Parent table…</option>
                            {setup.tables
                              .filter((t) => t.name !== table.name)
                              .map((t) => (
                                <option key={t.name} value={t.name}>
                                  {t.name}
                                </option>
                              ))}
                          </select>
                          <input
                            aria-label={`How ${table.name} joins its parent`}
                            value={choice.join_on ?? ''}
                            placeholder="child.parent_id = parent.id"
                            onChange={(event) =>
                              setChoice(table.name, { join_on: event.target.value })
                            }
                            className="min-w-56 flex-1 rounded-md border border-input bg-background px-2 py-1 font-mono text-xs"
                          />
                        </div>
                      )}
                      {suggestion && suggestion.mode !== choice.mode && (
                        <p className="text-xs text-muted-foreground">
                          Suggested: {MODES.find((m) => m.value === suggestion.mode)?.label}.{' '}
                          {suggestion.reason}
                        </p>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={busy !== null || !column || !dirty} onClick={() => void save()}>
            {busy === 'save' && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
            Save customer access
          </Button>
          {dirty && setup.enabled && (
            <span className="text-sm text-muted-foreground">Unsaved changes</span>
          )}
          {saved && <span className="text-sm text-emerald-700">{saved}</span>}
          {error && (
            <p role="alert" className="w-full text-sm text-destructive">
              {error}
            </p>
          )}
        </div>
      </div>

      {setup.enabled && (
        <SharedDefinitions
          setup={setup}
          busy={busy === 'share'}
          onShare={async (ids) => {
            setBusy('share')
            setError('')
            try {
              const result = await shareDefinitionsFn({ data: { sourceId, ids } })
              if (!result.ok) setError(result.error)
              else {
                setSetup(result.data)
                setSaved(`Shared ${ids.length} definitions with customers.`)
                onSaved()
              }
            } catch {
              setError('Definitions could not be shared.')
            } finally {
              setBusy(null)
            }
          }}
        />
      )}
    </section>
  )
}

const KIND_LABEL: Record<string, string> = {
  concept: 'Concept',
  metric: 'Metric',
  rule: 'Rule',
  relationship: 'Relationship',
  term: 'Term',
}

/** Definitions are never shared automatically: a metric on a visible table may be internal. */
function SharedDefinitions({
  setup,
  busy,
  onShare,
}: {
  setup: Setup
  busy: boolean
  onShare: (ids: Array<string>) => Promise<void>
}) {
  const shareable = setup.definitions.shareable
  const [selected, setSelected] = useState<Set<string>>(() => new Set(shareable.map((d) => d.id)))
  useEffect(() => setSelected(new Set(shareable.map((d) => d.id))), [shareable])

  return (
    <div className="space-y-3 border-t border-border pt-5">
      <div>
        <h3 className="text-sm font-semibold">Business definitions customers can use</h3>
        <p className="text-sm text-muted-foreground">
          {setup.definitions.shared} shared. Definitions on hidden tables are always kept from
          customers; others are shared only when you choose to.
        </p>
      </div>
      {shareable.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Nothing else can be shared with the current table access.
        </p>
      ) : (
        <>
          <p className="text-sm">
            {shareable.length} definitions only read tables customers can see, but are not shared
            yet. Review them, then share:
          </p>
          <ul className="grid max-h-60 gap-1 overflow-y-auto rounded-lg border border-border p-2 sm:grid-cols-2">
            {shareable.map((definition) => (
              <li key={definition.id}>
                <label className="flex items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-muted/60">
                  <input
                    type="checkbox"
                    checked={selected.has(definition.id)}
                    onChange={(event) =>
                      setSelected((prev) => {
                        const next = new Set(prev)
                        if (event.target.checked) next.add(definition.id)
                        else next.delete(definition.id)
                        return next
                      })
                    }
                  />
                  <span className="truncate">{definition.name}</span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    {KIND_LABEL[definition.kind] ?? definition.kind}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <Button
            variant="outline"
            disabled={busy || selected.size === 0}
            onClick={() => void onShare([...selected])}
          >
            {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
            Share {selected.size} with customers
          </Button>
        </>
      )}
    </div>
  )
}
