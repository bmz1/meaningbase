import { useEffect, useState } from 'react'
import { Button } from '~/components/ui/button'
import { type OpenRouterModel, type OpenRouterModelKind, getOpenRouterModelsFn } from '~/server/api'

interface Props {
  kind: OpenRouterModelKind
  label: string
  model: string
  emptyLabel?: string
  disabled: boolean
  onChange: (model: string) => void
}

const fieldClass = 'block w-full rounded-md border border-input bg-background px-3 py-2'

export function OpenRouterModelPicker({
  kind,
  label,
  model,
  emptyLabel,
  disabled,
  onChange,
}: Props) {
  const [models, setModels] = useState<OpenRouterModel[] | null>(null)
  const [query, setQuery] = useState('')
  const [manual, setManual] = useState(false)
  const [error, setError] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    void getOpenRouterModelsFn({ data: { kind } })
      .then((catalog) => {
        if (!active) return
        setModels(catalog)
        setError(catalog === null)
      })
      .catch(() => {
        if (active) setError(true)
      })
    return () => {
      active = false
    }
  }, [attempt, kind])

  const term = query.trim().toLowerCase()
  const matches =
    models?.filter(
      ({ id, name }) => id.toLowerCase().includes(term) || name.toLowerCase().includes(term),
    ) ?? []
  const current = models?.find((entry) => entry.id === model)
  const retainSelection = model && !matches.some((entry) => entry.id === model)

  return (
    <div className="space-y-3">
      {manual ? (
        <label className="block space-y-1.5 text-sm font-medium">
          <span>{label} ID</span>
          <input
            required={!emptyLabel}
            maxLength={kind === 'generation' ? 160 : 110}
            className={fieldClass}
            value={model}
            disabled={disabled}
            onChange={(event) => onChange(event.target.value)}
          />
        </label>
      ) : (
        <>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Search {label.toLowerCase()}s</span>
            <input
              type="search"
              className={fieldClass}
              value={query}
              placeholder="Search by name or model ID"
              disabled={disabled || models === null}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm font-medium">
            <span>{label}</span>
            <select
              className={fieldClass}
              required={!emptyLabel}
              value={model}
              disabled={disabled || models === null}
              onChange={(event) => onChange(event.target.value)}
            >
              <option value="">
                {emptyLabel ?? (models === null ? 'Model catalog' : 'Choose a model')}
              </option>
              {retainSelection && <option value={model}>{current?.name ?? model}</option>}
              {matches.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name} · {id}
                </option>
              ))}
            </select>
          </label>
          {models !== null && !matches.length && (
            <p role="status" className="text-sm text-muted-foreground">
              No matching models.
            </p>
          )}
        </>
      )}
      {!manual && models === null && !error && (
        <p role="status" className="text-xs text-muted-foreground">
          Loading OpenRouter models…
        </p>
      )}
      {!manual && error && (
        <p role="alert" className="text-sm text-destructive">
          The OpenRouter model catalog is unavailable.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {!manual && error && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setError(false)
              setAttempt((value) => value + 1)
            }}
          >
            Retry catalog
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={disabled}
          onClick={() => setManual(!manual)}
        >
          {manual ? 'Browse models' : 'Enter a model ID manually'}
        </Button>
      </div>
    </div>
  )
}
